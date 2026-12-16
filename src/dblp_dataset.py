"""Download and parse the DBLP XML dump for ICLR, NeurIPS, and ICML main-track papers.

Main-track inclusion criteria (verified against the DBLP proceedings catalog):
- Records must be <inproceedings> elements (excluding publtype="withdrawn" and authorless front-matter).
- Parent <crossref> must match one of the main conference proceedings keys:
  - ICLR:    ^conf/iclr/\\d{4}$      (covers 2013-2026; note 2013-2016 paper keys use journals/corr/
                                      while 2017-2026 paper keys use conf/iclr/)
  - NeurIPS: ^conf/nips/\\d{4}N?$    (covers 1987-2025; 1996 uses conf/nips/1996N; paper keys use conf/nips/)
  - ICML:    ^conf/icml/\\d{4}$      (covers 1988-2025; paper keys use conf/icml/)

Workshop and non-main-track exclusion:
- Requiring exact year-only <crossref> keys excludes all workshop volumes (e.g. conf/iclr/2013w..2018w,
  conf/iclr/2019dgs, conf/iclr/2019drlsp, conf/iclr/2019rml, conf/icbinb/2025, conf/icml/2006sna,
  conf/icml/2015mlis, conf/icml/2020xxai, conf/icml/2022hcai, conf/icml/2025terrabytes,
  conf/nips/2008coa..2020ml4h), Tiny Papers tracks (conf/iclr/2023tiny, conf/iclr/2024tiny),
  ICML Position Papers (conf/icml/2025p), NeurIPS Competitions/Demos (conf/nips/*demo, 2022cellseg),
  and the standalone NeurIPS 2021 Datasets and Benchmarks proceedings (conf/nips/2021db).
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import requests
from lxml import etree

DBLP_XML_URL = "https://dblp.org/xml/dblp.xml.gz"
DBLP_DTD_URL = "https://dblp.org/xml/dblp.dtd"
RAW_DIR = Path("data/raw/dblp")
INTERIM_DIR = Path("data/interim")
PUBS_PATH = INTERIM_DIR / "dblp_pubs.parquet"
PERSONS_PATH = INTERIM_DIR / "dblp_persons.parquet"
META_PATH = RAW_DIR / "metadata.json"
SUMMARY_PATH = RAW_DIR / "parse_summary.json"

USER_AGENT = "iclr-peer-review-research/1.0"
CHUNK_SIZE_BYTES = 8 * 1024 * 1024  # 8 MiB per segment

MAIN_TRACK_CROSSREF_RES: list[tuple[str, re.Pattern[str]]] = [
    ("ICLR", re.compile(r"^conf/iclr/(\d{4})$")),
    ("NeurIPS", re.compile(r"^conf/nips/(\d{4})N?$")),
    ("ICML", re.compile(r"^conf/icml/(\d{4})$")),
]

DIAGNOSTIC_PREFIXES = ("conf/iclr/", "conf/nips/", "conf/neurips/", "conf/icml/")


def match_main_track(crossref: str) -> tuple[str, int] | None:
    """Return (venue, proceedings_year) if crossref is a main-track ICLR/NeurIPS/ICML volume."""
    for venue, pattern in MAIN_TRACK_CROSSREF_RES:
        m = pattern.match(crossref)
        if m:
            return venue, int(m.group(1))
    return None


def download_small_file(url: str, dest: Path, force: bool = False) -> dict[str, Any]:
    """Download a small file (such as dblp.dtd) with retries."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not force:
        r = requests.head(url, headers={"User-Agent": USER_AGENT}, timeout=30, allow_redirects=True)
        return {
            "url": url,
            "path": str(dest),
            "size_bytes": dest.stat().st_size,
            "last_modified": r.headers.get("Last-Modified"),
            "etag": r.headers.get("ETag"),
            "skipped_existing": True,
        }

    for attempt in range(5):
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=60)
            r.raise_for_status()
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(r.content)
            tmp.replace(dest)
            return {
                "url": url,
                "path": str(dest),
                "size_bytes": dest.stat().st_size,
                "last_modified": r.headers.get("Last-Modified"),
                "etag": r.headers.get("ETag"),
                "downloaded_utc": datetime.now(timezone.utc).isoformat(),
                "skipped_existing": False,
            }
        except Exception:
            if attempt == 4:
                raise
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"Failed to download {url}")


