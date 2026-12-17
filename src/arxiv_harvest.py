"""Harvest arXiv metadata via the official OAI-PMH v2.0 service.

Harvests sets cs, stat, eess, math, physics, and q-bio with datestamps from
2016-01-01 to today using metadataPrefix=arXiv, keeping to arXiv's published
rate limit (at most 1 request every 3 seconds, single connection) with retry
and exponential backoff, resumable via saved resumption tokens.

Raw XML responses are stored compressed under data/raw/arxiv/<set>/ and parsed
into data/interim/arxiv.parquet with duplicates dropped by arxiv_id.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import requests
from lxml import etree

OAI_BASE_URL = "https://oaipmh.arxiv.org/oai"
METADATA_PREFIX = "arXiv"
DEFAULT_FROM_DATE = "2016-01-01"
DEFAULT_SETS = ["q-bio", "stat", "eess", "cs", "math", "physics"]
PARSE_SET_ORDER = ["cs", "stat", "eess", "math", "physics", "q-bio"]

# arXiv Terms of Use: no more than 1 request every 3 seconds, 1 connection at a time.
MIN_REQUEST_INTERVAL_SEC = 3.1
MIN_POST_RESPONSE_GAP_SEC = 0.5
REQUEST_TIMEOUT_SEC = 120
MAX_RETRIES = 12
USER_AGENT = "review-luck-research/1.0 (academic peer-review metadata harvest)"

RAW_DIR = Path("data/raw/arxiv")
OUT_PARQUET = Path("data/interim/arxiv.parquet")
META_JSON = RAW_DIR / "harvest_metadata.json"

OAI_NS = "http://www.openarchives.org/OAI/2.0/"
ARXIV_NS = "http://arxiv.org/OAI/arXiv/"
NS = {"oai": OAI_NS, "ax": ARXIV_NS}

WS_RE = re.compile(r"\s+")

PARQUET_SCHEMA = pa.schema(
    [
        ("arxiv_id", pa.string()),
        ("title", pa.string()),
        ("authors", pa.list_(pa.string())),
        ("created", pa.string()),
        ("updated", pa.string()),
        ("categories", pa.string()),
        ("abstract", pa.string()),
    ]
)


def collapse_ws(text: str | None) -> str:
    if not text:
        return ""
    return WS_RE.sub(" ", text).strip()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def atomic_write_json(path: Path, obj: Any) -> None:
    payload = json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")
    atomic_write_bytes(path, payload)


class OAIClient:
    """Single-connection, rate-limited OAI-PMH client with backoff."""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self._last_req_start = 0.0
        self._last_resp_end = 0.0

    def _pace(self) -> None:
        now = time.monotonic()
        wait_start = MIN_REQUEST_INTERVAL_SEC - (now - self._last_req_start)
        wait_end = MIN_POST_RESPONSE_GAP_SEC - (now - self._last_resp_end)
        wait = max(wait_start, wait_end, 0.0)
        if wait > 0:
            time.sleep(wait)

    def fetch(self, params: dict[str, str]) -> bytes:
        for attempt in range(MAX_RETRIES):
            self._pace()
            self._last_req_start = time.monotonic()
            try:
                resp = self.session.get(OAI_BASE_URL, params=params, timeout=REQUEST_TIMEOUT_SEC)
                self._last_resp_end = time.monotonic()
            except (requests.RequestException, TimeoutError) as exc:
                self._last_resp_end = time.monotonic()
                wait = min(180.0, 5.0 * (2 ** min(attempt, 5)))
                print(
                    f"  [retry {attempt + 1}/{MAX_RETRIES}] network error: {exc}; sleeping {wait:.1f}s",
                    flush=True,
                )
                time.sleep(wait)
                continue

            if resp.status_code == 200:
                content = resp.content
                # Validate XML completeness before accepting the response
                try:
                    etree.fromstring(content)
                    return content
                except etree.XMLSyntaxError as exc:
                    wait = min(120.0, 5.0 * (2 ** min(attempt, 4)))
                    print(
                        f"  [retry {attempt + 1}/{MAX_RETRIES}] malformed XML ({len(content)} B): {exc}; sleeping {wait:.1f}s",
                        flush=True,
                    )
                    time.sleep(wait)
                    continue

            if resp.status_code in (429, 500, 502, 503, 504):
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.strip().isdigit():
                    wait = max(float(retry_after.strip()), 5.0)
                else:
                    wait = min(300.0, 10.0 * (2 ** min(attempt, 5)))
                print(
                    f"  [retry {attempt + 1}/{MAX_RETRIES}] HTTP {resp.status_code} (Retry-After={retry_after}); sleeping {wait:.1f}s",
                    flush=True,
                )
                time.sleep(wait)
                continue

            raise RuntimeError(f"Unexpected HTTP {resp.status_code} from OAI-PMH: {resp.text[:500]}")

        raise RuntimeError(f"Failed OAI-PMH request after {MAX_RETRIES} retries: {params}")


def load_state(set_name: str, from_date: str, until_date: str) -> dict[str, Any]:
    state_path = RAW_DIR / set_name / "state.json"
    if state_path.exists():
        return json.loads(state_path.read_text(encoding="utf-8"))
    return {
        "set": set_name,
        "from": from_date,
        "until": until_date,
        "pages_saved": 0,
        "records_seen": 0,
        "resumption_token": None,
        "token_expiration": None,
        "last_datestamp": None,
        "completed": False,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": None,
        "completed_at": None,
    }


def harvest_set(client: OAIClient, set_name: str, from_date: str, until_date: str) -> dict[str, Any]:
    set_dir = RAW_DIR / set_name
    set_dir.mkdir(parents=True, exist_ok=True)
    state_path = set_dir / "state.json"
    state = load_state(set_name, from_date, until_date)

    if state.get("completed"):
        print(
            f"[{set_name}] already completed ({state['pages_saved']} pages, {state['records_seen']:,} records).",
            flush=True,
        )
        return state

    print(
        f"[{set_name}] starting/resuming harvest (pages_saved={state['pages_saved']}, "
        f"records_seen={state['records_seen']:,}, last_datestamp={state.get('last_datestamp')}, "
        f"has_token={bool(state.get('resumption_token'))})",
        flush=True,
    )

    t_set = time.monotonic()
    pages_this_run = 0

    while True:
        token = state.get("resumption_token")
        if token:
            params = {"verb": "ListRecords", "resumptionToken": token}
        else:
            effective_from = state.get("last_datestamp") or from_date
            params = {
                "verb": "ListRecords",
                "metadataPrefix": METADATA_PREFIX,
                "set": set_name,
                "from": effective_from,
                "until": until_date,
            }

        t_req = time.monotonic()
        raw_xml = client.fetch(params)
        req_dt = time.monotonic() - t_req

        root = etree.fromstring(raw_xml)
        errors = root.xpath("//oai:error", namespaces=NS)
        if errors:
            code = errors[0].get("code", "")
            msg = (errors[0].text or "").strip()
            if code == "noRecordsMatch":
                print(f"[{set_name}] OAI noRecordsMatch; marking completed.", flush=True)
                state["resumption_token"] = None
                state["completed"] = True
                state["completed_at"] = datetime.now(timezone.utc).isoformat()
                state["updated_at"] = state["completed_at"]
                atomic_write_json(state_path, state)
                return state
            if code == "badResumptionToken" and token:
                fallback_from = state.get("last_datestamp") or from_date
                print(
                    f"[{set_name}] resumptionToken expired/rejected ({msg}); "
                    f"restarting cleanly from datestamp {fallback_from}.",
                    flush=True,
                )
                state["resumption_token"] = None
                state["token_expiration"] = None
                state["updated_at"] = datetime.now(timezone.utc).isoformat()
                atomic_write_json(state_path, state)
                continue
            raise RuntimeError(f"[{set_name}] OAI-PMH error code={code}: {msg}")

        records = root.xpath("//oai:ListRecords/oai:record", namespaces=NS)
        datestamps = root.xpath("//oai:ListRecords/oai:record/oai:header/oai:datestamp/text()", namespaces=NS)
        last_ds = datestamps[-1].strip() if datestamps else state.get("last_datestamp")

        tok_els = root.xpath("//oai:ListRecords/oai:resumptionToken", namespaces=NS)
        next_token: str | None = None
        tok_exp: str | None = None
        if tok_els:
            t_txt = (tok_els[0].text or "").strip()
            if t_txt:
                next_token = t_txt
                tok_exp = tok_els[0].get("expirationDate")

        page_num = int(state["pages_saved"]) + 1
        page_path = set_dir / f"page_{page_num:05d}.xml.gz"
        atomic_write_bytes(page_path, gzip.compress(raw_xml, compresslevel=5))

        state["pages_saved"] = page_num
        state["records_seen"] = int(state["records_seen"]) + len(records)
        state["last_datestamp"] = last_ds
        state["resumption_token"] = next_token
        state["token_expiration"] = tok_exp
        now_iso = datetime.now(timezone.utc).isoformat()
        state["updated_at"] = now_iso
        if not next_token:
            state["completed"] = True
            state["completed_at"] = now_iso
        atomic_write_json(state_path, state)

        pages_this_run += 1
        if pages_this_run == 1 or page_num % 10 == 0 or not next_token:
            elapsed = time.monotonic() - t_set
            rate = pages_this_run / max(elapsed, 0.1)
            print(
                f"  [{set_name}] page {page_num:04d} | +{len(records)} recs (total {state['records_seen']:,}) | "
                f"last_ds={last_ds} | req={req_dt:.1f}s | {rate * 60:.1f} pages/min | done={state['completed']}",
                flush=True,
            )

        if not next_token:
            return state


def parse_author(author_el: etree._Element) -> str:
    keyname = collapse_ws(author_el.findtext(f"{{{ARXIV_NS}}}keyname"))
    forenames = collapse_ws(author_el.findtext(f"{{{ARXIV_NS}}}forenames"))
    suffix = collapse_ws(author_el.findtext(f"{{{ARXIV_NS}}}suffix"))
    parts = [p for p in (forenames, keyname, suffix) if p]
    return " ".join(parts)


def parse_xml_gz_records(path: Path):
    """Yield parsed metadata tuples from one compressed OAI-PMH XML page."""
    with gzip.open(path, "rb") as fh:
        context = etree.iterparse(fh, events=("end",), tag=f"{{{OAI_NS}}}record")
        for _, rec_el in context:
            header = rec_el.find(f"{{{OAI_NS}}}header")
            if header is not None and header.get("status") == "deleted":
                rec_el.clear()
                continue
            meta = rec_el.find(f"{{{OAI_NS}}}metadata")
            if meta is None:
                rec_el.clear()
                continue
            ax = meta.find(f"{{{ARXIV_NS}}}arXiv")
            if ax is None:
                rec_el.clear()
                continue

            arxiv_id = collapse_ws(ax.findtext(f"{{{ARXIV_NS}}}id"))
            if not arxiv_id:
                rec_el.clear()
                continue

            title = collapse_ws(ax.findtext(f"{{{ARXIV_NS}}}title"))
            created = collapse_ws(ax.findtext(f"{{{ARXIV_NS}}}created")) or None
            updated = collapse_ws(ax.findtext(f"{{{ARXIV_NS}}}updated")) or None
            categories = collapse_ws(ax.findtext(f"{{{ARXIV_NS}}}categories"))
            abstract = collapse_ws(ax.findtext(f"{{{ARXIV_NS}}}abstract"))

            authors_el = ax.find(f"{{{ARXIV_NS}}}authors")
            authors: list[str] = []
            if authors_el is not None:
                for a_el in authors_el.findall(f"{{{ARXIV_NS}}}author"):
                    name = parse_author(a_el)
                    if name:
                        authors.append(name)

            yield (arxiv_id, title, authors, created, updated, categories, abstract)
            rec_el.clear()
            while rec_el.getprevious() is not None:
                del rec_el.getparent()[0]


def build_parquet(sets: list[str]) -> dict[str, Any]:
    """Stream-parse all raw XML pages across sets and write deduplicated parquet."""
    print(f"Building {OUT_PARQUET} from raw XML pages...", flush=True)
    t0 = time.monotonic()
    OUT_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    tmp_parquet = OUT_PARQUET.with_suffix(".parquet.tmp")

    seen_ids: set[str] = set()
    batch_cols: dict[str, list[Any]] = {
        "arxiv_id": [],
        "title": [],
        "authors": [],
        "created": [],
        "updated": [],
        "categories": [],
        "abstract": [],
    }
    batch_size = 50_000
    total_raw = 0
    total_unique = 0
    total_dups = 0
    per_set_stats: dict[str, dict[str, int]] = {}

    writer = pq.ParquetWriter(tmp_parquet, PARQUET_SCHEMA, compression="snappy")
    try:
        for set_name in sets:
            set_dir = RAW_DIR / set_name
            pages = sorted(set_dir.glob("page_*.xml.gz"))
            s_raw = 0
            s_new = 0
            for idx, page_path in enumerate(pages, 1):
                for row in parse_xml_gz_records(page_path):
                    s_raw += 1
                    total_raw += 1
                    aid = row[0]
                    if aid in seen_ids:
                        total_dups += 1
                        continue
                    seen_ids.add(aid)
                    s_new += 1
                    total_unique += 1
                    batch_cols["arxiv_id"].append(row[0])
                    batch_cols["title"].append(row[1])
                    batch_cols["authors"].append(row[2])
                    batch_cols["created"].append(row[3])
                    batch_cols["updated"].append(row[4])
                    batch_cols["categories"].append(row[5])
                    batch_cols["abstract"].append(row[6])
                    if len(batch_cols["arxiv_id"]) >= batch_size:
                        writer.write_table(pa.table(batch_cols, schema=PARQUET_SCHEMA))
                        for v in batch_cols.values():
                            v.clear()
                if idx % 100 == 0 or idx == len(pages):
                    print(
                        f"  [parse {set_name}] {idx}/{len(pages)} pages | set_raw={s_raw:,} | set_new={s_new:,} | unique={total_unique:,}",
                        flush=True,
                    )
            per_set_stats[set_name] = {"pages": len(pages), "raw_records": s_raw, "new_unique_records": s_new}

        if batch_cols["arxiv_id"]:
            writer.write_table(pa.table(batch_cols, schema=PARQUET_SCHEMA))
            for v in batch_cols.values():
                v.clear()
    finally:
        writer.close()

    os.replace(tmp_parquet, OUT_PARQUET)
    dt = time.monotonic() - t0
    summary = {
        "parquet_path": str(OUT_PARQUET),
        "total_raw_records": total_raw,
        "total_unique_records": total_unique,
        "duplicates_dropped": total_dups,
        "per_set_parse_stats": per_set_stats,
        "parse_seconds": round(dt, 2),
        "parsed_at": datetime.now(timezone.utc).isoformat(),
    }
    print(
        f"Wrote {OUT_PARQUET}: {total_unique:,} unique arXiv records "
        f"({total_raw:,} raw, {total_dups:,} duplicates dropped) in {dt:.1f}s.",
        flush=True,
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Harvest arXiv OAI-PMH metadata and build arxiv.parquet.")
    parser.add_argument("--from-date", default=DEFAULT_FROM_DATE, help="Inclusive OAI-PMH from datestamp (YYYY-MM-DD).")
    parser.add_argument(
        "--until-date",
        default=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        help="Inclusive OAI-PMH until datestamp (YYYY-MM-DD).",
    )
    parser.add_argument("--sets", nargs="+", default=DEFAULT_SETS, help="OAI-PMH sets to harvest.")
    parser.add_argument("--harvest-only", action="store_true", help="Only harvest raw XML pages.")
    parser.add_argument("--parse-only", action="store_true", help="Only parse already harvested XML pages.")
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    set_states: dict[str, Any] = {}

    if not args.parse_only:
        client = OAIClient()
        for set_name in args.sets:
            set_states[set_name] = harvest_set(client, set_name, args.from_date, args.until_date)

    parse_summary: dict[str, Any] | None = None
    if not args.harvest_only:
        parse_order = [s for s in PARSE_SET_ORDER if s in args.sets] + [s for s in args.sets if s not in PARSE_SET_ORDER]
        parse_summary = build_parquet(parse_order)

    meta = {
        "oai_base_url": OAI_BASE_URL,
        "metadata_prefix": METADATA_PREFIX,
        "from_date": args.from_date,
        "until_date": args.until_date,
        "sets": args.sets,
        "set_states": set_states,
        "parse_summary": parse_summary,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    atomic_write_json(META_JSON, meta)


if __name__ == "__main__":
    main()
