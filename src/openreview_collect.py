"""Collect public ICLR 2017-2027 submissions, reviews, meta-reviews, and decisions from OpenReview.

Credentials are read from Windows registry HKEY_CURRENT_USER\\Environment
(OPENREVIEW_USERNAME, OPENREVIEW_PASSWORD) via winreg and are never printed,
logged, or written to disk.

All requests are paced at <= 1 request/second with exponential backoff on 429/5xx.
Only records readable by "everyone" (note-level and API v2 field-level readers)
are persisted under data/raw/openreview/<year>/ and parsed into parquet tables.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import winreg
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import requests

RAW_ROOT = Path("data/raw/openreview")
INTERIM_DIR = Path("data/interim")
PAPERS_PATH = INTERIM_DIR / "papers.parquet"
REVIEWS_PATH = INTERIM_DIR / "reviews.parquet"
AUTHORSHIPS_PATH = INTERIM_DIR / "authorships.parquet"
DOWNLOAD_META_PATH = RAW_ROOT / "download_metadata.json"

USER_AGENT = "iclr-peer-review-research/1.0"
MIN_INTERVAL_SEC = 1.05
PAGE_SIZE = 250

# Invitations per year discovered via API probe
V1_YEAR_INVITATIONS: dict[int, list[tuple[str, str]]] = {
    2017: [
        ("submission", "ICLR.cc/2017/conference/-/submission"),
    ],
    2018: [
        ("blind_submission", "ICLR.cc/2018/Conference/-/Blind_Submission"),
        ("withdrawn_submission", "ICLR.cc/2018/Conference/-/Withdrawn_Submission"),
        ("desk_rejected_submission", "ICLR.cc/2018/Conference/-/Desk_Rejected_Submission"),
    ],
    2019: [
        ("blind_submission", "ICLR.cc/2019/Conference/-/Blind_Submission"),
        ("withdrawn_submission", "ICLR.cc/2019/Conference/-/Withdrawn_Submission"),
        ("desk_rejected_submission", "ICLR.cc/2019/Conference/-/Desk_Rejected_Submission"),
    ],
    2020: [
        ("blind_submission", "ICLR.cc/2020/Conference/-/Blind_Submission"),
        ("withdrawn_submission", "ICLR.cc/2020/Conference/-/Withdrawn_Submission"),
        ("desk_rejected_submission", "ICLR.cc/2020/Conference/-/Desk_Rejected_Submission"),
    ],
    2021: [
        ("blind_submission", "ICLR.cc/2021/Conference/-/Blind_Submission"),
        ("withdrawn_submission", "ICLR.cc/2021/Conference/-/Withdrawn_Submission"),
        ("desk_rejected_submission", "ICLR.cc/2021/Conference/-/Desk_Rejected_Submission"),
    ],
    2022: [
        ("blind_submission", "ICLR.cc/2022/Conference/-/Blind_Submission"),
        ("withdrawn_submission", "ICLR.cc/2022/Conference/-/Withdrawn_Submission"),
        ("desk_rejected_submission", "ICLR.cc/2022/Conference/-/Desk_Rejected_Submission"),
    ],
    2023: [
        ("blind_submission", "ICLR.cc/2023/Conference/-/Blind_Submission"),
        ("withdrawn_submission", "ICLR.cc/2023/Conference/-/Withdrawn_Submission"),
        ("desk_rejected_submission", "ICLR.cc/2023/Conference/-/Desk_Rejected_Submission"),
    ],
}

V2_YEARS = [2024, 2025, 2026, 2027]
ALL_YEARS = list(range(2017, 2028))


def read_credentials_from_registry() -> tuple[str, str]:
    """Read OPENREVIEW_USERNAME and OPENREVIEW_PASSWORD from HKCU\\Environment."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as key:
        username, _ = winreg.QueryValueEx(key, "OPENREVIEW_USERNAME")
        password, _ = winreg.QueryValueEx(key, "OPENREVIEW_PASSWORD")
    if not username or not password:
        raise RuntimeError("OPENREVIEW_USERNAME or OPENREVIEW_PASSWORD is empty in HKCU\\Environment.")
    return str(username), str(password)


def is_public_note(note: dict[str, Any]) -> bool:
    """Return True iff the note is publicly readable by 'everyone'."""
    readers = note.get("readers") or []
    nonreaders = note.get("nonreaders") or []
    return ("everyone" in readers) and ("everyone" not in nonreaders)


def sanitize_public_note(note: dict[str, Any], api_version: int) -> dict[str, Any] | None:
    """Keep only publicly readable notes, replies, and (for API v2) field-level content."""
    if not is_public_note(note):
        return None

    clean = dict(note)

    # Filter API v2 field-level readers if present
    if api_version == 2 and isinstance(clean.get("content"), dict):
        filtered_content: dict[str, Any] = {}
        for field_name, field_val in clean["content"].items():
            if isinstance(field_val, dict) and "readers" in field_val:
                f_readers = field_val.get("readers") or []
                f_nonreaders = field_val.get("nonreaders") or []
                if "everyone" not in f_readers or "everyone" in f_nonreaders:
                    continue
            filtered_content[field_name] = field_val
        clean["content"] = filtered_content

    # Filter directReplies to publicly readable notes only
    details = clean.get("details")
    if isinstance(details, dict) and isinstance(details.get("directReplies"), list):
        clean_details = dict(details)
        pub_replies = []
        for rep in details["directReplies"]:
            if not isinstance(rep, dict):
                continue
            san_rep = sanitize_public_note(rep, api_version)
            if san_rep is not None:
                pub_replies.append(san_rep)
        clean_details["directReplies"] = pub_replies
        clean["details"] = clean_details

    return clean