def download_large_file(
    url: str,
    dest: Path,
    workers: int = 8,
    chunk_size: int = CHUNK_SIZE_BYTES,
    force: bool = False,
) -> dict[str, Any]:
    """Download a large file using resumable HTTP Range segments with ETag validation."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not force:
        return {
            "url": url,
            "path": str(dest),
            "size_bytes": dest.stat().st_size,
            "skipped_existing": True,
        }

    head = requests.head(url, headers={"User-Agent": USER_AGENT}, timeout=30, allow_redirects=True)
    head.raise_for_status()
    total_size = int(head.headers["Content-Length"])
    last_modified = head.headers.get("Last-Modified")
    etag = head.headers.get("ETag")
    accept_ranges = head.headers.get("Accept-Ranges", "").lower()

    if accept_ranges != "bytes" or workers <= 1:
        raise RuntimeError(f"Server does not advertise byte ranges (Accept-Ranges={accept_ranges!r})")

    chunks_dir = dest.parent / f".{dest.name}.chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    state_file = chunks_dir / "state.json"

    if state_file.exists():
        prev = json.loads(state_file.read_text(encoding="utf-8"))
        if prev.get("etag") != etag or prev.get("total_size") != total_size or force:
            shutil.rmtree(chunks_dir)
            chunks_dir.mkdir(parents=True, exist_ok=True)

    state_file.write_text(
        json.dumps(
            {
                "url": url,
                "total_size": total_size,
                "last_modified": last_modified,
                "etag": etag,
                "chunk_size": chunk_size,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    segments: list[tuple[int, int, int]] = []
    idx = 0
    offset = 0
    while offset < total_size:
        end = min(offset + chunk_size - 1, total_size - 1)
        segments.append((idx, offset, end))
        idx += 1
        offset = end + 1

    lock = threading.Lock()
    completed_bytes = 0
    todo: list[tuple[int, int, int]] = []
    for seg_idx, start, end in segments:
        expected = end - start + 1
        cpath = chunks_dir / f"chunk_{seg_idx:05d}.bin"
        if cpath.exists() and cpath.stat().st_size == expected:
            completed_bytes += expected
        else:
            todo.append((seg_idx, start, end))

    t0 = time.time()
    downloaded_this_run = 0
    last_log = [t0]

    print(
        f"Downloading {dest.name}: {total_size / (1024**2):.1f} MB total, "
        f"{len(todo)}/{len(segments)} chunks remaining ({workers} workers)...",
        flush=True,
    )

    def fetch_segment(seg: tuple[int, int, int]) -> None:
        nonlocal completed_bytes, downloaded_this_run
        seg_idx, start, end = seg
        expected = end - start + 1
        cpath = chunks_dir / f"chunk_{seg_idx:05d}.bin"
        tmp = chunks_dir / f"chunk_{seg_idx:05d}.part"

        headers = {
            "User-Agent": USER_AGENT,
            "Range": f"bytes={start}-{end}",
        }
        if etag:
            headers["If-Match"] = etag

        for attempt in range(8):
            try:
                with requests.get(url, headers=headers, stream=True, timeout=(30, 120)) as r:
                    if r.status_code in (429, 500, 502, 503, 504):
                        raise requests.HTTPError(f"HTTP {r.status_code}", response=r)
                    if r.status_code != 206:
                        raise RuntimeError(f"Expected 206 for segment {seg_idx}, got {r.status_code}")
                    if etag and r.headers.get("ETag") and r.headers.get("ETag") != etag:
                        raise RuntimeError("ETag changed mid-download; restart download.")

                    got = 0
                    with open(tmp, "wb") as fh:
                        for block in r.iter_content(chunk_size=256 * 1024):
                            if not block:
                                continue
                            fh.write(block)
                            got += len(block)

                    if got != expected:
                        raise IOError(f"Segment {seg_idx} truncated: {got} != {expected}")

                tmp.replace(cpath)
                with lock:
                    completed_bytes += expected
                    downloaded_this_run += expected
                    now = time.time()
                    if now - last_log[0] >= 15 or completed_bytes == total_size:
                        pct = 100.0 * completed_bytes / total_size
                        rate = downloaded_this_run / max(now - t0, 1e-6) / (1024**2)
                        eta_s = (total_size - completed_bytes) / max(rate * (1024**2), 1.0)
                        print(
                            f"  {dest.name}: {completed_bytes / (1024**2):.1f} / {total_size / (1024**2):.1f} MB "
                            f"({pct:.1f}%) | {rate:.2f} MB/s | ETA {eta_s / 60:.1f}m",
                            flush=True,
                        )
                        last_log[0] = now
                return
            except Exception as exc:
                tmp.unlink(missing_ok=True)
                if attempt == 7:
                    raise
                wait = min(60, 2 ** (attempt + 1))
                print(f"  Segment {seg_idx} retry {attempt + 1}/8 after {exc} (sleep {wait}s)", flush=True)
                time.sleep(wait)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = [ex.submit(fetch_segment, seg) for seg in todo]
        for fut in as_completed(futures):
            fut.result()

    assembled = dest.with_suffix(dest.suffix + ".assembling")
    print(f"Assembling {len(segments)} chunks into {dest.name}...", flush=True)
    with open(assembled, "wb") as out:
        for seg_idx, start, end in segments:
            cpath = chunks_dir / f"chunk_{seg_idx:05d}.bin"
            expected = end - start + 1
            if not cpath.exists() or cpath.stat().st_size != expected:
                raise RuntimeError(f"Missing or invalid chunk {seg_idx}")
            with open(cpath, "rb") as src:
                shutil.copyfileobj(src, out, length=4 * 1024 * 1024)

    if assembled.stat().st_size != total_size:
        raise RuntimeError(f"Assembled size mismatch: {assembled.stat().st_size} != {total_size}")

    assembled.replace(dest)
    shutil.rmtree(chunks_dir, ignore_errors=True)
    print(f"Completed {dest.name} ({total_size / (1024**2):.1f} MB).", flush=True)

    return {
        "url": url,
        "path": str(dest),
        "size_bytes": dest.stat().st_size,
        "last_modified": last_modified,
        "etag": etag,
        "downloaded_utc": datetime.now(timezone.utc).isoformat(),
        "skipped_existing": False,
    }


def download_dblp(workers: int = 8, force: bool = False) -> dict[str, Any]:
    """Download dblp.dtd and dblp.xml.gz and record dump metadata."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dtd_info = download_small_file(DBLP_DTD_URL, RAW_DIR / "dblp.dtd", force=force)
    xml_info = download_large_file(DBLP_XML_URL, RAW_DIR / "dblp.xml.gz", workers=workers, force=force)

    meta = {}
    if META_PATH.exists():
        meta = json.loads(META_PATH.read_text(encoding="utf-8"))
    if not dtd_info.get("skipped_existing") or "dblp.dtd" not in meta:
        meta["dblp.dtd"] = dtd_info
    if not xml_info.get("skipped_existing") or "dblp.xml.gz" not in meta:
        meta["dblp.xml.gz"] = xml_info
    META_PATH.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _full_text(elem: etree._Element | None) -> str:
    if elem is None:
        return ""
    return "".join(elem.itertext()).strip()


