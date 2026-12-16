"""Build the per-(paper, author) publication and career history table (Step 6).

For every row in `data/interim/author_links.parquet` (1 row per public authorship):
- `earlier_dblp_papers`: list of {dblp_key, venue, year} for all ICLR, NeurIPS, and ICML
  main-track papers by the linked `dblp_pid` with `dblp_year < paper_year` (null if unresolved).
- `earlier_iclr_submission_years` & `n_earlier_iclr_submissions`: earlier ICLR submissions
  (including rejected, withdrawn, and desk-rejected) by the same `canonical_profile_id` with
  `other_year < paper_year` (null if `canonical_profile_id` is absent).
- `career_stage_at_submission`: one of {student, postdoc, faculty, industry, other, unknown},
  determined from OpenReview profile career history at submission calendar year (`year - 1`).
- `position_at_submission`, `institution_at_submission`, `institution_domain_at_submission`,
  `institution_country_at_submission`.

Does NOT create derived group labels and does NOT join with ratings, reviews, or decisions.
Writes `data/processed/author_history.parquet`.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

AUTHOR_LINKS_PATH = Path("data/interim/author_links.parquet")
PROFILES_PATH = Path("data/interim/profiles.parquet")
DBLP_PUBS_PATH = Path("data/interim/dblp_pubs.parquet")
OUT_PATH = Path("data/processed/author_history.parquet")
SUMMARY_PATH = Path("data/processed/author_history_summary.json")

ACADEMIC_DOMAIN_RE = re.compile(
    r"(?:\.edu(?:\.[a-z]{2})?$|\.ac\.[a-z]{2}$|\.uni-[a-z0-9-]+\.[a-z]{2,}$|"
    r"\.ethz\.ch$|\.epfl\.ch$|\.inria\.fr$|\.cnrs\.fr$|\.mpg\.de$|\.tum\.de$|"
    r"\.kit\.edu$|\.utokyo\.ac\.jp$|\.utoronto\.ca$|\.mcgill\.ca$|\.ubc\.ca$|"
    r"\.uwaterloo\.ca$|\.umontreal\.ca$|\.mila\.quebec$|\.ox\.ac\.uk$|\.cam\.ac\.uk$|"
    r"\.ucl\.ac\.uk$|\.imperial\.ac\.uk$|\.ed\.ac\.uk$|\.tsinghua\.edu\.cn$|"
    r"\.pku\.edu\.cn$|\.ustc\.edu\.cn$|\.sjtu\.edu\.cn$|\.zju\.edu\.cn$|"
    r"\.fudan\.edu\.cn$|\.nju\.edu\.cn$|\.cas\.cn$|\.kaist\.ac\.kr$|\.snu\.ac\.kr$|"
    r"\.nus\.edu\.sg$|\.ntu\.edu\.sg$|\.technion\.ac\.il$|\.weizmann\.ac\.il$)",
    re.IGNORECASE,
)

ACADEMIC_NAME_RE = re.compile(
    r"\b(?:university|universit[éeyàa]|college|school of|polytechni|institute of technology|"
    r"eth zurich|epfl|inria|cnrs|max planck|academy of sciences|iit\b|iiit\b|kaist|mila|"
    r"vector institute|mit\b|stanford|berkeley|cmu\b|caltech|oxford|cambridge|harvard|"
    r"princeton|cornell|yale|columbia|nyu\b|ucla|ucsd|uiuc|georgia tech|tsinghua|peking|"
    r"fudan|zhejiang|shanghai jiao tong|nanjing|national university|academy)\b",
    re.IGNORECASE,
)

STUDENT_RE = re.compile(
    r"\b(?:student|phd|ph\.d\.?|doctoral|undergrad|undergraduate|master|ms\b|m\.s\.?|"
    r"msc|m\.sc\.?|bachelor|bs\b|b\.s\.?|graduate|intern|internship|candidate)\b",
    re.IGNORECASE,
)
POSTDOC_RE = re.compile(
    r"\b(?:postdoc|post-doc|postdoctoral|post\s+doc)\b",
    re.IGNORECASE,
)
FACULTY_RE = re.compile(
    r"\b(?:professor|prof\.?|lecturer|instructor|faculty|chair|dean|reader|fellow\s+professor)\b",
    re.IGNORECASE,
)
INDUSTRY_TITLE_RE = re.compile(
    r"\b(?:engineer|applied scientist|data scientist|member of technical staff|mts\b|"
    r"developer|founder|co-founder|cofounder|ceo|cto|cso|vp\b|vice president|manager|"
    r"director|consultant|analyst|architect|specialist|product|tech lead|team lead|"
    r"head of|staff scientist|staff researcher|quant|quantitative|partner)\b",
    re.IGNORECASE,
)
RESEARCHER_GENERIC_RE = re.compile(
    r"\b(?:researcher|research scientist|scientist|principal scientist|chief scientist|"
    r"research fellow|research staff|research associate)\b",
    re.IGNORECASE,
)
INTERN_RE = re.compile(r"\bintern(?:ship)?\b", re.IGNORECASE)


def _is_academic_institution(inst_name: str | None, inst_domain: str | None) -> bool:
    if inst_domain and ACADEMIC_DOMAIN_RE.search(inst_domain):
        return True
    if inst_name and ACADEMIC_NAME_RE.search(inst_name):
        return True
    return False


def classify_career_stage(
    position: str | None,
    inst_name: str | None,
    inst_domain: str | None,
) -> str:
    """Classify a single position/institution into {student, postdoc, faculty, industry, other, unknown}."""
    if not position or not position.strip():
        return "unknown"
    pos = position.strip()

    if POSTDOC_RE.search(pos):
        return "postdoc"
    if FACULTY_RE.search(pos):
        return "faculty"
    if STUDENT_RE.search(pos):
        return "student"
    if "independent" in pos.lower():
        return "other"
    if INDUSTRY_TITLE_RE.search(pos):
        return "industry"
    if RESEARCHER_GENERIC_RE.search(pos):
        if inst_name or inst_domain:
            return "other" if _is_academic_institution(inst_name, inst_domain) else "industry"
        return "other"
    return "other"


def select_history_at_submission(
    history: list[dict[str, Any]] | None,
    submission_year: int,
) -> tuple[str, str | None, str | None, str | None, str | None]:
    """Select active career history entry at `submission_year` (ICLR year - 1).

    Returns (career_stage, position, institution_name, institution_domain, institution_country).
    """
    if not history:
        return ("unknown", None, None, None, None)

    active: list[tuple[tuple[int, int, int, int], dict[str, Any]]] = []
    for entry in history:
        s = entry.get("start_year")
        e = entry.get("end_year")
        if s is None and e is None:
            continue
        if s is not None and int(s) > submission_year:
            continue
        if e is not None and int(e) < submission_year:
            continue

        pos = (entry.get("position") or "").strip()
        is_non_intern = 0 if (pos and INTERN_RE.search(pos)) else 1
        has_start = 1 if s is not None else 0
        start_val = int(s) if s is not None else -1
        has_inst = 1 if (entry.get("institution_name") or entry.get("institution_domain")) else 0
        # Prefer non-intern over overlapping summer intern, then dated entries, then most recent start
        score = (is_non_intern, has_start, start_val, has_inst)
        active.append((score, entry))

    if not active:
        return ("unknown", None, None, None, None)

    active.sort(key=lambda x: x[0], reverse=True)
    chosen = active[0][1]
    pos = chosen.get("position")
    inst_name = chosen.get("institution_name")
    inst_domain = chosen.get("institution_domain")
    inst_country = chosen.get("institution_country")
    stage = classify_career_stage(pos, inst_name, inst_domain)
    return (stage, pos, inst_name, inst_domain, inst_country)


def main() -> None:
    t0 = time.time()
    print("Loading author_links, profiles, and dblp_pubs...", flush=True)
    links = pd.read_parquet(AUTHOR_LINKS_PATH)
    profiles = pd.read_parquet(PROFILES_PATH, columns=["profile_id", "career_history"])
    dblp_pubs = pd.read_parquet(DBLP_PUBS_PATH, columns=["dblp_key", "venue", "year", "author_pids"])

    # 1. Index DBLP main-track papers by canonical dblp_pid -> sorted list of (year, venue, dblp_key)
    pubs_by_pid: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
    for row in dblp_pubs.itertuples(index=False):
        yr = int(row.year)
        ven = str(row.venue)
        key = str(row.dblp_key)
        for pid in row.author_pids:
            if pid:
                pubs_by_pid[pid].append((yr, ven, key))

    for pid in pubs_by_pid:
        pubs_by_pid[pid].sort()

    # 2. Index OpenReview ICLR submission years by canonical_profile_id -> list of (year, paper_id)
    or_subs_by_profile: dict[str, list[tuple[int, str]]] = defaultdict(list)
    seen_prof_paper: set[tuple[str, str]] = set()
    for row in links.itertuples(index=False):
        cpid = row.canonical_profile_id
        if isinstance(cpid, str) and cpid:
            pair = (cpid, row.paper_id)
            if pair not in seen_prof_paper:
                seen_prof_paper.add(pair)
                or_subs_by_profile[cpid].append((int(row.year), row.paper_id))

    for cpid in or_subs_by_profile:
        or_subs_by_profile[cpid].sort()

    # 3. Index profile career history by canonical profile_id
    history_by_profile: dict[str, list[dict[str, Any]]] = {}
    for row in profiles.itertuples(index=False):
        h = row.career_history
        history_by_profile[row.profile_id] = list(h) if h is not None else []

    print(
        f"Indexed {len(pubs_by_pid):,} DBLP persons, {len(or_subs_by_profile):,} OpenReview profiles "
        f"in {time.time() - t0:.1f}s. Building author_history...",
        flush=True,
    )

    # 4. Build per-(paper, author) history rows (no ratings, no decisions, no group labels)
    out_rows: list[dict[str, Any]] = []
    stage_counts: Counter[str] = Counter()
    linked_count = 0
    with_or_profile_count = 0

    for row in links.itertuples(index=False):
        paper_id = row.paper_id
        year = int(row.year)
        sub_cal_year = year - 1
        pos = int(row.author_position)
        author_name = row.author_name
        raw_or_pid = row.profile_id if isinstance(row.profile_id, str) and row.profile_id else None
        canon_or_pid = row.canonical_profile_id if isinstance(row.canonical_profile_id, str) and row.canonical_profile_id else None
        dblp_pid = row.dblp_pid if isinstance(row.dblp_pid, str) and row.dblp_pid else None
        dblp_name = row.dblp_name if isinstance(row.dblp_name, str) and row.dblp_name else None

        # Earlier DBLP main-track papers (strictly year < paper_year); null if unresolved
        if dblp_pid is not None:
            linked_count += 1
            earlier_dblp = [
                {"dblp_key": k, "venue": v, "year": y}
                for (y, v, k) in pubs_by_pid.get(dblp_pid, ())
                if y < year
            ]
            n_earlier_dblp = len(earlier_dblp)
        else:
            earlier_dblp = None
            n_earlier_dblp = None

        # Earlier ICLR submissions including rejected/withdrawn/desk-rejected (strictly year < paper_year)
        if canon_or_pid is not None:
            with_or_profile_count += 1
            earlier_iclr_yrs = [
                y for (y, pid2) in or_subs_by_profile.get(canon_or_pid, ()) if y < year and pid2 != paper_id
            ]
            n_earlier_iclr_subs = len(earlier_iclr_yrs)
        else:
            earlier_iclr_yrs = None
            n_earlier_iclr_subs = None

        # Career stage and institution at submission calendar year (year - 1)
        hist = history_by_profile.get(canon_or_pid) if canon_or_pid else None
        stage, pos_str, inst_name, inst_dom, inst_country = select_history_at_submission(hist, sub_cal_year)
        stage_counts[stage] += 1

        out_rows.append(
            {
                "paper_id": paper_id,
                "year": year,
                "submission_calendar_year": sub_cal_year,
                "author_position": pos,
                "author_name": author_name,
                "profile_id": raw_or_pid,
                "canonical_profile_id": canon_or_pid,
                "dblp_pid": dblp_pid,
                "dblp_name": dblp_name,
                "link_method": row.link_method,
                "link_confidence": row.link_confidence,
                "earlier_dblp_papers": earlier_dblp,
                "n_earlier_dblp_papers": n_earlier_dblp,
                "earlier_iclr_submission_years": earlier_iclr_yrs,
                "n_earlier_iclr_submissions": n_earlier_iclr_subs,
                "career_stage_at_submission": stage,
                "position_at_submission": pos_str,
                "institution_at_submission": inst_name,
                "institution_domain_at_submission": inst_dom,
                "institution_country_at_submission": inst_country,
            }
        )

    dblp_paper_struct = pa.struct(
        [
            ("dblp_key", pa.string()),
            ("venue", pa.string()),
            ("year", pa.int32()),
        ]
    )
    schema = pa.schema(
        [
            ("paper_id", pa.string()),
            ("year", pa.int32()),
            ("submission_calendar_year", pa.int32()),
            ("author_position", pa.int32()),
            ("author_name", pa.string()),
            ("profile_id", pa.string()),
            ("canonical_profile_id", pa.string()),
            ("dblp_pid", pa.string()),
            ("dblp_name", pa.string()),
            ("link_method", pa.string()),
            ("link_confidence", pa.string()),
            ("earlier_dblp_papers", pa.list_(dblp_paper_struct)),
            ("n_earlier_dblp_papers", pa.int32()),
            ("earlier_iclr_submission_years", pa.list_(pa.int32())),
            ("n_earlier_iclr_submissions", pa.int32()),
            ("career_stage_at_submission", pa.string()),
            ("position_at_submission", pa.string()),
            ("institution_at_submission", pa.string()),
            ("institution_domain_at_submission", pa.string()),
            ("institution_country_at_submission", pa.string()),
        ]
    )

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(out_rows, schema=schema), OUT_PATH, compression="zstd")

    total = len(out_rows)
    summary = {
        "built_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_sec": round(time.time() - t0, 1),
        "total_rows": total,
        "linked_to_dblp": linked_count,
        "with_canonical_profile_id": with_or_profile_count,
        "career_stage_counts": dict(sorted(stage_counts.items())),
        "career_stage_shares_pct": {k: round(100.0 * v / total, 2) for k, v in sorted(stage_counts.items())},
        "with_institution_at_submission": sum(1 for r in out_rows if r["institution_at_submission"]),
        "with_domain_at_submission": sum(1 for r in out_rows if r["institution_domain_at_submission"]),
    }
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Wrote {OUT_PATH} ({total:,} rows) in {summary['elapsed_sec']}s.")
    print("Career stage shares (%):", summary["career_stage_shares_pct"])
    print(
        f"Institution coverage: {summary['with_institution_at_submission']:,}/{total:,} "
        f"({100.0 * summary['with_institution_at_submission'] / total:.1f}%), "
        f"domain: {summary['with_domain_at_submission']:,}/{total:,} "
        f"({100.0 * summary['with_domain_at_submission'] / total:.1f}%)"
    )


if __name__ == "__main__":
    main()
