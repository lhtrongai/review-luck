"""Append TASK-02 arXiv matching and OpenReview signal coverage to COVERAGE.md
and generate the 100-paper hand-check CSV (seed 20261217).

Never reads or splits by paper status, decisions, or review ratings.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq

PAPERS_PATH = Path("data/interim/papers.parquet")
ARXIV_PATH = Path("data/interim/arxiv.parquet")
PAPER_ARXIV_PATH = Path("data/interim/paper_arxiv.parquet")
PAPER_SIGNALS_PATH = Path("data/interim/paper_signals.parquet")
SIGNALS_SUMMARY_PATH = Path("data/interim/paper_signals_summary.json")
HARVEST_META_PATH = Path("data/raw/arxiv/harvest_metadata.json")

COVERAGE_MD_PATH = Path("COVERAGE.md")
HANDCHECK_CSV_PATH = Path("data/processed/handcheck_arxiv_100.csv")

SEED = 20261217
N_MATCHED = 60
N_UNMATCHED = 40
SECTION_MARKER = "## 7. arXiv Preprint Matching Coverage by Year (TASK-02)"


def fmt_authors(authors: Any) -> str:
    if authors is None:
        return ""
    if isinstance(authors, str):
        return authors
    return "; ".join(str(a) for a in authors if a)


def fetch_arxiv_records(target_ids: set[str]) -> dict[str, tuple[str, list[str]]]:
    """Stream arxiv.parquet and collect (title, authors) for the sampled arXiv IDs."""
    found: dict[str, tuple[str, list[str]]] = {}
    if not target_ids:
        return found
    pf = pq.ParquetFile(ARXIV_PATH)
    for batch in pf.iter_batches(batch_size=50_000, columns=["arxiv_id", "title", "authors"]):
        aids = batch.column("arxiv_id").to_pylist()
        titles = batch.column("title").to_pylist()
        authors_col = batch.column("authors").to_pylist()
        for aid, t, a in zip(aids, titles, authors_col):
            if aid in target_ids:
                found[aid] = (t or "", a or [])
                if len(found) == len(target_ids):
                    return found
    return found


def build_handcheck(papers: pd.DataFrame, paper_arxiv: pd.DataFrame) -> None:
    merged = papers.merge(paper_arxiv, on="paper_id", how="left", validate="one_to_one")
    matched = merged[merged["arxiv_id"].notna()]
    unmatched = merged[merged["arxiv_id"].isna()]

    s_match = matched.sample(n=N_MATCHED, random_state=SEED)
    s_unmatch = unmatched.sample(n=N_UNMATCHED, random_state=SEED)
    sample = pd.concat([s_match, s_unmatch], ignore_index=True).sample(frac=1.0, random_state=SEED).reset_index(drop=True)

    target_aids = set(sample["arxiv_id"].dropna().tolist())
    ax_map = fetch_arxiv_records(target_aids)

    ax_titles = []
    ax_authors = []
    for aid in sample["arxiv_id"].tolist():
        if pd.notna(aid) and aid in ax_map:
            t, a = ax_map[aid]
            ax_titles.append(t)
            ax_authors.append(fmt_authors(a))
        else:
            ax_titles.append("")
            ax_authors.append("")

    out = pd.DataFrame(
        {
            "paper_id": sample["paper_id"],
            "year": sample["year"],
            "iclr_title": sample["title"].fillna(""),
            "iclr_authors": sample["authors"].apply(fmt_authors),
            "arxiv_id": sample["arxiv_id"].fillna(""),
            "arxiv_title": ax_titles,
            "arxiv_authors": ax_authors,
            "created": sample["created"].fillna(""),
            "match_method": sample["match_method"].fillna("no_match"),
            "title_similarity": sample["title_similarity"],
            "author_overlap": sample["author_overlap"],
            "correct": "",
            "note": "",
        }
    )

    HANDCHECK_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(HANDCHECK_CSV_PATH, index=False, encoding="utf-8-sig")
    print(
        f"Wrote {HANDCHECK_CSV_PATH} ({len(out)} rows: {N_MATCHED} matched, {N_UNMATCHED} unmatched, seed={SEED}).",
        flush=True,
    )


def describe_year_fields(yr_avail: dict[str, int]) -> str:
    parts: list[str] = ["abstract/text"]
    if yr_avail.get("code_nonempty", 0) > 0:
        parts.append("code")
    elif yr_avail.get("code_key_present", 0) > 0:
        parts.append("code (empty)")
    if yr_avail.get("supplementary_material_nonempty", 0) > 0:
        parts.append("supplementary_material")
    return ", ".join(parts)


def build_coverage_section(
    papers: pd.DataFrame,
    paper_arxiv: pd.DataFrame,
    paper_signals: pd.DataFrame,
    signals_summary: dict[str, Any],
    harvest_meta: dict[str, Any],
) -> str:
    years = sorted(papers["year"].unique().tolist())

    pa_df = papers[["paper_id", "year"]].merge(paper_arxiv, on="paper_id", how="left", validate="one_to_one")
    pa_df["method_label"] = pa_df["match_method"].fillna("no_match")

    sig_df = papers[["paper_id", "year"]].merge(paper_signals, on="paper_id", how="left", validate="one_to_one")

    parse_sum = harvest_meta.get("parse_summary") or {}
    total_ax_unique = parse_sum.get("total_unique_records")
    ax_from = harvest_meta.get("from_date", "2016-01-01")
    ax_until = harvest_meta.get("until_date", "")
    ax_sets = ", ".join(harvest_meta.get("sets", []))

    lines: list[str] = []
    lines.append(SECTION_MARKER)
    lines.append("")
    if total_ax_unique is not None:
        lines.append(
            f"- **arXiv OAI-PMH snapshot:** harvested sets `{ax_sets}` with datestamps `{ax_from}` to `{ax_until}` "
            f"(`{total_ax_unique:,}` unique arXiv records in `data/interim/arxiv.parquet`)."
        )
    lines.append(
        "- **Matching equality:** matching uses only submission title, authors, and abstract (identical rules for every paper; `status`, decisions, and ratings are never read)."
    )
    lines.append("")
    lines.append("| Year | Papers | Matched | Matched % | `title_exact` | `title_only` | `title_fuzzy` | `abstract` | No Match | No Match % |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")

    methods = ["title_exact", "title_only", "title_fuzzy", "abstract", "no_match"]
    piv = pa_df.pivot_table(index="year", columns="method_label", values="paper_id", aggfunc="count", fill_value=0)
    for m in methods:
        if m not in piv.columns:
            piv[m] = 0

    tot_papers = 0
    tot_counts = {m: 0 for m in methods}
    for yr in years:
        n_yr = int((pa_df["year"] == yr).sum())
        c = {m: int(piv.loc[yr, m]) for m in methods}
        n_matched = n_yr - c["no_match"]
        tot_papers += n_yr
        for m in methods:
            tot_counts[m] += c[m]
        lines.append(
            f"| {yr} | {n_yr:,} | {n_matched:,} | {100 * n_matched / n_yr:.1f}% | "
            f"{c['title_exact']:,} | {c['title_only']:,} | {c['title_fuzzy']:,} | {c['abstract']:,} | "
            f"{c['no_match']:,} | {100 * c['no_match'] / n_yr:.1f}% |"
        )

    tot_matched = tot_papers - tot_counts["no_match"]
    lines.append(
        f"| **Total** | **{tot_papers:,}** | **{tot_matched:,}** | **{100 * tot_matched / tot_papers:.1f}%** | "
        f"**{tot_counts['title_exact']:,}** | **{tot_counts['title_only']:,}** | **{tot_counts['title_fuzzy']:,}** | "
        f"**{tot_counts['abstract']:,}** | **{tot_counts['no_match']:,}** | **{100 * tot_counts['no_match'] / tot_papers:.1f}%** |"
    )
    lines.append("")

    # Section 8: OpenReview Dates and Code Links
    lines.append("## 8. OpenReview Dates, Code Links, and Supplementary Fields by Year (TASK-02)")
    lines.append("")
    lines.append(
        "| Year | Papers | With First Review | Has Code Link | Code Link % | Has Supplementary | Supplementary % | Fields Available in Record | Code Link Field Breakdown |"
    )
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---|---|")

    yr_avail_map = signals_summary.get("year_field_availability", {})
    tot_rev = 0
    tot_code = 0
    tot_supp = 0
    for yr in years:
        g = sig_df[sig_df["year"] == yr]
        n_yr = len(g)
        n_rev = int(g["first_review"].notna().sum())
        n_code = int(g["has_code_link"].sum())
        n_supp = int(g["has_supplementary"].sum())
        tot_rev += n_rev
        tot_code += n_code
        tot_supp += n_supp

        avail_str = describe_year_fields(yr_avail_map.get(str(yr), {}))
        cf_counts = g["code_field"].dropna().value_counts()
        cf_str = ", ".join(f"`{k}`: {int(v):,}" for k, v in cf_counts.items()) if len(cf_counts) else "—"
        lines.append(
            f"| {yr} | {n_yr:,} | {n_rev:,} | {n_code:,} | {100 * n_code / n_yr:.1f}% | "
            f"{n_supp:,} | {100 * n_supp / n_yr:.1f}% | {avail_str} | {cf_str} |"
        )

    lines.append(
        f"| **Total** | **{tot_papers:,}** | **{tot_rev:,}** | **{tot_code:,}** | **{100 * tot_code / tot_papers:.1f}%** | "
        f"**{tot_supp:,}** | **{100 * tot_supp / tot_papers:.1f}%** | — | — |"
    )
    lines.append("")
    lines.append("### Notes on Code Fields, Supplementary Fields, and Hand-Check Sample (TASK-02)")
    lines.append("")
    lines.append(
        "1. **Dedicated `code` field availability:** A `code` key appears in raw OpenReview submission records only in 2018–2022 "
        "(empty on all 69 records where it appears in 2022; absent in 2017 and 2023–2027). In 2020, `code` contains author-entered URLs "
        "(recorded as `code`) alongside OpenReview/PapersWithCode badges (`code_badge`). In 2018, 2019, and 2021, non-empty `code` values are "
        "OpenReview/PapersWithCode markdown badges (`code_badge`), which are distinguished in `code_field` so downstream analyses can separate them from author-submitted links."
    )
    lines.append(
        "2. **`supplementary_material` availability:** Present in 2021–2027 (author-uploaded `.zip`/`.pdf` attachments); absent in 2017–2020."
    )
    lines.append(
        "3. **Text-scanned code domains:** Across all years 2017–2027, non-system submission content fields (`abstract`, `TL;DR`/`TLDR`, `one-sentence_summary`, etc.) "
        "are scanned identically for `github.com`, `gitlab.com`, `bitbucket.org`, `huggingface.co`, `zenodo.org`, `osf.io`, and `anonymous.4open.science`."
    )
    lines.append(
        "4. **Hidden-author papers in arXiv matching:** Papers with hidden authors (notably active `under_review` and `desk_rejected` papers in ICLR 2027) "
        "can only match via exact normalized title (`title_only`)."
    )
    lines.append(
        f"5. **arXiv hand-check sample:** `data/processed/handcheck_arxiv_100.csv` contains 100 randomly sampled papers "
        f"(`seed = {SEED}`; {N_MATCHED} matched, {N_UNMATCHED} unmatched) with empty `correct` and `note` columns."
    )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    papers = pd.read_parquet(PAPERS_PATH, columns=["paper_id", "year", "title", "authors", "n_authors"])
    paper_arxiv = pd.read_parquet(PAPER_ARXIV_PATH)
    paper_signals = pd.read_parquet(PAPER_SIGNALS_PATH)
    signals_summary = json.loads(SIGNALS_SUMMARY_PATH.read_text(encoding="utf-8")) if SIGNALS_SUMMARY_PATH.exists() else {}
    harvest_meta = json.loads(HARVEST_META_PATH.read_text(encoding="utf-8")) if HARVEST_META_PATH.exists() else {}

    build_handcheck(papers, paper_arxiv)

    section_md = build_coverage_section(papers, paper_arxiv, paper_signals, signals_summary, harvest_meta)
    existing = COVERAGE_MD_PATH.read_text(encoding="utf-8")
    if SECTION_MARKER in existing:
        base = existing.split(SECTION_MARKER, 1)[0].rstrip()
    else:
        base = existing.rstrip()
    updated = base + "\n\n" + section_md
    COVERAGE_MD_PATH.write_text(updated, encoding="utf-8")
    print(f"Updated {COVERAGE_MD_PATH} with TASK-02 coverage sections (7 & 8).", flush=True)


if __name__ == "__main__":
    main()
