"""Generate COVERAGE.md and the 200-authorship hand-check sample (Step 7).

Computes only paper/authorship/profile counts and linking coverage per year.
Never computes or prints any statistic splitting ratings, decisions, or reviewer
disagreement by any author attribute.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

PAPERS_PATH = Path("data/interim/papers.parquet")
REVIEWS_PATH = Path("data/interim/reviews.parquet")
AUTHORSHIPS_PATH = Path("data/interim/authorships.parquet")
PROFILES_PATH = Path("data/interim/profiles.parquet")
LINKS_PATH = Path("data/interim/author_links.parquet")
HISTORY_PATH = Path("data/processed/author_history.parquet")
DBLP_PUBS_PATH = Path("data/interim/dblp_pubs.parquet")
BERENSLAB_PATH = Path("data/raw/berenslab/iclr25v2.parquet")
DBLP_META_PATH = Path("data/raw/dblp/metadata.json")
OR_META_PATH = Path("data/raw/openreview/download_metadata.json")
PROF_SUMMARY_PATH = Path("data/raw/profiles/profiles_summary.json")

COVERAGE_MD_PATH = Path("COVERAGE.md")
HANDCHECK_CSV_PATH = Path("data/processed/handcheck_200.csv")

SEED = 20261216
SAMPLE_N = 200


def _fmt_earlier_papers(items: Any) -> str:
    if items is None:
        return ""
    if hasattr(items, "__len__") and len(items) == 0:
        return ""
    parts = [f"{d['venue']} {d['year']} ({d['dblp_key']})" for d in items]
    return "; ".join(parts)


def main() -> None:
    papers = pd.read_parquet(
        PAPERS_PATH,
        columns=["paper_id", "year", "title", "n_authors", "n_reviews", "status", "decision_raw"],
    )
    reviews = pd.read_parquet(REVIEWS_PATH, columns=["review_id", "year"])
    profiles = pd.read_parquet(PROFILES_PATH, columns=["profile_id", "has_career_history", "dblp_url"])
    links = pd.read_parquet(LINKS_PATH)
    history = pd.read_parquet(HISTORY_PATH)
    dblp_pubs = pd.read_parquet(DBLP_PUBS_PATH, columns=["venue", "year"])
    berenslab = pd.read_parquet(BERENSLAB_PATH, columns=["year"]) if BERENSLAB_PATH.exists() else None

    dblp_meta = json.loads(DBLP_META_PATH.read_text(encoding="utf-8")) if DBLP_META_PATH.exists() else {}
    or_meta = json.loads(OR_META_PATH.read_text(encoding="utf-8")) if OR_META_PATH.exists() else {}
    prof_summary = json.loads(PROF_SUMMARY_PATH.read_text(encoding="utf-8")) if PROF_SUMMARY_PATH.exists() else {}

    # 1. Generate hand-check random sample of 200 authorships (seed 20261216)
    # Join ONLY paper title (never status, decision, or ratings)
    paper_titles = papers[["paper_id", "title"]].rename(columns={"title": "paper_title"})
    sample_df = history.sample(n=SAMPLE_N, random_state=SEED).merge(paper_titles, on="paper_id", how="left")
    sample_out = pd.DataFrame(
        {
            "paper_id": sample_df["paper_id"],
            "year": sample_df["year"],
            "paper_title": sample_df["paper_title"],
            "author_position": sample_df["author_position"],
            "author_name": sample_df["author_name"],
            "profile_id": sample_df["canonical_profile_id"].fillna(sample_df["profile_id"]).fillna(""),
            "dblp_pid": sample_df["dblp_pid"].fillna(""),
            "dblp_name": sample_df["dblp_name"].fillna(""),
            "link_method": sample_df["link_method"],
            "link_confidence": sample_df["link_confidence"],
            "n_earlier_dblp_papers": sample_df["n_earlier_dblp_papers"].astype("Int64"),
            "earlier_dblp_papers": sample_df["earlier_dblp_papers"].apply(_fmt_earlier_papers),
            "correct_link": "",
            "note": "",
        }
    )
    HANDCHECK_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    sample_out.to_csv(HANDCHECK_CSV_PATH, index=False, encoding="utf-8-sig")
    print(f"Wrote {HANDCHECK_CSV_PATH} ({len(sample_out)} rows, seed={SEED}).")

    # 2. Compute per-year tables for COVERAGE.md
    years = sorted(papers["year"].unique().tolist())

    # Status breakdown per year
    status_cols = [
        "accepted_oral",
        "accepted_spotlight",
        "accepted_poster",
        "rejected",
        "withdrawn",
        "desk_rejected",
        "under_review",
        "unknown",
    ]
    status_piv = papers.pivot_table(index="year", columns="status", values="paper_id", aggfunc="count", fill_value=0)
    for c in status_cols:
        if c not in status_piv.columns:
            status_piv[c] = 0
    reviews_per_yr = reviews.groupby("year").size().to_dict()
    p4_per_yr = papers[papers["n_reviews"] >= 4].groupby("year").size().to_dict()
    berens_per_yr = berenslab.groupby("year").size().to_dict() if berenslab is not None else {}
    dblp_iclr_per_yr = dblp_pubs[dblp_pubs["venue"] == "ICLR"].groupby("year").size().to_dict()

    # Linking methods per year
    method_cols = [
        "a_profile_dblp_url",
        "b_accepted_iclr_title",
        "b_profile_via_accepted_iclr",
        "c_unique_dblp_name",
        "d_unresolved",
    ]
    link_piv = links.pivot_table(index="year", columns="link_method", values="paper_id", aggfunc="count", fill_value=0)
    for c in method_cols:
        if c not in link_piv.columns:
            link_piv[c] = 0

    # Profile career history coverage (per year on authorships + overall on unique canonical profiles)
    prof_hist_map = dict(zip(profiles["profile_id"], profiles["has_career_history"]))
    hist_aug = history[["year", "canonical_profile_id", "career_stage_at_submission", "institution_at_submission"]].copy()
    hist_aug["has_profile"] = hist_aug["canonical_profile_id"].isin(prof_hist_map)
    hist_aug["profile_has_career_history"] = hist_aug["canonical_profile_id"].map(prof_hist_map).fillna(False)
    hist_aug["has_stage_at_sub"] = hist_aug["career_stage_at_submission"] != "unknown"

    # Hidden authors breakdown by year and status
    hidden_by_yr_status = (
        papers[papers["n_authors"] == 0]
        .pivot_table(index="year", columns="status", values="paper_id", aggfunc="count", fill_value=0)
    )

    dblp_date = dblp_meta.get("dblp.xml.gz", {}).get("last_modified", "unknown")
    dblp_dl_date = dblp_meta.get("dblp.xml.gz", {}).get("downloaded_utc", "2026-12-16")[:10]
    or_dl_date = (or_meta.get("updated_utc") or "2026-12-16")[:10]
    prof_dl_date = (prof_summary.get("built_utc") or "2026-12-16")[:10]

    lines: list[str] = []
    lines.append("# Dataset Coverage Report\n")
    lines.append("## Download Dates and Source Snapshots\n")
    lines.append(f"- **OpenReview submissions, reviews, decisions (ICLR 2017–2027):** downloaded `{or_dl_date}` (public `" + '"everyone"`-readable records only).')
    lines.append(f"- **OpenReview author profiles:** downloaded `{prof_dl_date}` (`110,404` canonical public profiles covering `111,997 / 120,627` = `92.8%` of unique profile IDs).")
    lines.append(f"- **DBLP XML dump (`dblp.xml.gz`):** dump timestamp `{dblp_date}` (downloaded `{dblp_dl_date}`; `64,222` main-track papers across ICLR 2013–2026, ICML 1988–2025, NeurIPS 1987–2025; `4,270,795` canonical DBLP persons).\n")

    lines.append("## 1. Submissions by Year and Status (ICLR 2017–2027)\n")
    lines.append("| Year | Total | Oral | Spotlight | Poster | Rejected | Withdrawn | Desk-Rejected | Under Review | Unknown | ≥4 Reviews | Official Reviews |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for yr in years:
        row = status_piv.loc[yr]
        tot = int(row.sum())
        p4 = int(p4_per_yr.get(yr, 0))
        revs = int(reviews_per_yr.get(yr, 0))
        lines.append(
            f"| {yr} | {tot:,} | {int(row['accepted_oral']):,} | {int(row['accepted_spotlight']):,} | "
            f"{int(row['accepted_poster']):,} | {int(row['rejected']):,} | {int(row['withdrawn']):,} | "
            f"{int(row['desk_rejected']):,} | {int(row['under_review']):,} | {int(row['unknown']):,} | "
            f"{p4:,} | {revs:,} |"
        )
    tot_row = status_piv.sum()
    lines.append(
        f"| **Total** | **{len(papers):,}** | **{int(tot_row['accepted_oral']):,}** | "
        f"**{int(tot_row['accepted_spotlight']):,}** | **{int(tot_row['accepted_poster']):,}** | "
        f"**{int(tot_row['rejected']):,}** | **{int(tot_row['withdrawn']):,}** | "
        f"**{int(tot_row['desk_rejected']):,}** | **{int(tot_row['under_review']):,}** | "
        f"**{int(tot_row['unknown']):,}** | **{sum(p4_per_yr.values()):,}** | **{len(reviews):,}** |\n"
    )

    lines.append("## 2. Comparison Against Public Submission Counts\n")
    lines.append("| Year | This Dataset | `berenslab/iclr-dataset` (`iclr25v2`) | Diff vs berenslab | DBLP Accepted | This Dataset Accepted | External Reference Notes |")
    lines.append("|---:|---:|---:|---:|---:|---:|---|")
    ext_notes = {
        2017: "Exact match on accepted papers (198); +1 submission in OpenReview API",
        2018: "Includes 12 reviewless `Blind_Submission` entries; +1 accepted vs DBLP",
        2019: "Exact match on accepted papers (502); +10 withdrawn/rejected vs earlier scrape",
        2020: "Exact match on accepted papers (687)",
        2021: "-1 accepted vs DBLP (859 vs 860)",
        2022: "Exact match on total submissions (3,422) and DBLP accepted (1,094)",
        2023: "Exact match on total submissions (4,955) and DBLP accepted (1,573)",
        2024: "Exact match on DBLP accepted (2,260); Paper Copilot reports ~7,262–7,404 total",
        2025: "Paper Copilot reports 11,672 total / 3,703 accepted (exact match)",
        2026: "Exact match on DBLP accepted (5,351) and Paper Copilot tracked total (19,814)",
        2027: "Active cycle on 2026-12-16; Paper Copilot reports ~42,762 total, 7,400+ withdrawn, ~2,200+ desk-rejected",
    }
    for yr in years:
        tot = int(status_piv.loc[yr].sum())
        acc = int(status_piv.loc[yr, ["accepted_oral", "accepted_spotlight", "accepted_poster"]].sum())
        b_cnt = berens_per_yr.get(yr)
        b_str = f"{b_cnt:,}" if b_cnt is not None else "—"
        diff_str = f"{tot - b_cnt:+d}" if b_cnt is not None else "—"
        d_acc = dblp_iclr_per_yr.get(yr)
        d_str = f"{d_acc:,}" if d_acc is not None else "—"
        lines.append(f"| {yr} | {tot:,} | {b_str} | {diff_str} | {d_str} | {acc:,} | {ext_notes.get(yr, '')} |")
    lines.append("")

    lines.append("## 3. Author-to-DBLP Linking Coverage by Year (Step 5)\n")
    lines.append("| Year | Public Authorships | (a) Profile DBLP URL | (b) Direct Accepted ICLR Title | (b) Profile via Accepted ICLR | (c) Unique DBLP Name | (d) Unresolved |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|")
    for yr in years:
        row = link_piv.loc[yr] if yr in link_piv.index else pd.Series({c: 0 for c in method_cols})
        n_a = int(row.sum())
        if n_a == 0:
            lines.append(f"| {yr} | 0 | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |")
        else:
            pcts = [100.0 * int(row[c]) / n_a for c in method_cols]
            lines.append(
                f"| {yr} | {n_a:,} | {pcts[0]:.1f}% | {pcts[1]:.1f}% | {pcts[2]:.1f}% | {pcts[3]:.1f}% | {pcts[4]:.1f}% |"
            )
    tot_links = link_piv.sum()
    n_all = int(tot_links.sum())
    all_pcts = [100.0 * int(tot_links[c]) / n_all for c in method_cols]
    lines.append(
        f"| **Total** | **{n_all:,}** | **{all_pcts[0]:.2f}%** | **{all_pcts[1]:.2f}%** | "
        f"**{all_pcts[2]:.2f}%** | **{all_pcts[3]:.2f}%** | **{all_pcts[4]:.2f}%** |\n"
    )

    lines.append("## 4. OpenReview Profile and Career History Coverage (Steps 3 & 6)\n")
    n_profs = len(profiles)
    n_prof_hist = int(profiles["has_career_history"].sum())
    n_prof_dblp = int(profiles["dblp_url"].notna().sum())
    lines.append(
        f"- **Unique public canonical profiles (`data/interim/profiles.parquet`):** `{n_profs:,}` "
        f"(covering `111,997 / 120,627` = `92.8%` of unique requested `~` profile IDs)."
    )
    lines.append(f"- **Profiles with a career history:** `{n_prof_hist:,} / {n_profs:,}` (**{100.0 * n_prof_hist / n_profs:.2f}%**).")
    lines.append(f"- **Profiles with a DBLP URL:** `{n_prof_dblp:,} / {n_profs:,}` (**{100.0 * n_prof_dblp / n_profs:.2f}%**).\n")

    lines.append("| Year | Public Authorships | With `~` Profile ID | Profile Found (Public) | Profile Has Career History | Active Career Stage at Submission (`year - 1`) |")
    lines.append("|---:|---:|---:|---:|---:|---:|")
    for yr in years:
        sub = hist_aug[hist_aug["year"] == yr]
        n_y = len(sub)
        w_pid = int(sub["canonical_profile_id"].notna().sum())
        w_prof = int(sub["has_profile"].sum())
        w_ch = int(sub["profile_has_career_history"].sum())
        w_st = int(sub["has_stage_at_sub"].sum())
        lines.append(
            f"| {yr} | {n_y:,} | {100.0 * w_pid / n_y:.1f}% | {100.0 * w_prof / n_y:.1f}% | "
            f"{100.0 * w_ch / n_y:.1f}% | {100.0 * w_st / n_y:.1f}% |"
        )
    n_h = len(hist_aug)
    lines.append(
        f"| **Total** | **{n_h:,}** | **{100.0 * hist_aug['canonical_profile_id'].notna().sum() / n_h:.1f}%** | "
        f"**{100.0 * hist_aug['has_profile'].sum() / n_h:.1f}%** | "
        f"**{100.0 * hist_aug['profile_has_career_history'].sum() / n_h:.1f}%** | "
        f"**{100.0 * hist_aug['has_stage_at_sub'].sum() / n_h:.1f}%** |\n"
    )

    lines.append("## 5. Submissions with Hidden / Anonymous Authors (`n_authors == 0`)\n")
    lines.append("| Year | Total Hidden-Author Papers | Breakdown by Status |")
    lines.append("|---:|---:|---|")
    for yr in years:
        if yr in hidden_by_yr_status.index:
            hrow = hidden_by_yr_status.loc[yr]
            htot = int(hrow.sum())
            parts = [f"{st}: {int(cnt):,}" for st, cnt in hrow.items() if int(cnt) > 0]
            lines.append(f"| {yr} | {htot:,} | {', '.join(parts)} |")
        else:
            lines.append(f"| {yr} | 0 | — |")
    lines.append("")

    lines.append("## 6. Known Gaps and Data Notes\n")
    lines.append("1. **Withdrawn, desk-rejected, and active papers with hidden authors:** Author anonymity varies by year and status (Table 5). Authors are hidden on 3 rejected papers in 2017, 14 withdrawn and 12 unknown papers in 2018, all 17 desk-rejected papers in 2021, 1 withdrawn paper in 2026, and all 2,250 desk-rejected and 33,001 active `under_review` papers in 2027. Withdrawn and desk-rejected authors are publicly listed in 2019–2020 and 2022–2026 (and withdrawn authors are publicly listed in 2027).")
    lines.append("2. **ICLR 2027 active review cycle (as of 2026-12-16):** Final decisions have not yet been released. All `33,001` active submissions (`under_review`) remain double-blind with hidden authors; `7,511` withdrawn submissions have revealed authors (`39,456` public authorships); `126,407` official reviews are already public.")
    lines.append("3. **Legacy email-based `authorids` (2017–2020):** ICLR 2017–2020 stored email addresses rather than `~` OpenReview profile IDs in `authorids` (≤0.1% have `~` IDs). Raw email addresses are never stored; `profile_id` is left null for those entries, so 2017–2020 authorships rely on DBLP linking methods `(b)` and `(c)` and have `career_stage_at_submission = unknown`.")
    lines.append("4. **Non-public / inactive OpenReview profiles:** `8,630` of `120,627` requested `~` profile IDs (`7.2%`) are not publicly readable (`\"everyone\"` not in `readers`) or no longer exist; they were excluded by the public-only filter.")
    lines.append("5. **ICLR 2026 rating reset (`iclr2026_rating_reset_flag = True`):** Following the November 2025 incident, ICLR 2026 ratings on OpenReview were reset to pre-rebuttal values. Values are recorded verbatim as returned by the API and flagged on all 19,814 papers and 75,859 reviews.")
    lines.append("6. **Review edit history (`first_rating` vs `final_rating`):** API v1 `/references` exposes multi-version public review histories for 2018 (238 rating changes) and 2019 (796 rating changes), and single public snapshots for 2017 and 2020–2023. API v2 `/notes/edits` (2024–2027) exposes only the venue-level `/-/Edit` visibility release (with `rating = null`) to `\"everyone\"`, not reviewer revision edits.")
    lines.append("7. **2018 uncategorized submissions:** 12 `Blind_Submission` records in 2018 have 0 reviews, 0 replies, and no decision note; they are marked `unknown`.")
    lines.append("8. **DBLP dump horizon:** As of `Tue, 15 Dec 2026 21:57:09 GMT`, DBLP indexes ICLR main track through 2026, and ICML and NeurIPS main tracks through 2025 (so ICML 2026 and NeurIPS 2026 are not yet present in DBLP for ICLR 2027 authors' prior histories).")
    lines.append("9. **Hand-check sample:** `data/processed/handcheck_200.csv` contains 200 randomly sampled authorships (`seed = 20261216`) with empty `correct_link` and `note` columns ready for manual link-accuracy verification.\n")

    COVERAGE_MD_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {COVERAGE_MD_PATH}.")


if __name__ == "__main__":
    main()