def _resolve_pid(pid: str, redirects: dict[str, str]) -> str:
    seen: set[str] = set()
    cur = pid
    while cur in redirects and cur not in seen:
        seen.add(cur)
        cur = redirects[cur]
    return cur


def parse_dblp() -> dict[str, Any]:
    """Stream-parse dblp.xml.gz into dblp_pubs.parquet and dblp_persons.parquet."""
    xml_gz = (RAW_DIR / "dblp.xml.gz").resolve()
    dtd_path = (RAW_DIR / "dblp.dtd").resolve()
    if not xml_gz.exists() or not dtd_path.exists():
        raise FileNotFoundError(f"Expected {xml_gz} and {dtd_path} before parsing.")

    INTERIM_DIR.mkdir(parents=True, exist_ok=True)
    pubs_out = PUBS_PATH.resolve()
    persons_out = PERSONS_PATH.resolve()
    summary_out = SUMMARY_PATH.resolve()

    top_tags = (
        "article",
        "inproceedings",
        "proceedings",
        "book",
        "incollection",
        "phdthesis",
        "mastersthesis",
        "www",
        "person",
        "data",
    )

    raw_pubs: list[dict[str, Any]] = []
    excluded_counts: Counter[tuple[str, str, str]] = Counter()
    kept_key_prefixes: Counter[tuple[str, str]] = Counter()
    kept_publtypes: Counter[tuple[str, str]] = Counter()
    authorless_skipped = 0
    withdrawn_skipped = 0

    # Person records from <www key="homepages/...">
    author_to_pid: dict[str, str] = {}
    author_pid_collisions: list[tuple[str, str, str]] = []
    pid_redirects: dict[str, str] = {}
    person_records: list[tuple[str, list[str]]] = []

    t0 = time.time()
    n_records = 0
    orig_cwd = Path.cwd()
    try:
        # libxml2 resolves <!DOCTYPE dblp SYSTEM "dblp.dtd"> relative to cwd when reading a file object
        os.chdir(RAW_DIR)
        with gzip.open(xml_gz, "rb") as fh:
            context = etree.iterparse(
                fh,
                events=("end",),
                tag=top_tags,
                load_dtd=True,
                resolve_entities=True,
                huge_tree=True,
            )
            for _, elem in context:
                tag = elem.tag
                key = elem.attrib.get("key", "")
                n_records += 1

                if n_records % 2_000_000 == 0:
                    print(
                        f"  parsed {n_records / 1e6:.1f}M records in {time.time() - t0:.1f}s "
                        f"(matched pubs: {len(raw_pubs):,}, persons: {len(person_records):,})...",
                        flush=True,
                    )

                if tag == "inproceedings":
                    crossref = _full_text(elem.find("crossref"))
                    matched = match_main_track(crossref)
                    if matched is not None:
                        venue, proc_year = matched
                        publtype = elem.attrib.get("publtype", "")
                        if publtype == "withdrawn":
                            withdrawn_skipped += 1
                            excluded_counts[(crossref, _full_text(elem.find("booktitle")), "withdrawn")] += 1
                        else:
                            author_elems = elem.findall("author")
                            authors = [_full_text(a) for a in author_elems]
                            orcids = [a.attrib.get("orcid") for a in author_elems]
                            if not authors:
                                authorless_skipped += 1
                                excluded_counts[(crossref, _full_text(elem.find("booktitle")), "no_authors")] += 1
                            else:
                                year_str = _full_text(elem.find("year"))
                                year_val = int(year_str) if year_str.isdigit() else proc_year
                                booktitle = _full_text(elem.find("booktitle"))
                                title = _full_text(elem.find("title"))
                                ee = _full_text(elem.find("ee")) or None
                                key_prefix = "/".join(key.split("/")[:2]) + "/"
                                kept_key_prefixes[(venue, key_prefix)] += 1
                                kept_publtypes[(venue, publtype)] += 1
                                raw_pubs.append(
                                    {
                                        "dblp_key": key,
                                        "venue": venue,
                                        "year": year_val,
                                        "crossref": crossref,
                                        "booktitle": booktitle,
                                        "title": title,
                                        "authors": authors,
                                        "author_orcids": orcids,
                                        "ee": ee,
                                    }
                                )
                    elif key.startswith(DIAGNOSTIC_PREFIXES) or crossref.startswith(DIAGNOSTIC_PREFIXES):
                        excluded_counts[(crossref, _full_text(elem.find("booktitle")), "non_main_track")] += 1

                elif tag == "www" and key.startswith("homepages/"):
                    pid = key[len("homepages/"):]
                    cr_el = elem.find("crossref")
                    if cr_el is not None:
                        target = _full_text(cr_el)
                        if target.startswith("homepages/"):
                            pid_redirects[pid] = target[len("homepages/"):]
                    else:
                        names = [_full_text(a) for a in elem.findall("author")]
                        if names:
                            person_records.append((pid, names))
                            for name in names:
                                prev = author_to_pid.get(name)
                                if prev is not None and prev != pid:
                                    author_pid_collisions.append((name, prev, pid))
                                else:
                                    author_to_pid[name] = pid

                elem.clear()
                while elem.getprevious() is not None:
                    del elem.getparent()[0]
    finally:
        os.chdir(orig_cwd)

    print(
        f"Finished XML pass: {n_records:,} records in {time.time() - t0:.1f}s. "
        f"Resolving PIDs for {len(raw_pubs):,} main-track papers...",
        flush=True,
    )

    # Resolve redirected PIDs for every author string and person record
    resolved_author_to_pid = {
        name: _resolve_pid(pid, pid_redirects) for name, pid in author_to_pid.items()
    }

    missing_pid_authorships = 0
    total_authorships = 0
    for rec in raw_pubs:
        pids: list[str | None] = []
        for a in rec["authors"]:
            total_authorships += 1
            pid = resolved_author_to_pid.get(a)
            if pid is None:
                missing_pid_authorships += 1
            pids.append(pid)
        rec["author_pids"] = pids

    # Sort deterministically by venue, year, dblp_key
    raw_pubs.sort(key=lambda r: (r["venue"], r["year"], r["dblp_key"]))

    pubs_schema = pa.schema(
        [
            ("dblp_key", pa.string()),
            ("venue", pa.string()),
            ("year", pa.int32()),
            ("crossref", pa.string()),
            ("booktitle", pa.string()),
            ("title", pa.string()),
            ("authors", pa.list_(pa.string())),
            ("author_pids", pa.list_(pa.string())),
            ("author_orcids", pa.list_(pa.string())),
            ("ee", pa.string()),
        ]
    )
    pubs_table = pa.Table.from_pylist(raw_pubs, schema=pubs_schema)
    pq.write_table(pubs_table, pubs_out, compression="zstd")

    # Write DBLP persons table (for Step 5 DBLP URL and unique-name resolution)
    persons_by_canonical: dict[str, dict[str, Any]] = {}
    for pid, names in person_records:
        canonical = _resolve_pid(pid, pid_redirects)
        entry = persons_by_canonical.get(canonical)
        if entry is None:
            persons_by_canonical[canonical] = {
                "dblp_pid": canonical,
                "primary_name": names[0],
                "all_names": list(dict.fromkeys(names)),
                "alias_pids": [] if pid == canonical else [pid],
            }
        else:
            for nm in names:
                if nm not in entry["all_names"]:
                    entry["all_names"].append(nm)
            if pid != canonical and pid not in entry["alias_pids"]:
                entry["alias_pids"].append(pid)

    for old_pid, target_pid in pid_redirects.items():
        canonical = _resolve_pid(target_pid, pid_redirects)
        entry = persons_by_canonical.get(canonical)
        if entry is not None and old_pid != canonical and old_pid not in entry["alias_pids"]:
            entry["alias_pids"].append(old_pid)

    persons_schema = pa.schema(
        [
            ("dblp_pid", pa.string()),
            ("primary_name", pa.string()),
            ("all_names", pa.list_(pa.string())),
            ("alias_pids", pa.list_(pa.string())),
        ]
    )
    persons_table = pa.Table.from_pylist(list(persons_by_canonical.values()), schema=persons_schema)
    pq.write_table(persons_table, persons_out, compression="zstd")

    # Build per-venue, per-year counts summary
    counts_by_venue_year: dict[str, dict[str, int]] = {}
    for rec in raw_pubs:
        v = rec["venue"]
        y = str(rec["year"])
        counts_by_venue_year.setdefault(v, {})
        counts_by_venue_year[v][y] = counts_by_venue_year[v].get(y, 0) + 1

    meta = json.loads(META_PATH.read_text(encoding="utf-8")) if META_PATH.exists() else {}
    summary = {
        "parsed_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_sec": round(time.time() - t0, 1),
        "dblp_dump_last_modified": meta.get("dblp.xml.gz", {}).get("last_modified"),
        "total_xml_records": n_records,
        "total_pubs": len(raw_pubs),
        "total_authorships": total_authorships,
        "missing_pid_authorships": missing_pid_authorships,
        "author_pid_collisions": len(author_pid_collisions),
        "sample_collisions": author_pid_collisions[:10],
        "total_persons": len(persons_by_canonical),
        "total_pid_redirects": len(pid_redirects),
        "withdrawn_skipped": withdrawn_skipped,
        "authorless_skipped": authorless_skipped,
        "kept_key_prefixes": {f"{v}|{p}": c for (v, p), c in sorted(kept_key_prefixes.items())},
        "kept_publtypes": {f"{v}|{p}": c for (v, p), c in sorted(kept_publtypes.items())},
        "venue_totals": {v: sum(ys.values()) for v, ys in sorted(counts_by_venue_year.items())},
        "counts_by_venue_year": {
            v: dict(sorted(ys.items())) for v, ys in sorted(counts_by_venue_year.items())
        },
        "excluded_groups": [
            {"crossref": k[0], "booktitle": k[1], "reason": k[2], "count": c}
            for k, c in sorted(excluded_counts.items())
        ],
    }
    summary_out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {pubs_out} ({len(raw_pubs):,} rows) and {persons_out} ({len(persons_by_canonical):,} rows).")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download and parse DBLP XML dump for ICLR, NeurIPS, and ICML main-track papers."
    )
    parser.add_argument(
        "action",
        nargs="?",
        choices=["all", "download", "parse"],
        default="all",
        help="Pipeline stage to run (default: all).",
    )
    parser.add_argument("--workers", type=int, default=8, help="Concurrent HTTP Range workers (default: 8).")
    parser.add_argument("--force", action="store_true", help="Re-download even if files already exist.")
    args = parser.parse_args()

    if args.action in ("all", "download"):
        download_dblp(workers=args.workers, force=args.force)
    if args.action in ("all", "parse"):
        summary = parse_dblp()
        print("Venue totals:", summary["venue_totals"])
        print("Missing PID authorships:", summary["missing_pid_authorships"])
        print("Author PID collisions:", summary["author_pid_collisions"])


if __name__ == "__main__":
    main()
