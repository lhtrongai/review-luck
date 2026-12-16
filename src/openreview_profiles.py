"""Fetch public OpenReview profiles for all unique author profile IDs from Step 2.

Credentials are read from Windows registry HKEY_CURRENT_USER\\Environment
(OPENREVIEW_USERNAME, OPENREVIEW_PASSWORD) via winreg and are never printed,
logged, or written to disk.

Requests are batched via POST https://api2.openreview.net/profiles/search
(500 IDs per batch) at <= 1 request/second with exponential backoff on 429/5xx.
Only records readable by "everyone" are retained. Full email addresses and
private fields (password, dobTimestamp, etc.) are never saved to disk; any
email field is reduced to unique lowercase domains only.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import winreg
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests

AUTHORSHIPS_PATH = Path("data/interim/authorships.parquet")
RAW_PROFILES_DIR = Path("data/raw/profiles")
PROFILES_OUT_PATH = Path("data/interim/profiles.parquet")
SUMMARY_PATH = RAW_PROFILES_DIR / "profiles_summary.json"

BASEURL = "https://api2.openreview.net"
USER_AGENT = "iclr-peer-review-research/1.0"
MIN_INTERVAL_SEC = 1.05
BATCH_SIZE = 500

EMAIL_RE = re.compile(r"^[^@\s]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})$")


def read_credentials_from_registry() -> tuple[str, str]:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as key:
        username, _ = winreg.QueryValueEx(key, "OPENREVIEW_USERNAME")
        password, _ = winreg.QueryValueEx(key, "OPENREVIEW_PASSWORD")
    if not username or not password:
        raise RuntimeError("OPENREVIEW_USERNAME or OPENREVIEW_PASSWORD is empty in HKCU\\Environment.")
    return str(username), str(password)


def is_public_profile(prof: dict[str, Any]) -> bool:
    readers = prof.get("readers") or []
    nonreaders = prof.get("nonreaders") or []
    return ("everyone" in readers) and ("everyone" not in nonreaders)


def _extract_domain(val: Any) -> str | None:
    if not isinstance(val, str):
        return None
    s = val.strip().lower()
    m = EMAIL_RE.match(s)
    if m:
        return m.group(1).lower()
    if "@" in s:
        dom = s.split("@", 1)[1].strip().lower()
        return dom if dom else None
    return None


def _parse_year(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val if 1900 <= val <= 2100 else None
    if isinstance(val, float):
        iv = int(val)
        return iv if 1900 <= iv <= 2100 else None
    s = str(val).strip()
    m = re.match(r"^(\d{4})", s)
    if m:
        iv = int(m.group(1))
        return iv if 1900 <= iv <= 2100 else None
    return None


def sanitize_public_profile(prof: dict[str, Any]) -> dict[str, Any] | None:
    """Keep only public profile fields; strip full email addresses and private attributes."""
    if not is_public_profile(prof):
        return None

    content = prof.get("content") or {}
    if not isinstance(content, dict):
        content = {}

    # Extract email domains only, never retaining full email addresses
    domains: set[str] = set()
    for ef in ("emails", "emailsConfirmed", "preferredEmail"):
        raw = content.get(ef)
        if isinstance(raw, list):
            for item in raw:
                d = _extract_domain(item)
                if d:
                    domains.add(d)
        elif isinstance(raw, str):
            d = _extract_domain(raw)
            if d:
                domains.add(d)

    # Extract safe public names (drop any email-like strings)
    clean_names = []
    for nm in content.get("names") or []:
        if not isinstance(nm, dict):
            continue
        entry = {}
        for k in ("first", "middle", "last", "fullname", "username", "preferred"):
            v = nm.get(k)
            if isinstance(v, str) and "@" in v:
                continue
            if v is not None:
                entry[k] = v
        if entry:
            clean_names.append(entry)

    # Extract safe career history
    clean_history = []
    for h in content.get("history") or []:
        if not isinstance(h, dict):
            continue
        inst = h.get("institution") if isinstance(h.get("institution"), dict) else {}
        inst_dom = inst.get("domain")
        if isinstance(inst_dom, str) and "@" in inst_dom:
            inst_dom = _extract_domain(inst_dom)
        clean_history.append(
            {
                "position": str(h.get("position")).strip() if h.get("position") else None,
                "start": _parse_year(h.get("start")),
                "end": _parse_year(h.get("end")),
                "institution_name": str(inst.get("name")).strip() if inst.get("name") else None,
                "institution_domain": str(inst_dom).strip().lower() if inst_dom else None,
                "institution_country": str(inst.get("country")).strip() if inst.get("country") else None,
            }
        )

    def _safe_url(key: str) -> str | None:
        v = content.get(key)
        if isinstance(v, str):
            s = v.strip()
            if s and "@" not in s:
                return s
        return None

    return {
        "id": str(prof.get("id")),
        "state": str(prof.get("state")) if prof.get("state") is not None else None,
        "active": bool(prof.get("active")) if prof.get("active") is not None else None,
        "cdate": prof.get("cdate"),
        "tcdate": prof.get("tcdate"),
        "tmdate": prof.get("tmdate"),
        "names": clean_names,
        "dblp": _safe_url("dblp"),
        "orcid": _safe_url("orcid"),
        "gscholar": _safe_url("gscholar"),
        "homepage": _safe_url("homepage"),
        "email_domains": sorted(domains),
        "history": clean_history,
    }


class ProfileClient:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self._last_req = 0.0
        self._authenticated = False

    def _pace(self) -> None:
        wait = MIN_INTERVAL_SEC - (time.time() - self._last_req)
        if wait > 0:
            time.sleep(wait)
        self._last_req = time.time()

    def login(self) -> None:
        username, password = read_credentials_from_registry()
        for attempt in range(5):
            self._pace()
            r = self.session.post(
                f"{BASEURL}/login",
                json={"id": username, "password": password},
                timeout=30,
            )
            if r.status_code == 200:
                tok = r.json().get("token")
                if not tok:
                    raise RuntimeError("Login returned 200 without token (possible MFA requirement).")
                self.session.headers["Authorization"] = f"Bearer {tok}"
                self._authenticated = True
                return
            if r.status_code == 403:
                raise RuntimeError("Login returned HTTP 403 (verification required).")
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                time.sleep(min(60.0, 2.0 ** (attempt + 2)))
                continue
            raise RuntimeError(f"Login failed with HTTP {r.status_code}.")

    def search_profiles(self, ids: list[str]) -> list[dict[str, Any]]:
        if not self._authenticated:
            self.login()
        max_retries = 8
        for attempt in range(max_retries):
            self._pace()
            try:
                r = self.session.post(
                    f"{BASEURL}/profiles/search",
                    json={"ids": ids},
                    timeout=90,
                )
            except requests.RequestException as exc:
                if attempt == max_retries - 1:
                    raise
                wait = min(90.0, 2.0 ** (attempt + 1))
                print(f"  Network error on /profiles/search ({exc}); retry {attempt + 1}/{max_retries} in {wait:.0f}s", flush=True)
                time.sleep(wait)
                continue

            if r.status_code == 200:
                return r.json().get("profiles") or []
            if r.status_code == 401 and attempt < 2:
                print("  Token expired (401); re-authenticating...", flush=True)
                self.login()
                continue
            if r.status_code == 403:
                raise RuntimeError("HTTP 403 returned by /profiles/search; stopping.")
            if r.status_code in (429, 500, 502, 503, 504):
                if attempt == max_retries - 1:
                    raise RuntimeError(f"HTTP {r.status_code} on /profiles/search after retries.")
                retry_after = r.headers.get("Retry-After")
                wait = float(retry_after) if (retry_after and retry_after.isdigit()) else min(120.0, 2.0 ** (attempt + 2))
                print(f"  HTTP {r.status_code} on /profiles/search; retry {attempt + 1}/{max_retries} in {wait:.0f}s", flush=True)
                time.sleep(wait)
                continue
            raise RuntimeError(f"Unexpected HTTP {r.status_code} on /profiles/search: {r.text[:250]}")
        raise RuntimeError("Exhausted retries for /profiles/search.")


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def collect_unique_profile_ids() -> list[str]:
    df = pd.read_parquet(AUTHORSHIPS_PATH, columns=["profile_id"])
    ids = sorted({str(x).strip() for x in df["profile_id"].dropna() if str(x).strip().startswith("~")})
    return ids


def download_profiles(batch_size: int = BATCH_SIZE) -> dict[str, Any]:
    RAW_PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    ids = collect_unique_profile_ids()
    n_batches = (len(ids) + batch_size - 1) // batch_size
    print(f"Fetching {len(ids):,} unique OpenReview profile IDs in {n_batches} batches (batch_size={batch_size})...", flush=True)

    client: ProfileClient | None = None
    t0 = time.time()
    fetched_batches = 0
    skipped_batches = 0
    total_public = 0
    total_filtered = 0

    for b_idx in range(n_batches):
        batch_file = RAW_PROFILES_DIR / f"batch_{b_idx:04d}.json"
        batch_ids = ids[b_idx * batch_size : (b_idx + 1) * batch_size]
        if batch_file.exists():
            cached = json.loads(batch_file.read_text(encoding="utf-8"))
            total_public += len(cached.get("profiles", []))
            total_filtered += cached.get("non_public_filtered", 0)
            skipped_batches += 1
            continue

        if client is None:
            client = ProfileClient()

        raw_profs = client.search_profiles(batch_ids)
        clean_profs = []
        filtered_here = 0
        for p in raw_profs:
            san = sanitize_public_profile(p)
            if san is None:
                filtered_here += 1
            else:
                clean_profs.append(san)

        _write_json_atomic(
            batch_file,
            {
                "batch_index": b_idx,
                "requested_count": len(batch_ids),
                "raw_returned": len(raw_profs),
                "non_public_filtered": filtered_here,
                "fetched_utc": datetime.now(timezone.utc).isoformat(),
                "profiles": clean_profs,
            },
        )
        fetched_batches += 1
        total_public += len(clean_profs)
        total_filtered += filtered_here

        if (b_idx + 1) % 25 == 0 or b_idx == n_batches - 1:
            elapsed = time.time() - t0
            done_now = b_idx + 1
            rate = fetched_batches / max(elapsed, 1e-6)
            rem = n_batches - done_now
            eta_m = (rem / max(rate, 1e-6)) / 60.0 if fetched_batches > 0 else 0.0
            print(
                f"  batch {done_now}/{n_batches} | public={total_public:,}, filtered={total_filtered:,} | "
                f"{elapsed:.0f}s | ETA {eta_m:.1f}m",
                flush=True,
            )

    return {
        "unique_requested_ids": len(ids),
        "n_batches": n_batches,
        "fetched_batches": fetched_batches,
        "skipped_batches": skipped_batches,
        "total_public_records": total_public,
        "total_filtered_records": total_filtered,
    }


def build_profiles_parquet() -> dict[str, Any]:
    """Deduplicate sanitized raw profile batches and write data/interim/profiles.parquet."""
    batch_files = sorted(RAW_PROFILES_DIR.glob("batch_*.json"))
    if not batch_files:
        raise FileNotFoundError(f"No profile batch files found in {RAW_PROFILES_DIR}")

    requested_ids = set(collect_unique_profile_ids())
    by_canonical: dict[str, dict[str, Any]] = {}

    for bf in batch_files:
        payload = json.loads(bf.read_text(encoding="utf-8"))
        for prof in payload.get("profiles", []):
            cid = str(prof["id"])
            if cid not in by_canonical:
                by_canonical[cid] = prof

    rows: list[dict[str, Any]] = []
    covered_requested: set[str] = set()
    n_with_dblp = 0
    n_with_history = 0
    n_with_email_domain = 0

    for cid in sorted(by_canonical.keys()):
        prof = by_canonical[cid]
        names_raw = prof.get("names") or []

        preferred_name: str | None = None
        name_variants: list[str] = []
        alias_ids: list[str] = []

        for nm in names_raw:
            uname = nm.get("username")
            if isinstance(uname, str) and uname.strip().startswith("~"):
                u_clean = uname.strip()
                if u_clean != cid and u_clean not in alias_ids:
                    alias_ids.append(u_clean)
                if u_clean in requested_ids:
                    covered_requested.add(u_clean)

            full = str(nm.get("fullname") or "").strip()
            if not full:
                parts = [str(nm.get(k) or "").strip() for k in ("first", "middle", "last")]
                full = " ".join(p for p in parts if p)
            if full:
                if full not in name_variants:
                    name_variants.append(full)
                if nm.get("preferred") and preferred_name is None:
                    preferred_name = full

        if preferred_name is None and name_variants:
            preferred_name = name_variants[0]
        if cid in requested_ids:
            covered_requested.add(cid)

        history = prof.get("history") or []
        dblp_url = prof.get("dblp")
        email_domains = prof.get("email_domains") or []

        if dblp_url:
            n_with_dblp += 1
        if history:
            n_with_history += 1
        if email_domains:
            n_with_email_domain += 1

        rows.append(
            {
                "profile_id": cid,
                "alias_profile_ids": alias_ids,
                "state": prof.get("state"),
                "preferred_name": preferred_name,
                "name_variants": name_variants,
                "dblp_url": dblp_url,
                "orcid": prof.get("orcid"),
                "gscholar_url": prof.get("gscholar"),
                "homepage_url": prof.get("homepage"),
                "email_domains": email_domains,
                "career_history": [
                    {
                        "position": h.get("position"),
                        "institution_name": h.get("institution_name"),
                        "institution_domain": h.get("institution_domain"),
                        "institution_country": h.get("institution_country"),
                        "start_year": h.get("start"),
                        "end_year": h.get("end"),
                    }
                    for h in history
                ],
                "has_career_history": len(history) > 0,
            }
        )

    history_struct = pa.struct(
        [
            ("position", pa.string()),
            ("institution_name", pa.string()),
            ("institution_domain", pa.string()),
            ("institution_country", pa.string()),
            ("start_year", pa.int32()),
            ("end_year", pa.int32()),
        ]
    )
    schema = pa.schema(
        [
            ("profile_id", pa.string()),
            ("alias_profile_ids", pa.list_(pa.string())),
            ("state", pa.string()),
            ("preferred_name", pa.string()),
            ("name_variants", pa.list_(pa.string())),
            ("dblp_url", pa.string()),
            ("orcid", pa.string()),
            ("gscholar_url", pa.string()),
            ("homepage_url", pa.string()),
            ("email_domains", pa.list_(pa.string())),
            ("career_history", pa.list_(history_struct)),
            ("has_career_history", pa.bool_()),
        ]
    )

    PROFILES_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), PROFILES_OUT_PATH, compression="zstd")

    summary = {
        "built_utc": datetime.now(timezone.utc).isoformat(),
        "unique_requested_ids": len(requested_ids),
        "covered_requested_ids": len(covered_requested),
        "missing_requested_ids": len(requested_ids) - len(covered_requested),
        "canonical_profiles": len(rows),
        "with_dblp_url": n_with_dblp,
        "with_career_history": n_with_history,
        "with_email_domains": n_with_email_domain,
    }
    _write_json_atomic(SUMMARY_PATH, summary)
    print(f"Wrote {PROFILES_OUT_PATH} ({len(rows):,} canonical profiles). Summary: {json.dumps(summary)}", flush=True)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch and parse public OpenReview profiles.")
    parser.add_argument("action", nargs="?", choices=["all", "download", "build"], default="all")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    args = parser.parse_args()

    if args.action in ("all", "download"):
        download_profiles(batch_size=args.batch_size)
    if args.action in ("all", "build"):
        build_profiles_parquet()


if __name__ == "__main__":
    main()
