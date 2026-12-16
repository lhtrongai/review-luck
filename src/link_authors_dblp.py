"""Link OpenReview ICLR authorships to canonical DBLP person IDs.

Linking priority (recorded in `link_method` and `link_confidence` for every row):
  (a) `a_profile_dblp_url`          - DBLP URL listed on the author's OpenReview profile.
  (b) `b_accepted_iclr_title`       - For accepted ICLR papers: match OpenReview title to
                                      DBLP ICLR record of the same year; author at same
                                      1-indexed position (when author counts agree).
      `b_profile_via_accepted_iclr` - Same canonical OpenReview profile_id uniquely linked
                                      by `b_accepted_iclr_title` on another accepted ICLR paper.
  (c) `c_unique_dblp_name`          - Normalized full name matches exactly one canonical DBLP
                                      person across the full DBLP dump (4.27M persons).
  (d) `d_unresolved`                - Unlinked row kept with reason in `link_detail`.

Writes `data/interim/author_links.parquet` (1 row per row of `data/interim/authorships.parquet`).
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from rapidfuzz import fuzz

PAPERS_PATH = Path("data/interim/papers.parquet")
AUTHORSHIPS_PATH = Path("data/interim/authorships.parquet")
PROFILES_PATH = Path("data/interim/profiles.parquet")
DBLP_PUBS_PATH = Path("data/interim/dblp_pubs.parquet")
DBLP_PERSONS_PATH = Path("data/interim/dblp_persons.parquet")
OUT_PATH = Path("data/interim/author_links.parquet")
SUMMARY_PATH = Path("data/interim/author_links_summary.json")

HOMONYM_SUFFIX_RE = re.compile(r"\s+\d{4}$")
NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
PID_URL_RE = re.compile(r"dblp\.[^/]+/pid/+([A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+)", re.IGNORECASE)
PERS_URL_RE = re.compile(r"dblp\.[^/]+/pers/(?:(?:hd|ht|hb|hc|xx)/)?[A-Za-z0-9]/([^/?#]+)", re.IGNORECASE)
DBLP_EXT_RE = re.compile(r"\.(?:html?|xml|bib|rdf|nt|ttl)$", re.IGNORECASE)


def norm_text(s: str | None) -> str:
    """Fold Unicode diacritics, lowercase, strip punctuation, collapse whitespace."""
    if not s:
        return ""
    decomposed = unicodedata.normalize("NFKD", s)
    ascii_ish = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return NON_ALNUM_RE.sub(" ", ascii_ish.lower()).strip()


def norm_person_name(s: str | None) -> str:
    """Normalize a person name after stripping trailing 4-digit DBLP homonym numbers."""
    if not s:
        return ""
    stripped = HOMONYM_SUFFIX_RE.sub("", s.strip())
    return norm_text(stripped)


def _decode_dblp_pers_slug(slug: str) -> str:
    """Decode DBLP /pers/hd/s/Smith:John=0001 style slugs into 'John Smith 0001'."""
    slug = DBLP_EXT_RE.sub("", unquote(slug))
    slug = re.sub(r"=(\d{4})$", r" \1", slug)
    slug = re.sub(r"=[0-9A-Fa-f]{2}=", " ", slug)
    slug = slug.replace("=", "-")
    if ":" in slug:
        last_part, first_part = slug.split(":", 1)
        full = f"{first_part.replace('_', ' ')} {last_part.replace('_', ' ')}"
    else:
        full = slug.replace("_", " ")
    return re.sub(r"\s+", " ", full).strip()


def _extract_raw_url_target(url: str | None) -> tuple[str, str] | None:
    """Return ('pid', raw_pid) or ('pers', decoded_name) or None."""
    if not url or not isinstance(url, str):
        return None
    u = url.strip()
    if not u:
        return None
    m_pid = PID_URL_RE.search(u)
    if m_pid:
        raw_pid = DBLP_EXT_RE.sub("", m_pid.group(1).strip("/"))
        if "/" in raw_pid and not any(bad in raw_pid.lower() for bad in ("search", "rec")):
            return ("pid", raw_pid)
        return None
    m_pers = PERS_URL_RE.search(u)
    if m_pers:
        return ("pers", _decode_dblp_pers_slug(m_pers.group(1)))
    return None


def _names_consistent(or_name: str, dblp_name: str) -> bool:
    """Check whether OpenReview author name and DBLP author name plausibly refer to the same person."""
    n1 = norm_person_name(or_name)
    n2 = norm_person_name(dblp_name)
    if not n1 or not n2:
        return False
    if n1 == n2:
        return True
    toks1 = n1.split()
    toks2 = n2.split()
    if toks1 and toks2 and (toks1[-1] == toks2[-1] or toks1[0] == toks2[-1] or toks1[-1] == toks2[0]):
        return True
    return fuzz.token_set_ratio(n1, n2) >= 65


def main() -> None:
    t0 = time.time()
    print("Loading papers, authorships, profiles, and dblp_pubs...", flush=True)
    papers = pd.read_parquet(PAPERS_PATH, columns=["paper_id", "year", "title", "status", "n_authors"])
    authorships = pd.read_parquet(AUTHORSHIPS_PATH)
    profiles = pd.read_parquet(
        PROFILES_PATH,
        columns=["profile_id", "alias_profile_ids", "preferred_name", "name_variants", "dblp_url"],
    )
    dblp_pubs = pd.read_parquet(
        DBLP_PUBS_PATH,
        columns=["dblp_key", "venue", "year", "title", "authors", "author_pids"],
    )
    print(
        f"Loaded papers={len(papers):,}, authorships={len(authorships):,}, "
        f"profiles={len(profiles):,}, dblp_pubs={len(dblp_pubs):,} in {time.time() - t0:.1f}s.",
        flush=True,
    )

    # 1. Collect all target normalized names, exact /pers/ names, and candidate PIDs needed
    needed_norm_names: set[str] = set()
    needed_exact_pers_names: set[str] = set()
    needed_pids: set[str] = set()

    for nm in authorships["author_name"].dropna().unique():
        nn = norm_person_name(nm)
        if nn:
            needed_norm_names.add(nn)

    or_alias_to_canon: dict[str, str] = {}
    or_profile_names: dict[str, list[str]] = {}
    or_profile_url_targets: dict[str, tuple[str, str]] = {}
    url_parse_stats: Counter[str] = Counter()

    for row in profiles.itertuples(index=False):
        cid = row.profile_id
        or_alias_to_canon[cid] = cid
        if row.alias_profile_ids is not None:
            for aid in row.alias_profile_ids:
                or_alias_to_canon[aid] = cid

        variants = list(row.name_variants) if row.name_variants is not None else []
        if row.preferred_name and row.preferred_name not in variants:
            variants.insert(0, row.preferred_name)
        or_profile_names[cid] = variants
        for vn in variants:
            nn = norm_person_name(vn)
            if nn:
                needed_norm_names.add(nn)

        if isinstance(row.dblp_url, str) and row.dblp_url.strip():
            tgt = _extract_raw_url_target(row.dblp_url)
            if tgt is None:
                url_parse_stats["non_person_or_invalid_url"] += 1
            else:
                or_profile_url_targets[cid] = tgt
                if tgt[0] == "pid":
                    needed_pids.add(tgt[1])
                else:
                    needed_exact_pers_names.add(tgt[1])
                    nn = norm_person_name(tgt[1])
                    if nn:
                        needed_norm_names.add(nn)

    for pids_arr in dblp_pubs["author_pids"]:
        for p in pids_arr:
            if p:
                needed_pids.add(p)

    print(
        f"Collected targets: {len(needed_norm_names):,} norm names, "
        f"{len(needed_pids):,} PIDs, {len(needed_exact_pers_names):,} pers slugs. "
        f"Streaming dblp_persons.parquet...",
        flush=True,
    )

    # 2. Stream dblp_persons.parquet in batches (checks full 4.27M DBLP population with tiny RAM)
    pid_to_canonical: dict[str, str] = {}
    pid_to_primary_name: dict[str, str] = {}
    exact_pers_to_pid: dict[str, str] = {}
    norm_name_pids: dict[str, set[str]] = defaultdict(set)

    pf = pq.ParquetFile(DBLP_PERSONS_PATH)
    n_persons_scanned = 0
    for batch in pf.iter_batches(batch_size=100_000):
        pids_col = batch.column("dblp_pid").to_pylist()
        prim_col = batch.column("primary_name").to_pylist()
        names_col = batch.column("all_names").to_pylist()
        alias_col = batch.column("alias_pids").to_pylist()
        n_persons_scanned += len(pids_col)

        for cid, prim, all_nms, aliases in zip(pids_col, prim_col, names_col, alias_col):
            keep_pid = cid in needed_pids
            if aliases:
                for apid in aliases:
                    if apid in needed_pids:
                        pid_to_canonical[apid] = cid
                        keep_pid = True
            matched_any_name = False
            for nm in all_nms:
                if nm in needed_exact_pers_names:
                    exact_pers_to_pid[nm] = cid
                    matched_any_name = True
                nn = norm_person_name(nm)
                if nn in needed_norm_names:
                    norm_name_pids[nn].add(cid)
                    matched_any_name = True
            if keep_pid or matched_any_name:
                pid_to_canonical[cid] = cid
                pid_to_primary_name[cid] = prim

    unique_norm_name_to_pid: dict[str, str] = {
        nn: next(iter(pids)) for nn, pids in norm_name_pids.items() if len(pids) == 1
    }
    norm_name_counts: dict[str, int] = {nn: len(pids) for nn, pids in norm_name_pids.items()}
    print(
        f"Scanned {n_persons_scanned:,} DBLP persons in {time.time() - t0:.1f}s: "
        f"unique_matched_names={len(unique_norm_name_to_pid):,}, "
        f"ambiguous_names={sum(1 for c in norm_name_counts.values() if c > 1):,}.",
        flush=True,
    )

    # Resolve profile DBLP URLs (Method a)
    or_profile_dblp_link: dict[str, tuple[str, str, str]] = {}
    for cid, (kind, val) in or_profile_url_targets.items():
        if kind == "pid":
            canon = pid_to_canonical.get(val)
            if canon is not None:
                or_profile_dblp_link[cid] = (canon, "high", "pid_url_verified")
                url_parse_stats["pid_url_verified"] += 1
            else:
                or_profile_dblp_link[cid] = (val, "medium", "pid_url_not_in_dump")
                url_parse_stats["pid_url_not_in_dump"] += 1
        else:
            if val in exact_pers_to_pid:
                or_profile_dblp_link[cid] = (exact_pers_to_pid[val], "high", "pers_url_exact")
                url_parse_stats["pers_url_exact"] += 1
            else:
                n_dec = norm_person_name(val)
                if n_dec in unique_norm_name_to_pid:
                    or_profile_dblp_link[cid] = (unique_norm_name_to_pid[n_dec], "high", "pers_url_unique_norm")
                    url_parse_stats["pers_url_unique_norm"] += 1
                else:
                    url_parse_stats["pers_url_unresolved"] += 1

    print(f"Profile DBLP URL resolution stats: {dict(url_parse_stats)}", flush=True)

    # 3. Match accepted ICLR papers (2017-2026) to DBLP ICLR records of the same year (Method b)
    iclr_dblp = dblp_pubs[dblp_pubs["venue"] == "ICLR"]
    dblp_by_year_norm_title: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    dblp_by_year_list: dict[int, list[dict[str, Any]]] = defaultdict(list)

    for row in iclr_dblp.itertuples(index=False):
        nt = norm_text(row.title)
        rec = {
            "dblp_key": row.dblp_key,
            "year": int(row.year),
            "title": row.title,
            "norm_title": nt,
            "authors": list(row.authors),
            "author_pids": list(row.author_pids),
        }
        dblp_by_year_norm_title[(int(row.year), nt)].append(rec)
        dblp_by_year_list[int(row.year)].append(rec)

    or_authors_by_paper: dict[str, list[str]] = defaultdict(list)
    for row in authorships.sort_values(["paper_id", "author_position"]).itertuples(index=False):
        or_authors_by_paper[row.paper_id].append(row.author_name)

    accepted_papers = papers[papers["status"].str.startswith("accepted_", na=False)]
    paper_to_dblp_match: dict[str, tuple[dict[str, Any], str]] = {}
    b_match_stats: Counter[str] = Counter()

    for row in accepted_papers.itertuples(index=False):
        pid = row.paper_id
        yr = int(row.year)
        nt = norm_text(row.title)
        or_auths = or_authors_by_paper.get(pid, [])

        cands = dblp_by_year_norm_title.get((yr, nt), [])
        if len(cands) == 1:
            paper_to_dblp_match[pid] = (cands[0], "exact_title")
            b_match_stats["exact_title"] += 1
            continue
        if len(cands) > 1:
            best = max(
                cands,
                key=lambda c: sum(
                    1 for a1, a2 in zip(or_auths, c["authors"]) if _names_consistent(a1, a2)
                )
                + (1 if len(c["authors"]) == len(or_auths) else 0),
            )
            paper_to_dblp_match[pid] = (best, "exact_title_disambiguated")
            b_match_stats["exact_title_disambiguated"] += 1
            continue

        yr_recs = dblp_by_year_list.get(yr, [])
        best_rec = None
        best_score = 0.0
        for rec in yr_recs:
            sc = fuzz.ratio(nt, rec["norm_title"])
            if sc > best_score:
                best_score = sc
                best_rec = rec
        if best_rec is not None and best_score >= 92.0:
            overlap = sum(
                1 for a1, a2 in zip(or_auths, best_rec["authors"]) if _names_consistent(a1, a2)
            )
            if overlap >= max(1, min(len(or_auths), len(best_rec["authors"])) // 2):
                paper_to_dblp_match[pid] = (best_rec, f"fuzzy_title({best_score:.1f})")
                b_match_stats["fuzzy_title"] += 1
                continue

        b_match_stats["unmatched_accepted_paper"] += 1

    print(
        f"Accepted ICLR paper-to-DBLP title matching ({len(accepted_papers):,} papers): {dict(b_match_stats)}",
        flush=True,
    )

    b_profile_candidates: dict[str, set[str]] = defaultdict(set)
    direct_b_by_key: dict[tuple[str, int], tuple[str, str, str, str]] = {}

    for row in authorships.itertuples(index=False):
        match_info = paper_to_dblp_match.get(row.paper_id)
        if match_info is None:
            continue
        dblp_rec, mtype = match_info
        dblp_auths = dblp_rec["authors"]
        dblp_pids = dblp_rec["author_pids"]
        pos_idx = int(row.author_position) - 1

        if len(dblp_auths) != int(row.n_authors) or not (0 <= pos_idx < len(dblp_auths)):
            continue

        cand_pid = dblp_pids[pos_idx]
        cand_name = dblp_auths[pos_idx]
        name_ok = _names_consistent(row.author_name, cand_name)
        conf = "high" if (mtype.startswith("exact_title") and name_ok) else "medium"
        detail = f"{mtype};name_ok={name_ok};key={dblp_rec['dblp_key']}"
        direct_b_by_key[(row.paper_id, int(row.author_position))] = (cand_pid, cand_name, conf, detail)

        raw_or_pid = row.profile_id
        if isinstance(raw_or_pid, str) and raw_or_pid:
            canon_or_pid = or_alias_to_canon.get(raw_or_pid, raw_or_pid)
            if name_ok:
                b_profile_candidates[canon_or_pid].add(cand_pid)

    unique_b_profile_pid: dict[str, str] = {
        or_pid: next(iter(dpids))
        for or_pid, dpids in b_profile_candidates.items()
        if len(dpids) == 1
    }
    print(
        f"Direct (b) authorship matches: {len(direct_b_by_key):,}; "
        f"OpenReview profiles uniquely resolved via (b): {len(unique_b_profile_pid):,} "
        f"(conflicts skipped: {len(b_profile_candidates) - len(unique_b_profile_pid):,}).",
        flush=True,
    )

    # 4. Link every authorship row in strict order (a) -> (b) -> (c) -> (d)
    out_rows: list[dict[str, Any]] = []
    method_counts: Counter[str] = Counter()
    conf_counts: Counter[tuple[str, str]] = Counter()

    for row in authorships.itertuples(index=False):
        paper_id = row.paper_id
        year = int(row.year)
        pos = int(row.author_position)
        author_name = row.author_name
        raw_or_pid = row.profile_id if isinstance(row.profile_id, str) and row.profile_id else None
        canon_or_pid = or_alias_to_canon.get(raw_or_pid, raw_or_pid) if raw_or_pid else None

        dblp_pid: str | None = None
        dblp_name: str | None = None
        method: str = "d_unresolved"
        confidence: str = "none"
        detail: str = ""

        # (a) DBLP URL on OpenReview profile
        if canon_or_pid and canon_or_pid in or_profile_dblp_link:
            dblp_pid, confidence, detail = or_profile_dblp_link[canon_or_pid]
            dblp_name = pid_to_primary_name.get(dblp_pid)
            method = "a_profile_dblp_url"

        # (b) Accepted ICLR title match (direct position match, then profile propagation)
        elif (paper_id, pos) in direct_b_by_key:
            dblp_pid, dblp_name, confidence, detail = direct_b_by_key[(paper_id, pos)]
            method = "b_accepted_iclr_title"
        elif canon_or_pid and canon_or_pid in unique_b_profile_pid:
            dblp_pid = unique_b_profile_pid[canon_or_pid]
            dblp_name = pid_to_primary_name.get(dblp_pid)
            method = "b_profile_via_accepted_iclr"
            confidence = "high"
            detail = "propagated_from_same_profile_accepted_iclr"

        # (c) Name matches exactly one canonical DBLP person
        else:
            n_auth = norm_person_name(author_name)
            n_cnt = norm_name_counts.get(n_auth, 0)
            if n_cnt == 1:
                dblp_pid = unique_norm_name_to_pid[n_auth]
                dblp_name = pid_to_primary_name.get(dblp_pid)
                method = "c_unique_dblp_name"
                confidence = "high"
                detail = "author_name_unique_in_dblp"
            else:
                cand_from_variants: set[str] = set()
                if canon_or_pid and canon_or_pid in or_profile_names:
                    auth_pid_set = norm_name_pids.get(n_auth, set()) if n_cnt > 1 else None
                    for vname in or_profile_names[canon_or_pid]:
                        nv = norm_person_name(vname)
                        if not nv or nv == n_auth:
                            continue
                        if norm_name_counts.get(nv, 0) == 1:
                            vpid = unique_norm_name_to_pid[nv]
                            if auth_pid_set is None or vpid in auth_pid_set:
                                cand_from_variants.add(vpid)
                if len(cand_from_variants) == 1:
                    dblp_pid = next(iter(cand_from_variants))
                    dblp_name = pid_to_primary_name.get(dblp_pid)
                    method = "c_unique_dblp_name"
                    confidence = "medium"
                    detail = "profile_variant_unique_in_dblp" if n_cnt == 0 else "profile_variant_disambiguated"
                else:
                    method = "d_unresolved"
                    confidence = "none"
                    detail = f"ambiguous_name(n={n_cnt})" if n_cnt > 1 else "name_not_in_dblp"

        method_counts[method] += 1
        conf_counts[(method, confidence)] += 1
        out_rows.append(
            {
                "paper_id": paper_id,
                "year": year,
                "author_position": pos,
                "author_name": author_name,
                "profile_id": raw_or_pid,
                "canonical_profile_id": canon_or_pid,
                "dblp_pid": dblp_pid,
                "dblp_name": dblp_name,
                "link_method": method,
                "link_confidence": confidence,
                "link_detail": detail,
            }
        )

    schema = pa.schema(
        [
            ("paper_id", pa.string()),
            ("year", pa.int32()),
            ("author_position", pa.int32()),
            ("author_name", pa.string()),
            ("profile_id", pa.string()),
            ("canonical_profile_id", pa.string()),
            ("dblp_pid", pa.string()),
            ("dblp_name", pa.string()),
            ("link_method", pa.string()),
            ("link_confidence", pa.string()),
            ("link_detail", pa.string()),
        ]
    )
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(out_rows, schema=schema), OUT_PATH, compression="zstd")

    total = len(out_rows)
    summary = {
        "built_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_sec": round(time.time() - t0, 1),
        "total_authorships": total,
        "method_counts": dict(sorted(method_counts.items())),
        "method_shares_pct": {k: round(100.0 * v / total, 2) for k, v in sorted(method_counts.items())},
        "confidence_breakdown": {f"{m}|{c}": v for (m, c), v in sorted(conf_counts.items())},
        "accepted_paper_title_matching": dict(b_match_stats),
        "profile_dblp_url_stats": dict(url_parse_stats),
    }
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nWrote {OUT_PATH} ({total:,} rows) in {summary['elapsed_sec']}s.")
    print("Method shares (%):", summary["method_shares_pct"])
    print("Confidence breakdown:", summary["confidence_breakdown"])


if __name__ == "__main__":
    main()
