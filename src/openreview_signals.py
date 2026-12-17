"""Extract submission dates, earliest review dates, and code/supplementary signals.

Reads:
  - data/interim/papers.parquet (paper_id, year, cdate_ms ONLY — never status/decision/ratings)
  - data/interim/reviews.parquet (paper_id, cdate_ms ONLY — never ratings)
  - data/raw/openreview/<year>/*submission_page_*.json (submission content fields only)

Writes:
  - data/interim/paper_signals.parquet with columns:
      paper_id, submitted, first_review, has_code_link, code_field, has_supplementary
  - data/interim/paper_signals_summary.json (per-year field availability and counts only)
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

PAPERS_PATH = Path("data/interim/papers.parquet")
REVIEWS_PATH = Path("data/interim/reviews.parquet")
RAW_OPENREVIEW_DIR = Path("data/raw/openreview")
OUT_PARQUET = Path("data/interim/paper_signals.parquet")
OUT_SUMMARY = Path("data/interim/paper_signals_summary.json")

CODE_DOMAIN_RE = re.compile(
    r"(?<![a-z0-9-@])"
    r"(?:github\.com|gitlab\.com|bitbucket\.org|huggingface\.co|zenodo\.org|osf\.io|anonymous\.4open\.science)"
    r"(?![a-z0-9-])",
    re.IGNORECASE,
)

# Fields excluded from code-link scanning (system/outcome/boilerplate/third-party widget fields)
EXCLUDED_FIELDS = {
    "venue",
    "venueid",
    "_bibtex",
    "decision",
    "metareview",
    "withdrawal",
    "authors",
    "authorids",
    "conflicts",
    "author_emails",
    "paperhash",
    "pdf",
    "original_pdf",
    "reviewed_version_(pdf)",
    "community_implementations",
    "data",
    "code_of_ethics",
    "acknowledgement_of_code_of_ethics",
    "submission_guidelines",
    "anonymous_url",
    "no_acknowledgement_section",
    "reciprocal_reviewing",
    "resubmission",
    "student_author",
    "serve_as_reviewer",
    "large_language_models",
}

SCHEMA = pa.schema(
    [
        ("paper_id", pa.string()),
        ("submitted", pa.timestamp("ms", tz="UTC")),
        ("first_review", pa.timestamp("ms", tz="UTC")),
        ("has_code_link", pa.bool_()),
        ("code_field", pa.string()),
        ("has_supplementary", pa.bool_()),
    ]
)


def unwrap_val(v: Any) -> Any:
    if isinstance(v, dict) and "value" in v:
        return v["value"]
    return v


def is_nonempty(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, (list, dict)):
        return len(v) > 0
    return True


def is_pwc_badge(text: str) -> bool:
    s = text.lstrip()
    return s.startswith("[![") or s.startswith("[worksheets/")


def scan_openreview_submissions(valid_paper_ids: set[str]) -> tuple[dict[str, tuple[bool, str | None, bool]], dict[str, Any]]:
    """Scan all raw OpenReview submission JSON files for code links and supplementary fields."""
    signals: dict[str, tuple[bool, str | None, bool]] = {}
    year_field_availability: dict[int, dict[str, int]] = {}
    year_code_field_counts: dict[int, Counter[str]] = defaultdict(Counter)

    for year in range(2017, 2028):
        ydir = RAW_OPENREVIEW_DIR / str(year)
        files = sorted(ydir.glob("*submission_page_*.json"))
        key_present = Counter()
        key_nonempty = Counter()
        seen_yr: set[str] = set()

        for fp in files:
            data = json.loads(fp.read_text(encoding="utf-8"))
            notes = data.get("notes", data) if isinstance(data, dict) else data
            for note in notes:
                pid = note.get("forum") or note.get("id")
                if not pid or pid not in valid_paper_ids or pid in seen_yr:
                    continue
                seen_yr.add(pid)
                content = note.get("content") or {}

                # Track schema availability of code/supplementary fields per year
                for special in ("code", "supplementary_material", "appendix"):
                    if special in content:
                        key_present[special] += 1
                        if is_nonempty(unwrap_val(content[special])):
                            key_nonempty[special] += 1

                # Supplementary attachment
                supp_val = unwrap_val(content.get("supplementary_material"))
                has_supp = is_nonempty(supp_val)

                # Code links across submission fields
                matched_fields: list[str] = []
                # Check dedicated 'code' field first if present and non-empty
                if "code" in content:
                    code_val = unwrap_val(content["code"])
                    if is_nonempty(code_val):
                        code_str = str(code_val).strip()
                        if is_pwc_badge(code_str):
                            matched_fields.append("code_badge")
                        else:
                            matched_fields.append("code")

                # Scan remaining author-provided content fields for the 7 target code domains
                for k, raw_v in content.items():
                    if k in EXCLUDED_FIELDS or k in ("code", "supplementary_material"):
                        continue
                    val = unwrap_val(raw_v)
                    if not is_nonempty(val):
                        continue
                    txt = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
                    if CODE_DOMAIN_RE.search(txt):
                        matched_fields.append(k)

                # Also check if supplementary_material itself holds a URL to one of the 7 domains
                if has_supp and isinstance(supp_val, str) and CODE_DOMAIN_RE.search(supp_val):
                    matched_fields.append("supplementary_material")

                has_code = len(matched_fields) > 0
                code_field = ";".join(matched_fields) if has_code else None
                signals[pid] = (has_code, code_field, has_supp)
                if code_field:
                    year_code_field_counts[year][code_field] += 1

        year_field_availability[year] = {
            "n_notes_matched": len(seen_yr),
            "code_key_present": key_present["code"],
            "code_nonempty": key_nonempty["code"],
            "supplementary_material_key_present": key_present["supplementary_material"],
            "supplementary_material_nonempty": key_nonempty["supplementary_material"],
            "appendix_nonempty": key_nonempty["appendix"],
        }
        print(
            f"  [{year}] scanned {len(seen_yr):,} notes | "
            f"code_nonempty={key_nonempty['code']:,} | supp_nonempty={key_nonempty['supplementary_material']:,} | "
            f"code_fields={dict(year_code_field_counts[year])}",
            flush=True,
        )

    summary_meta = {
        "year_field_availability": {str(y): v for y, v in sorted(year_field_availability.items())},
        "year_code_field_counts": {str(y): dict(c) for y, c in sorted(year_code_field_counts.items())},
    }
    return signals, summary_meta


def main() -> None:
    t0 = time.monotonic()
    print("Loading papers (paper_id, year, cdate_ms) and reviews (paper_id, cdate_ms)...", flush=True)
    papers = pd.read_parquet(PAPERS_PATH, columns=["paper_id", "year", "cdate_ms"])
    reviews = pd.read_parquet(REVIEWS_PATH, columns=["paper_id", "cdate_ms"])

    first_review_ms = reviews.groupby("paper_id", sort=False)["cdate_ms"].min()

    valid_ids = set(papers["paper_id"].tolist())
    print(f"Scanning raw OpenReview JSON files for {len(valid_ids):,} papers...", flush=True)
    signals_map, scan_meta = scan_openreview_submissions(valid_ids)

    missing_raw = len(valid_ids) - len(signals_map)
    if missing_raw != 0:
        raise RuntimeError(f"Missing {missing_raw} papers in raw OpenReview JSON files!")

    paper_ids = papers["paper_id"].tolist()
    submitted_ms = papers["cdate_ms"].tolist()
    first_rev_series = papers["paper_id"].map(first_review_ms)

    has_code_list: list[bool] = []
    code_field_list: list[str | None] = []
    has_supp_list: list[bool] = []
    for pid in paper_ids:
        hc, cf, hs = signals_map[pid]
        has_code_list.append(hc)
        code_field_list.append(cf)
        has_supp_list.append(hs)

    submitted_arr = pa.array(submitted_ms, type=pa.int64()).cast(pa.timestamp("ms", tz="UTC"))
    first_rev_vals = [int(x) if pd.notna(x) else None for x in first_rev_series.tolist()]
    first_rev_arr = pa.array(first_rev_vals, type=pa.int64()).cast(pa.timestamp("ms", tz="UTC"))

    table = pa.table(
        {
            "paper_id": pa.array(paper_ids, type=pa.string()),
            "submitted": submitted_arr,
            "first_review": first_rev_arr,
            "has_code_link": pa.array(has_code_list, type=pa.bool_()),
            "code_field": pa.array(code_field_list, type=pa.string()),
            "has_supplementary": pa.array(has_supp_list, type=pa.bool_()),
        },
        schema=SCHEMA,
    )

    OUT_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = OUT_PARQUET.with_suffix(".parquet.tmp")
    pq.write_table(table, tmp_path, compression="snappy")
    os.replace(tmp_path, OUT_PARQUET)

    # Per-year aggregate summary (no status/decision/rating split)
    out_df = table.to_pandas()
    out_df["year"] = papers["year"].values
    per_year: dict[str, dict[str, Any]] = {}
    for yr, grp in out_df.groupby("year", sort=True):
        per_year[str(int(yr))] = {
            "n_papers": int(len(grp)),
            "n_with_first_review": int(grp["first_review"].notna().sum()),
            "n_has_code_link": int(grp["has_code_link"].sum()),
            "n_has_supplementary": int(grp["has_supplementary"].sum()),
            "code_field_breakdown": {
                str(k): int(v) for k, v in grp["code_field"].dropna().value_counts().items()
            },
        }

    summary = {
        "total_papers": int(len(out_df)),
        "total_with_first_review": int(out_df["first_review"].notna().sum()),
        "total_has_code_link": int(out_df["has_code_link"].sum()),
        "total_has_supplementary": int(out_df["has_supplementary"].sum()),
        "per_year": per_year,
        **scan_meta,
    }
    OUT_SUMMARY.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    dt = time.monotonic() - t0
    print(
        f"Wrote {OUT_PARQUET} ({len(out_df):,} rows, "
        f"{summary['total_with_first_review']:,} with first_review, "
        f"{summary['total_has_code_link']:,} with code_link, "
        f"{summary['total_has_supplementary']:,} with supplementary) in {dt:.1f}s.",
        flush=True,
    )


if __name__ == "__main__":
    main()