class OpenReviewSession:
    """Rate-limited OpenReview REST client with retry/backoff and safe authentication."""

    def __init__(self, baseurl: str, api_version: int):
        self.baseurl = baseurl.rstrip("/")
        self.api_version = api_version
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self._last_req = 0.0
        self._authenticated = False

    def _pace(self) -> None:
        elapsed = time.time() - self._last_req
        wait = MIN_INTERVAL_SEC - elapsed
        if wait > 0:
            time.sleep(wait)
        self._last_req = time.time()

    def login(self) -> None:
        username, password = read_credentials_from_registry()
        for attempt in range(5):
            self._pace()
            r = self.session.post(
                f"{self.baseurl}/login",
                json={"id": username, "password": password},
                timeout=30,
            )
            if r.status_code == 200:
                payload = r.json()
                token = payload.get("token")
                if not token:
                    raise RuntimeError(
                        f"API v{self.api_version} login succeeded without token (possible MFA requirement)."
                    )
                self.session.headers["Authorization"] = f"Bearer {token}"
                self._authenticated = True
                return
            if r.status_code == 403:
                raise RuntimeError(
                    f"API v{self.api_version} login returned 403 (verification/challenge required)."
                )
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                retry_after = r.headers.get("Retry-After")
                wait = float(retry_after) if (retry_after and retry_after.isdigit()) else min(60.0, 2.0 ** (attempt + 2))
                time.sleep(wait)
                continue
            raise RuntimeError(f"API v{self.api_version} login failed with HTTP {r.status_code}.")

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._authenticated:
            self.login()

        max_retries = 8
        for attempt in range(max_retries):
            self._pace()
            try:
                r = self.session.get(f"{self.baseurl}{path}", params=params, timeout=120)
            except requests.RequestException as exc:
                if attempt == max_retries - 1:
                    raise
                wait = min(90.0, 2.0 ** (attempt + 1))
                print(f"  Network error on {path} ({exc}); retry {attempt + 1}/{max_retries} in {wait:.0f}s", flush=True)
                time.sleep(wait)
                continue

            if r.status_code == 200:
                return r.json()
            if r.status_code == 401 and attempt < 2:
                print(f"  API v{self.api_version} token expired (401); re-authenticating...", flush=True)
                self.login()
                continue
            if r.status_code == 403:
                err_name = ""
                try:
                    err_name = str(r.json().get("name", ""))
                except Exception:
                    pass
                raise RuntimeError(f"API v{self.api_version} returned HTTP 403 ({err_name}) on {path}; stopping.")
            if r.status_code in (429, 500, 502, 503, 504):
                if attempt == max_retries - 1:
                    raise RuntimeError(f"API v{self.api_version} failed with HTTP {r.status_code} on {path}")
                retry_after = r.headers.get("Retry-After")
                wait = float(retry_after) if (retry_after and retry_after.isdigit()) else min(120.0, 2.0 ** (attempt + 2))
                print(f"  HTTP {r.status_code} on {path}; retry {attempt + 1}/{max_retries} in {wait:.0f}s", flush=True)
                time.sleep(wait)
                continue
            raise RuntimeError(f"Unexpected HTTP {r.status_code} on {path}: {r.text[:250]}")

        raise RuntimeError(f"Exhausted retries for {path}")


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def download_paginated_notes(
    client: OpenReviewSession,
    year_dir: Path,
    slug: str,
    invitation: str,
    page_size: int = PAGE_SIZE,
) -> dict[str, Any]:
    """Download all public notes (with directReplies) for one invitation, resumable per page."""
    done_marker = year_dir / f"{slug}__done.json"
    if done_marker.exists():
        info = json.loads(done_marker.read_text(encoding="utf-8"))
        print(f"  [{year_dir.name}] {slug}: already complete ({info.get('public_notes')} public notes); skipping.", flush=True)
        return info

    # Query expected total count first
    count_params: dict[str, Any] = {"invitation": invitation, "limit": 1}
    if client.api_version == 2:
        count_params["count"] = "true"
    cnt_resp = client.get_json("/notes", count_params)
    expected_total = cnt_resp.get("count")

    print(
        f"  [{year_dir.name}] {slug} ({invitation}): expected_total={expected_total}, page_size={page_size}",
        flush=True,
    )

    if expected_total == 0:
        info = {
            "invitation": invitation,
            "api_version": client.api_version,
            "expected_total": 0,
            "raw_fetched": 0,
            "public_notes": 0,
            "non_public_filtered": 0,
            "pages": 0,
            "completed_utc": datetime.now(timezone.utc).isoformat(),
        }
        _write_json_atomic(done_marker, info)
        return info

    offset = 0
    page_idx = 0
    raw_fetched = 0
    public_notes_count = 0
    non_public_filtered = 0
    t0 = time.time()

    while True:
        page_file = year_dir / f"{slug}_page_{page_idx:04d}.json"
        if page_file.exists():
            cached = json.loads(page_file.read_text(encoding="utf-8"))
            batch_raw_len = cached["raw_count"]
            batch_pub_len = len(cached["notes"])
            raw_fetched += batch_raw_len
            public_notes_count += batch_pub_len
            non_public_filtered += cached.get("non_public_filtered", 0)
            if batch_raw_len < page_size:
                break
            offset += page_size
            page_idx += 1
            continue

        params: dict[str, Any] = {
            "invitation": invitation,
            "limit": page_size,
            "offset": offset,
            "details": "directReplies",
        }
        if client.api_version == 2:
            params["sort"] = "tcdate:asc"

        resp = client.get_json("/notes", params)
        batch = resp.get("notes") or []
        batch_raw_len = len(batch)

        clean_batch = []
        filtered_here = 0
        for note in batch:
            san = sanitize_public_note(note, client.api_version)
            if san is None:
                filtered_here += 1
            else:
                clean_batch.append(san)

        page_payload = {
            "invitation": invitation,
            "api_version": client.api_version,
            "offset": offset,
            "limit": page_size,
            "raw_count": batch_raw_len,
            "non_public_filtered": filtered_here,
            "fetched_utc": datetime.now(timezone.utc).isoformat(),
            "notes": clean_batch,
        }
        _write_json_atomic(page_file, page_payload)

        raw_fetched += batch_raw_len
        public_notes_count += len(clean_batch)
        non_public_filtered += filtered_here

        if (page_idx + 1) % 10 == 0 or batch_raw_len < page_size:
            elapsed = time.time() - t0
            print(
                f"    [{year_dir.name}] {slug}: page {page_idx + 1} | "
                f"fetched {raw_fetched}/{expected_total} (public={public_notes_count}, filtered={non_public_filtered}) | "
                f"{elapsed:.0f}s",
                flush=True,
            )

        if batch_raw_len < page_size:
            break
        offset += page_size
        page_idx += 1

    info = {
        "invitation": invitation,
        "api_version": client.api_version,
        "expected_total": expected_total,
        "raw_fetched": raw_fetched,
        "public_notes": public_notes_count,
        "non_public_filtered": non_public_filtered,
        "pages": page_idx + 1,
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    _write_json_atomic(done_marker, info)
    return info


def download_v1_review_references(client: OpenReviewSession, year: int) -> dict[str, Any]:
    """Download public API v1 review edit history via /references prefix query where supported."""
    year_dir = RAW_ROOT / str(year)
    done_marker = year_dir / "review_references__done.json"
    if done_marker.exists():
        info = json.loads(done_marker.read_text(encoding="utf-8"))
        print(f"  [{year}] review_references: already complete ({info.get('public_review_refs')} refs); skipping.", flush=True)
        return info

    # Prefix pattern for review references per year
    if year == 2017:
        inv_prefix = "ICLR.cc/2017/conference/-/paper.*"
    elif year in (2018, 2019):
        inv_prefix = f"ICLR.cc/{year}/Conference/-/Paper.*"
    else:
        inv_prefix = f"ICLR.cc/{year}/Conference/Paper.*"

    review_re = re.compile(r"(official/review|Official_Review)$")
    ref_page_size = 1000
    offset = 0
    page_idx = 0
    total_raw_refs = 0
    kept_review_refs = 0
    t0 = time.time()

    print(f"  [{year}] review_references ({inv_prefix}): downloading...", flush=True)
    while True:
        page_file = year_dir / f"review_references_page_{page_idx:04d}.json"
        if page_file.exists():
            cached = json.loads(page_file.read_text(encoding="utf-8"))
            raw_len = cached["raw_count"]
            total_raw_refs += raw_len
            kept_review_refs += len(cached["references"])
            if raw_len < ref_page_size:
                break
            offset += ref_page_size
            page_idx += 1
            continue

        resp = client.get_json(
            "/references",
            {"invitation": inv_prefix, "limit": ref_page_size, "offset": offset},
        )
        refs = resp.get("references") or []
        raw_len = len(refs)

        # Keep only publicly readable Official Review references (minimal fields needed for rating edit history)
        kept = []
        for ref in refs:
            if not is_public_note(ref):
                continue
            rinv = ref.get("invitation", "")
            if not review_re.search(rinv):
                continue
            content = ref.get("content") or {}
            kept.append(
                {
                    "id": ref.get("id"),
                    "referent": ref.get("referent"),
                    "forum": ref.get("forum"),
                    "invitation": rinv,
                    "tcdate": ref.get("tcdate"),
                    "cdate": ref.get("cdate"),
                    "tmdate": ref.get("tmdate"),
                    "rating": content.get("rating"),
                    "recommendation": content.get("recommendation"),
                    "confidence": content.get("confidence"),
                }
            )

        _write_json_atomic(
            page_file,
            {
                "invitation_prefix": inv_prefix,
                "offset": offset,
                "raw_count": raw_len,
                "fetched_utc": datetime.now(timezone.utc).isoformat(),
                "references": kept,
            },
        )
        total_raw_refs += raw_len
        kept_review_refs += len(kept)

        if (page_idx + 1) % 20 == 0 or raw_len < ref_page_size:
            print(
                f"    [{year}] review_references: page {page_idx + 1} | raw={total_raw_refs:,} kept_reviews={kept_review_refs:,} | {time.time() - t0:.0f}s",
                flush=True,
            )

        if raw_len < ref_page_size:
            break
        offset += ref_page_size
        page_idx += 1

    info = {
        "invitation_prefix": inv_prefix,
        "total_raw_refs": total_raw_refs,
        "public_review_refs": kept_review_refs,
        "pages": page_idx + 1,
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    _write_json_atomic(done_marker, info)
    return info


def download_years(years: list[int], include_v1_refs: bool = False) -> dict[str, Any]:
    """Download public submissions and directReplies for requested years."""
    RAW_ROOT.mkdir(parents=True, exist_ok=True)
    meta = json.loads(DOWNLOAD_META_PATH.read_text(encoding="utf-8")) if DOWNLOAD_META_PATH.exists() else {"years": {}}

    c1: OpenReviewSession | None = None
    c2: OpenReviewSession | None = None

    for year in years:
        year_dir = RAW_ROOT / str(year)
        year_dir.mkdir(parents=True, exist_ok=True)
        yr_meta = meta["years"].get(str(year), {"invitations": {}})

        if year <= 2023:
            if c1 is None:
                c1 = OpenReviewSession("https://api.openreview.net", api_version=1)
            for slug, inv in V1_YEAR_INVITATIONS[year]:
                yr_meta["invitations"][slug] = download_paginated_notes(c1, year_dir, slug, inv)
            if include_v1_refs:
                yr_meta["review_references"] = download_v1_review_references(c1, year)
        else:
            if c2 is None:
                c2 = OpenReviewSession("https://api2.openreview.net", api_version=2)
            inv = f"ICLR.cc/{year}/Conference/-/Submission"
            yr_meta["invitations"]["submission"] = download_paginated_notes(c2, year_dir, "submission", inv)

        meta["years"][str(year)] = yr_meta
        meta["updated_utc"] = datetime.now(timezone.utc).isoformat()
        _write_json_atomic(DOWNLOAD_META_PATH, meta)

    return meta


# ---------------------------------------------------------------------------
# Parsing & Parquet construction
# ---------------------------------------------------------------------------

def _unwrap(val: Any) -> Any:
    """Unwrap API v2 {'value': x} field wrappers while leaving API v1 plain values intact."""
    if isinstance(val, dict) and "value" in val and set(val.keys()).issubset({"value", "readers", "nonreaders", "param"}):
        return val["value"]
    return val


def _get_field(content: dict[str, Any], *names: str) -> Any:
    for n in names:
        if n in content and content[n] is not None:
            v = _unwrap(content[n])
            if v is not None:
                return v
    return None


def _parse_leading_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    m = re.match(r"^(-?\d+(?:\.\d+)?)", s)
    return float(m.group(1)) if m else None


def _to_str(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, list):
        return "; ".join(str(x) for x in val if x is not None) or None
    s = str(val).strip()
    return s if s else None


def _extract_authors(content: dict[str, Any]) -> tuple[list[str], list[str | None]]:
    """Extract ordered public author names and OpenReview ~ profile IDs (never raw emails)."""
    raw_authors = _get_field(content, "authors")
    raw_authorids = _get_field(content, "authorids")

    names: list[str] = []
    pids: list[str | None] = []

    if isinstance(raw_authors, list) and raw_authors and isinstance(raw_authors[0], dict):
        # ICLR 2027 structured author dicts: {'username': '~...', 'fullname': '...', 'institutions': [...]}
        for item in raw_authors:
            if not isinstance(item, dict):
                continue
            fullname = str(item.get("fullname") or item.get("name") or "").strip()
            if not fullname or fullname.lower() == "anonymous":
                continue
            uname = item.get("username") or item.get("id")
            pid = str(uname).strip() if (isinstance(uname, str) and uname.strip().startswith("~")) else None
            names.append(fullname)
            pids.append(pid)
        return names, pids

    if not isinstance(raw_authors, list):
        return [], []

    id_list = raw_authorids if isinstance(raw_authorids, list) else []
    for idx, a in enumerate(raw_authors):
        if a is None:
            continue
        nm = str(a).strip()
        if not nm or nm.lower() == "anonymous":
            continue
        raw_id = id_list[idx] if idx < len(id_list) else None
        pid: str | None = None
        if isinstance(raw_id, str):
            cand = raw_id.strip()
            # Store OpenReview profile IDs (~...) only; never store email addresses
            if cand.startswith("~") and "@" not in cand:
                pid = cand
        names.append(nm)
        pids.append(pid)

    return names, pids


def _reply_invitations(reply: dict[str, Any]) -> list[str]:
    invs = reply.get("invitations")
    if isinstance(invs, list) and invs:
        return [str(x) for x in invs]
    inv = reply.get("invitation")
    return [str(inv)] if inv else []


def _classify_reply(year: int, reply: dict[str, Any]) -> str | None:
    invs = _reply_invitations(reply)
    joined = " ".join(invs)

    if year == 2017:
        if any(i.endswith("/official/review") for i in invs):
            return "review"
        if any(i.endswith("/acceptance") for i in invs):
            return "decision"
        return None

    # Exclude public/reader reviews; keep only official reviews
    if any(re.search(r"/-/Official_Review$|/Official_Review$", i) for i in invs):
        return "review"
    if any(re.search(r"/-/Meta_Review$|/Meta_Review$", i) for i in invs):
        return "meta_review"
    if any(re.search(r"/-/(Acceptance_Decision|Decision)$", i) for i in invs):
        return "decision"
    if any(re.search(r"/-/(Withdraw|Withdrawal|Withdraw_Submission)$|/Withdraw_Submission$", i) for i in invs):
        return "withdrawal"
    if any(re.search(r"/-/(Desk_Reject|Desk_Rejection)$", i) for i in invs):
        return "desk_rejection"
    if "Official_Review" in joined and "Ethics" not in joined:
        return "review"
    return None


def _normalize_status(
    year: int,
    source_slug: str,
    venue_raw: str | None,
    venueid_raw: str | None,
    decision_raw: str | None,
    has_withdrawal_reply: bool,
    has_desk_reject_reply: bool,
) -> str:
    """Map year-specific venue/decision/invitation markers to a canonical paper status."""
    vid = (venueid_raw or "").lower()
    ven = (venue_raw or "").lower()
    dec = (decision_raw or "").lower()

    # For API v2 (2024-2027), content.venueid is the authoritative final state (handles reverted withdrawals).
    if year >= 2024 and venueid_raw:
        if "withdrawn_submission" in vid:
            return "withdrawn"
        if "desk_rejected_submission" in vid:
            return "desk_rejected"
        if "rejected_submission" in vid:
            return "rejected"
        if vid == f"iclr.cc/{year}/conference":
            combined = f"{dec} | {ven}"
            if "oral" in combined or "notable-top-5%" in combined or "top 5%" in combined or "talk" in combined:
                return "accepted_oral"
            if "spotlight" in combined or "notable-top-25%" in combined or "top 25%" in combined:
                return "accepted_spotlight"
            if "poster" in combined:
                return "accepted_poster"
            return "accepted_other"
        if vid.endswith("/submission"):
            return "under_review" if year == 2027 else "rejected"

    # For API v1 (2017-2023), the submission invitation distinguishes active/withdrawn/desk-rejected.
    if source_slug == "withdrawn_submission":
        return "withdrawn"
    if source_slug == "desk_rejected_submission":
        return "desk_rejected"
    if not dec and (has_withdrawal_reply or "withdrawn" in vid or "withdrawn" in ven):
        return "withdrawn"
    if not dec and (has_desk_reject_reply or "desk_rejected" in vid or "desk rejected" in ven):
        return "desk_rejected"

    combined = f"{dec} | {ven}"
    if "reject" in dec and "accept" not in dec:
        return "rejected"
    if "invite to workshop" in dec:
        return "rejected"
    if "accept" in dec:
        if "oral" in combined or "notable-top-5%" in combined or "top 5%" in combined or "talk" in combined:
            return "accepted_oral"
        if "spotlight" in combined or "notable-top-25%" in combined or "top 25%" in combined:
            return "accepted_spotlight"
        if "poster" in combined:
            return "accepted_poster"
        return "accepted_other"

    if "rejected_submission" in vid or "submitted to iclr" in ven:
        return "under_review" if year == 2027 else "rejected"

    return "rejected" if dec else "unknown"


def _extract_reviewer_anon_id(reply: dict[str, Any]) -> str | None:
    sigs = reply.get("signatures") or []
    if not sigs:
        return None
    sig = str(sigs[0])
    return sig.split("/")[-1] if "/" in sig else sig


def _load_v1_review_rating_history(year: int) -> dict[str, tuple[float | None, float | None, int]]:
    """Return {review_id: (first_rating, final_rating, n_versions)} from saved v1 reference pages."""
    year_dir = RAW_ROOT / str(year)
    ref_files = sorted(year_dir.glob("review_references_page_*.json"))
    if not ref_files:
        return {}

    versions: dict[str, list[tuple[int, float | None]]] = {}
    for rf in ref_files:
        payload = json.loads(rf.read_text(encoding="utf-8"))
        for ref in payload.get("references", []):
            rid = ref.get("referent")
            if not rid:
                continue
            ts = ref.get("tcdate") or ref.get("cdate") or ref.get("tmdate") or 0
            r_raw = ref.get("rating") if ref.get("rating") is not None else ref.get("recommendation")
            r_num = _parse_leading_float(r_raw)
            versions.setdefault(rid, []).append((int(ts), r_num))

    history: dict[str, tuple[float | None, float | None, int]] = {}
    for rid, items in versions.items():
        items.sort(key=lambda x: x[0])
        non_null = [r for _, r in items if r is not None]
        first_r = non_null[0] if non_null else None
        last_r = non_null[-1] if non_null else None
        history[rid] = (first_r, last_r, len(items))
    return history


REVIEW_TEXT_FIELDS = (
    "review",
    "summary_of_the_paper",
    "main_review",
    "summary_of_the_review",
    "strength_and_weaknesses",
    "clarity,_quality,_novelty_and_reproducibility",
    "summary",
    "strengths",
    "weaknesses",
    "questions",
    "paper_summary",
    "critical_strengths",
    "critical_weaknesses",
    "questions_for_authors",
)


def build_parquets(years: list[int]) -> dict[str, Any]:
    """Parse raw public OpenReview JSON batches into papers, reviews, and authorships parquet files."""
    INTERIM_DIR.mkdir(parents=True, exist_ok=True)

    papers_rows: list[dict[str, Any]] = []
    reviews_rows: list[dict[str, Any]] = []
    authorships_rows: list[dict[str, Any]] = []
    seen_papers: set[str] = set()
    seen_reviews: set[str] = set()
    summary_by_year: dict[str, Any] = {}

    for year in years:
        year_dir = RAW_ROOT / str(year)
        if not year_dir.exists():
            print(f"  Skipping {year}: {year_dir} does not exist.", flush=True)
            continue

        page_files = sorted(
            p for p in year_dir.glob("*_page_*.json") if not p.name.startswith("review_references_")
        )
        v1_hist = _load_v1_review_rating_history(year) if year <= 2023 else {}

        yr_status_counts: Counter[str] = Counter()
        yr_review_count = 0
        yr_authorship_count = 0
        yr_papers_4plus_reviews = 0
        yr_has_rating_history = 0
        yr_rating_changed = 0

        for pf in page_files:
            slug = pf.name.split("_page_")[0]
            payload = json.loads(pf.read_text(encoding="utf-8"))
            for note in payload.get("notes", []):
                if not is_public_note(note):
                    continue
                paper_id = str(note.get("forum") or note.get("id"))
                if paper_id in seen_papers:
                    continue
                seen_papers.add(paper_id)

                content = note.get("content") or {}
                title = _to_str(_get_field(content, "title"))
                abstract = _to_str(_get_field(content, "abstract"))
                kw_val = _get_field(content, "keywords")
                keywords = [str(k).strip() for k in kw_val if k is not None and str(k).strip()] if isinstance(kw_val, list) else []
                primary_area = _to_str(
                    _get_field(
                        content,
                        "primary_area",
                        "Please_choose_the_closest_area_that_your_submission_falls_into",
                    )
                )
                venue_raw = _to_str(_get_field(content, "venue"))
                venueid_raw = _to_str(_get_field(content, "venueid"))
                authors, author_pids = _extract_authors(content)

                # Inspect directReplies
                replies = (note.get("details") or {}).get("directReplies") or []
                decision_raw: str | None = None
                decision_text: str | None = None
                meta_rec: str | None = None
                meta_text: str | None = None
                has_withdrawal_reply = False
                has_desk_reject_reply = False
                paper_reviews: list[dict[str, Any]] = []

                for rep in replies:
                    if not isinstance(rep, dict) or not is_public_note(rep):
                        continue
                    rtype = _classify_reply(year, rep)
                    if rtype is None:
                        continue
                    rc = rep.get("content") or {}

                    if rtype == "withdrawal":
                        has_withdrawal_reply = True
                    elif rtype == "desk_rejection":
                        has_desk_reject_reply = True
                    elif rtype == "decision":
                        d_val = _to_str(_get_field(rc, "decision"))
                        if d_val:
                            decision_raw = d_val
                        d_txt_parts = [
                            _to_str(_get_field(rc, k))
                            for k in (
                                "comment",
                                "metareview:_summary,_strengths_and_weaknesses",
                                "justification_for_why_not_higher_score",
                                "justification_for_why_not_lower_score",
                            )
                        ]
                        d_txt = "\n\n".join(x for x in d_txt_parts if x)
                        if d_txt:
                            decision_text = d_txt
                        # In 2023 the metareview text lives inside the Decision note
                        if year == 2023 and not meta_text:
                            m23 = _to_str(_get_field(rc, "metareview:_summary,_strengths_and_weaknesses"))
                            if m23:
                                meta_text = m23
                    elif rtype == "meta_review":
                        m_rec = _to_str(_get_field(rc, "recommendation", "decision"))
                        if m_rec:
                            meta_rec = m_rec
                        m_txt_parts = [
                            _to_str(_get_field(rc, k))
                            for k in (
                                "metareview",
                                "summary",
                                "reviewer_concerns",
                                "reviewer_scores",
                                "justification_for_why_not_higher_score",
                                "justification_for_why_not_lower_score",
                                "additional_comments_on_reviewer_discussion",
                            )
                        ]
                        m_txt = "\n\n".join(x for x in m_txt_parts if x)
                        if m_txt:
                            meta_text = m_txt
                        # In ICLR 2019, Meta_Review recommendation IS the final decision
                        if year == 2019 and m_rec and not decision_raw:
                            decision_raw = m_rec
                            if not decision_text and m_txt:
                                decision_text = m_txt
                    elif rtype == "review":
                        rev_id = str(rep.get("id"))
                        if rev_id in seen_reviews:
                            continue
                        seen_reviews.add(rev_id)

                        rating_raw = _to_str(_get_field(rc, "rating", "recommendation"))
                        rating_num = _parse_leading_float(rating_raw)
                        conf_raw = _to_str(_get_field(rc, "confidence"))
                        conf_num = _parse_leading_float(conf_raw)

                        soundness = _parse_leading_float(_get_field(rc, "soundness"))
                        presentation = _parse_leading_float(_get_field(rc, "presentation"))
                        contribution = _parse_leading_float(_get_field(rc, "contribution"))
                        informativeness = _parse_leading_float(_get_field(rc, "informativeness"))
                        correctness = _parse_leading_float(_get_field(rc, "correctness"))
                        tech_nov = _parse_leading_float(_get_field(rc, "technical_novelty_and_significance"))
                        emp_nov = _parse_leading_float(_get_field(rc, "empirical_novelty_and_significance"))

                        exp_assess = _to_str(_get_field(rc, "experience_assessment"))
                        thorough = _to_str(_get_field(rc, "review_assessment:_thoroughness_in_paper_reading"))
                        check_exp = _to_str(_get_field(rc, "review_assessment:_checking_correctness_of_experiments"))
                        check_thy = _to_str(
                            _get_field(rc, "review_assessment:_checking_correctness_of_derivations_and_theory")
                        )
                        ethics_flag = _to_str(_get_field(rc, "flag_for_ethics_review"))

                        # Collect all sub-score / categorical fields into a JSON map
                        subscores: dict[str, Any] = {}
                        skip_for_subscores = set(REVIEW_TEXT_FIELDS) | {"title", "rating", "recommendation", "confidence", "code_of_conduct"}
                        for k, raw_v in rc.items():
                            if k in skip_for_subscores:
                                continue
                            uval = _unwrap(raw_v)
                            if uval is not None:
                                subscores[k] = uval

                        # Review length across all text sections of the review form
                        text_parts = []
                        for tf in REVIEW_TEXT_FIELDS:
                            tv = _to_str(_get_field(rc, tf))
                            if tv:
                                text_parts.append(tv)
                        review_len = sum(len(t) for t in text_parts)

                        cdate_ms = rep.get("cdate") if rep.get("cdate") is not None else rep.get("tcdate")
                        tcdate_ms = rep.get("tcdate")
                        mdate_ms = rep.get("mdate") if rep.get("mdate") is not None else rep.get("tmdate")
                        tmdate_ms = rep.get("tmdate")

                        # Edit history (first & final rating) where available
                        first_rating: float | None = None
                        rating_history_source: str | None = None
                        if rev_id in v1_hist:
                            fr, _lr, n_ver = v1_hist[rev_id]
                            if fr is not None:
                                first_rating = fr
                                rating_history_source = f"v1_references(n={n_ver})"
                                yr_has_rating_history += 1
                                if rating_num is not None and fr != rating_num:
                                    yr_rating_changed += 1
                        elif tcdate_ms is not None and tmdate_ms is not None and int(tmdate_ms) <= int(tcdate_ms) + 1000:
                            # Unmodified review (never edited after creation)
                            first_rating = rating_num
                            rating_history_source = "unmodified"
                            if first_rating is not None:
                                yr_has_rating_history += 1

                        paper_reviews.append(
                            {
                                "review_id": rev_id,
                                "paper_id": paper_id,
                                "year": year,
                                "reviewer_anon_id": _extract_reviewer_anon_id(rep),
                                "rating": rating_num,
                                "rating_raw": rating_raw,
                                "confidence": conf_num,
                                "confidence_raw": conf_raw,
                                "soundness": soundness,
                                "presentation": presentation,
                                "contribution": contribution,
                                "informativeness": informativeness,
                                "correctness": correctness,
                                "technical_novelty_and_significance": tech_nov,
                                "empirical_novelty_and_significance": emp_nov,
                                "experience_assessment": exp_assess,
                                "thoroughness_in_paper_reading": thorough,
                                "checking_correctness_of_experiments": check_exp,
                                "checking_correctness_of_derivations_and_theory": check_thy,
                                "flag_for_ethics_review": ethics_flag,
                                "subscores_json": json.dumps(subscores, ensure_ascii=False, sort_keys=True) if subscores else None,
                                "review_length_chars": review_len,
                                "cdate_ms": int(cdate_ms) if cdate_ms is not None else None,
                                "tcdate_ms": int(tcdate_ms) if tcdate_ms is not None else None,
                                "mdate_ms": int(mdate_ms) if mdate_ms is not None else None,
                                "tmdate_ms": int(tmdate_ms) if tmdate_ms is not None else None,
                                "first_rating": first_rating,
                                "final_rating": rating_num,
                                "rating_history_source": rating_history_source,
                                "iclr2026_rating_reset_flag": year == 2026,
                            }
                        )

                status = _normalize_status(
                    year=year,
                    source_slug=slug,
                    venue_raw=venue_raw,
                    venueid_raw=venueid_raw,
                    decision_raw=decision_raw,
                    has_withdrawal_reply=has_withdrawal_reply,
                    has_desk_reject_reply=has_desk_reject_reply,
                )
                yr_status_counts[status] += 1
                yr_review_count += len(paper_reviews)
                if len(paper_reviews) >= 4:
                    yr_papers_4plus_reviews += 1

                reviews_rows.extend(paper_reviews)

                n_auth = len(authors)
                for pos, (aname, apid) in enumerate(zip(authors, author_pids), start=1):
                    authorships_rows.append(
                        {
                            "paper_id": paper_id,
                            "year": year,
                            "author_position": pos,
                            "author_name": aname,
                            "profile_id": apid,
                            "n_authors": n_auth,
                        }
                    )
                    yr_authorship_count += 1

                p_cdate = note.get("cdate") if note.get("cdate") is not None else note.get("tcdate")
                p_tmdate = note.get("tmdate") if note.get("tmdate") is not None else note.get("mdate")

                papers_rows.append(
                    {
                        "paper_id": paper_id,
                        "year": year,
                        "number": int(note["number"]) if note.get("number") is not None else None,
                        "title": title,
                        "abstract": abstract,
                        "keywords": keywords,
                        "primary_area": primary_area,
                        "authors": authors,
                        "author_profile_ids": author_pids,
                        "n_authors": n_auth,
                        "n_reviews": len(paper_reviews),
                        "status": status,
                        "venue_raw": venue_raw,
                        "venueid_raw": venueid_raw,
                        "decision_raw": decision_raw,
                        "decision_text": decision_text,
                        "meta_review_recommendation": meta_rec,
                        "meta_review_text": meta_text,
                        "cdate_ms": int(p_cdate) if p_cdate is not None else None,
                        "tmdate_ms": int(p_tmdate) if p_tmdate is not None else None,
                        "iclr2026_rating_reset_flag": year == 2026,
                    }
                )

        summary_by_year[str(year)] = {
            "total_papers": sum(yr_status_counts.values()),
            "status_counts": dict(sorted(yr_status_counts.items())),
            "papers_with_4plus_reviews": yr_papers_4plus_reviews,
            "total_reviews": yr_review_count,
            "reviews_with_first_rating": yr_has_rating_history,
            "reviews_with_rating_change": yr_rating_changed,
            "total_authorships": yr_authorship_count,
        }
        print(
            f"  Built {year}: papers={sum(yr_status_counts.values()):,}, reviews={yr_review_count:,}, "
            f"authorships={yr_authorship_count:,}, statuses={dict(sorted(yr_status_counts.items()))}",
            flush=True,
        )

    papers_schema = pa.schema(
        [
            ("paper_id", pa.string()),
            ("year", pa.int32()),
            ("number", pa.int32()),
            ("title", pa.string()),
            ("abstract", pa.string()),
            ("keywords", pa.list_(pa.string())),
            ("primary_area", pa.string()),
            ("authors", pa.list_(pa.string())),
            ("author_profile_ids", pa.list_(pa.string())),
            ("n_authors", pa.int32()),
            ("n_reviews", pa.int32()),
            ("status", pa.string()),
            ("venue_raw", pa.string()),
            ("venueid_raw", pa.string()),
            ("decision_raw", pa.string()),
            ("decision_text", pa.string()),
            ("meta_review_recommendation", pa.string()),
            ("meta_review_text", pa.string()),
            ("cdate_ms", pa.int64()),
            ("tmdate_ms", pa.int64()),
            ("iclr2026_rating_reset_flag", pa.bool_()),
        ]
    )
    reviews_schema = pa.schema(
        [
            ("review_id", pa.string()),
            ("paper_id", pa.string()),
            ("year", pa.int32()),
            ("reviewer_anon_id", pa.string()),
            ("rating", pa.float64()),
            ("rating_raw", pa.string()),
            ("confidence", pa.float64()),
            ("confidence_raw", pa.string()),
            ("soundness", pa.float64()),
            ("presentation", pa.float64()),
            ("contribution", pa.float64()),
            ("informativeness", pa.float64()),
            ("correctness", pa.float64()),
            ("technical_novelty_and_significance", pa.float64()),
            ("empirical_novelty_and_significance", pa.float64()),
            ("experience_assessment", pa.string()),
            ("thoroughness_in_paper_reading", pa.string()),
            ("checking_correctness_of_experiments", pa.string()),
            ("checking_correctness_of_derivations_and_theory", pa.string()),
            ("flag_for_ethics_review", pa.string()),
            ("subscores_json", pa.string()),
            ("review_length_chars", pa.int32()),
            ("cdate_ms", pa.int64()),
            ("tcdate_ms", pa.int64()),
            ("mdate_ms", pa.int64()),
            ("tmdate_ms", pa.int64()),
            ("first_rating", pa.float64()),
            ("final_rating", pa.float64()),
            ("rating_history_source", pa.string()),
            ("iclr2026_rating_reset_flag", pa.bool_()),
        ]
    )
    authorships_schema = pa.schema(
        [
            ("paper_id", pa.string()),
            ("year", pa.int32()),
            ("author_position", pa.int32()),
            ("author_name", pa.string()),
            ("profile_id", pa.string()),
            ("n_authors", pa.int32()),
        ]
    )

    pq.write_table(pa.Table.from_pylist(papers_rows, schema=papers_schema), PAPERS_PATH, compression="zstd")
    pq.write_table(pa.Table.from_pylist(reviews_rows, schema=reviews_schema), REVIEWS_PATH, compression="zstd")
    pq.write_table(pa.Table.from_pylist(authorships_rows, schema=authorships_schema), AUTHORSHIPS_PATH, compression="zstd")

    summary = {
        "built_utc": datetime.now(timezone.utc).isoformat(),
        "total_papers": len(papers_rows),
        "total_reviews": len(reviews_rows),
        "total_authorships": len(authorships_rows),
        "by_year": summary_by_year,
    }
    _write_json_atomic(RAW_ROOT / "build_summary.json", summary)
    print(
        f"Wrote {PAPERS_PATH} ({len(papers_rows):,}), {REVIEWS_PATH} ({len(reviews_rows):,}), "
        f"{AUTHORSHIPS_PATH} ({len(authorships_rows):,}).",
        flush=True,
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect public ICLR 2017-2027 OpenReview data.")
    parser.add_argument("action", nargs="?", choices=["all", "download", "build"], default="all")
    parser.add_argument(
        "--years",
        type=int,
        nargs="+",
        default=ALL_YEARS,
        help="Years to process (default: 2017..2027).",
    )
    parser.add_argument(
        "--include-v1-refs",
        action="store_true",
        help="Also download API v1 review /references for first/final rating edit history.",
    )
    args = parser.parse_args()

    if args.action in ("all", "download"):
        download_years(args.years, include_v1_refs=args.include_v1_refs)
    if args.action in ("all", "build"):
        build_parquets(args.years)


if __name__ == "__main__":
    main()
