# Dataset Coverage Report

## Download Dates and Source Snapshots

- **OpenReview submissions, reviews, decisions (ICLR 2017–2027):** downloaded `2026-12-16` (public `"everyone"`-readable records only).
- **OpenReview author profiles:** downloaded `2026-12-16` (`110,404` canonical public profiles covering `111,997 / 120,627` = `92.8%` of unique profile IDs).
- **DBLP XML dump (`dblp.xml.gz`):** dump timestamp `Tue, 15 Dec 2026 21:57:09 GMT` (downloaded `2026-12-16`; `64,222` main-track papers across ICLR 2013–2026, ICML 1988–2025, NeurIPS 1987–2025; `4,270,795` canonical DBLP persons).

## 1. Submissions by Year and Status (ICLR 2017–2027)

| Year | Total | Oral | Spotlight | Poster | Rejected | Withdrawn | Desk-Rejected | Under Review | Unknown | ≥4 Reviews | Official Reviews |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2017 | 490 | 15 | 0 | 183 | 292 | 0 | 0 | 0 | 0 | 24 | 1,489 |
| 2018 | 1,018 | 23 | 0 | 314 | 586 | 83 | 0 | 0 | 12 | 19 | 2,930 |
| 2019 | 1,579 | 24 | 0 | 478 | 917 | 160 | 0 | 0 | 0 | 77 | 4,764 |
| 2020 | 2,594 | 48 | 108 | 531 | 1,526 | 369 | 12 | 0 | 0 | 177 | 7,775 |
| 2021 | 3,014 | 53 | 114 | 692 | 1,735 | 403 | 17 | 0 | 0 | 2,381 | 11,508 |
| 2022 | 3,422 | 55 | 175 | 864 | 1,523 | 779 | 26 | 0 | 0 | 2,676 | 13,161 |
| 2023 | 4,955 | 91 | 280 | 1,202 | 2,219 | 1,145 | 18 | 0 | 0 | 3,414 | 18,575 |
| 2024 | 7,404 | 86 | 367 | 1,807 | 3,430 | 1,661 | 53 | 0 | 0 | 5,432 | 28,028 |
| 2025 | 11,672 | 213 | 380 | 3,110 | 4,907 | 2,992 | 70 | 0 | 0 | 9,784 | 46,748 |
| 2026 | 19,814 | 224 | 0 | 5,127 | 8,345 | 5,210 | 908 | 0 | 0 | 16,079 | 75,859 |
| 2027 | 42,762 | 0 | 0 | 0 | 0 | 7,511 | 2,250 | 33,001 | 0 | 3,822 | 126,407 |
| **Total** | **98,724** | **832** | **1,424** | **14,308** | **25,480** | **20,313** | **3,354** | **33,001** | **12** | **43,885** | **337,244** |

## 2. Comparison Against Public Submission Counts

| Year | This Dataset | `berenslab/iclr-dataset` (`iclr25v2`) | Diff vs berenslab | DBLP Accepted | This Dataset Accepted | External Reference Notes |
|---:|---:|---:|---:|---:|---:|---|
| 2017 | 490 | 489 | +1 | 198 | 198 | Exact match on accepted papers (198); +1 submission in OpenReview API |
| 2018 | 1,018 | 1,012 | +6 | 336 | 337 | Includes 12 reviewless `Blind_Submission` entries; +1 accepted vs DBLP |
| 2019 | 1,579 | 1,569 | +10 | 502 | 502 | Exact match on accepted papers (502); +10 withdrawn/rejected vs earlier scrape |
| 2020 | 2,594 | 2,593 | +1 | 687 | 687 | Exact match on accepted papers (687) |
| 2021 | 3,014 | 3,009 | +5 | 860 | 859 | -1 accepted vs DBLP (859 vs 860) |
| 2022 | 3,422 | 3,422 | +0 | 1,094 | 1,094 | Exact match on total submissions (3,422) and DBLP accepted (1,094) |
| 2023 | 4,955 | 4,955 | +0 | 1,573 | 1,573 | Exact match on total submissions (4,955) and DBLP accepted (1,573) |
| 2024 | 7,404 | 7,401 | +3 | 2,260 | 2,260 | Exact match on DBLP accepted (2,260); Paper Copilot reports ~7,262–7,404 total |
| 2025 | 11,672 | 11,663 | +9 | 3,704 | 3,703 | Paper Copilot reports 11,672 total / 3,703 accepted (exact match) |
| 2026 | 19,814 | — | — | 5,351 | 5,351 | Exact match on DBLP accepted (5,351) and Paper Copilot tracked total (19,814) |
| 2027 | 42,762 | — | — | — | 0 | Active cycle on 2026-12-16; Paper Copilot reports ~42,762 total, 7,400+ withdrawn, ~2,200+ desk-rejected |

## 3. Author-to-DBLP Linking Coverage by Year (Step 5)

| Year | Public Authorships | (a) Profile DBLP URL | (b) Direct Accepted ICLR Title | (b) Profile via Accepted ICLR | (c) Unique DBLP Name | (d) Unresolved |
|---:|---:|---:|---:|---:|---:|---:|
| 2017 | 1,805 | 0.1% | 44.2% | 0.0% | 45.0% | 10.8% |
| 2018 | 3,788 | 0.0% | 37.2% | 0.0% | 49.3% | 13.4% |
| 2019 | 6,227 | 0.0% | 34.4% | 0.0% | 49.8% | 15.8% |
| 2020 | 10,624 | 0.0% | 28.7% | 0.0% | 53.6% | 17.7% |
| 2021 | 12,446 | 57.4% | 11.1% | 8.5% | 16.3% | 6.7% |
| 2022 | 14,913 | 62.0% | 11.3% | 8.9% | 12.2% | 5.6% |
| 2023 | 22,548 | 62.8% | 10.8% | 9.8% | 11.2% | 5.4% |
| 2024 | 35,912 | 63.6% | 11.1% | 9.8% | 10.5% | 5.1% |
| 2025 | 61,992 | 59.2% | 12.7% | 9.8% | 12.6% | 5.7% |
| 2026 | 112,580 | 54.7% | 12.9% | 9.2% | 15.1% | 8.1% |
| 2027 | 39,456 | 44.7% | 0.0% | 9.3% | 27.7% | 18.3% |
| **Total** | **322,291** | **52.54%** | **12.18%** | **8.77%** | **17.78%** | **8.74%** |

## 4. OpenReview Profile and Career History Coverage (Steps 3 & 6)

- **Unique public canonical profiles (`data/interim/profiles.parquet`):** `110,404` (covering `111,997 / 120,627` = `92.8%` of unique requested `~` profile IDs).
- **Profiles with a career history:** `110,117 / 110,404` (**99.74%**).
- **Profiles with a DBLP URL:** `48,752 / 110,404` (**44.16%**).

| Year | Public Authorships | With `~` Profile ID | Profile Found (Public) | Profile Has Career History | Active Career Stage at Submission (`year - 1`) |
|---:|---:|---:|---:|---:|---:|
| 2017 | 1,805 | 0.1% | 0.1% | 0.1% | 0.1% |
| 2018 | 3,788 | 0.0% | 0.0% | 0.0% | 0.0% |
| 2019 | 6,227 | 0.1% | 0.1% | 0.1% | 0.0% |
| 2020 | 10,624 | 0.1% | 0.0% | 0.0% | 0.0% |
| 2021 | 12,446 | 84.7% | 77.2% | 76.4% | 71.5% |
| 2022 | 14,913 | 94.2% | 85.7% | 85.4% | 80.3% |
| 2023 | 22,548 | 95.4% | 85.9% | 85.7% | 81.7% |
| 2024 | 35,912 | 99.1% | 88.9% | 88.9% | 85.3% |
| 2025 | 61,992 | 100.0% | 90.0% | 89.9% | 87.5% |
| 2026 | 112,580 | 100.0% | 90.7% | 90.7% | 88.9% |
| 2027 | 39,456 | 100.0% | 91.0% | 91.0% | 89.4% |
| **Total** | **322,291** | **91.8%** | **83.0%** | **82.9%** | **80.5%** |

## 5. Submissions with Hidden / Anonymous Authors (`n_authors == 0`)

| Year | Total Hidden-Author Papers | Breakdown by Status |
|---:|---:|---|
| 2017 | 3 | rejected: 3 |
| 2018 | 26 | unknown: 12, withdrawn: 14 |
| 2019 | 0 | — |
| 2020 | 0 | — |
| 2021 | 17 | desk_rejected: 17 |
| 2022 | 0 | — |
| 2023 | 0 | — |
| 2024 | 0 | — |
| 2025 | 0 | — |
| 2026 | 1 | withdrawn: 1 |
| 2027 | 35,251 | desk_rejected: 2,250, under_review: 33,001 |

## 6. Known Gaps and Data Notes

1. **Withdrawn, desk-rejected, and active papers with hidden authors:** Author anonymity varies by year and status (Table 5). Authors are hidden on 3 rejected papers in 2017, 14 withdrawn and 12 unknown papers in 2018, all 17 desk-rejected papers in 2021, 1 withdrawn paper in 2026, and all 2,250 desk-rejected and 33,001 active `under_review` papers in 2027. Withdrawn and desk-rejected authors are publicly listed in 2019–2020 and 2022–2026 (and withdrawn authors are publicly listed in 2027).
2. **ICLR 2027 active review cycle (as of 2026-12-16):** Final decisions have not yet been released. All `33,001` active submissions (`under_review`) remain double-blind with hidden authors; `7,511` withdrawn submissions have revealed authors (`39,456` public authorships); `126,407` official reviews are already public.
3. **Legacy email-based `authorids` (2017–2020):** ICLR 2017–2020 stored email addresses rather than `~` OpenReview profile IDs in `authorids` (≤0.1% have `~` IDs). Raw email addresses are never stored; `profile_id` is left null for those entries, so 2017–2020 authorships rely on DBLP linking methods `(b)` and `(c)` and have `career_stage_at_submission = unknown`.
4. **Non-public / inactive OpenReview profiles:** `8,630` of `120,627` requested `~` profile IDs (`7.2%`) are not publicly readable (`"everyone"` not in `readers`) or no longer exist; they were excluded by the public-only filter.
5. **ICLR 2026 rating reset (`iclr2026_rating_reset_flag = True`):** Following the November 2025 incident, ICLR 2026 ratings on OpenReview were reset to pre-rebuttal values. Values are recorded verbatim as returned by the API and flagged on all 19,814 papers and 75,859 reviews.
6. **Review edit history (`first_rating` vs `final_rating`):** API v1 `/references` exposes multi-version public review histories for 2018 (238 rating changes) and 2019 (796 rating changes), and single public snapshots for 2017 and 2020–2023. API v2 `/notes/edits` (2024–2027) exposes only the venue-level `/-/Edit` visibility release (with `rating = null`) to `"everyone"`, not reviewer revision edits.
7. **2018 uncategorized submissions:** 12 `Blind_Submission` records in 2018 have 0 reviews, 0 replies, and no decision note; they are marked `unknown`.
8. **DBLP dump horizon:** As of `Tue, 15 Dec 2026 21:57:09 GMT`, DBLP indexes ICLR main track through 2026, and ICML and NeurIPS main tracks through 2025 (so ICML 2026 and NeurIPS 2026 are not yet present in DBLP for ICLR 2027 authors' prior histories).
9. **Hand-check sample:** `data/processed/handcheck_200.csv` contains 200 randomly sampled authorships (`seed = 20261216`) with empty `correct_link` and `note` columns ready for manual link-accuracy verification.

## 7. arXiv Preprint Matching Coverage by Year (TASK-02)

- **arXiv OAI-PMH snapshot:** harvested sets `q-bio, stat, eess, cs, math, physics` with datestamps `2016-01-01` to `2026-12-17` (`2,306,791` unique arXiv records in `data/interim/arxiv.parquet`).
- **Matching equality:** matching uses only submission title, authors, and abstract (identical rules for every paper; `status`, decisions, and ratings are never read).

| Year | Papers | Matched | Matched % | `title_exact` | `title_only` | `title_fuzzy` | `abstract` | No Match | No Match % |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2017 | 490 | 343 | 70.0% | 323 | 2 | 11 | 7 | 147 | 30.0% |
| 2018 | 1,018 | 633 | 62.2% | 561 | 14 | 27 | 31 | 385 | 37.8% |
| 2019 | 1,579 | 906 | 57.4% | 797 | 0 | 61 | 48 | 673 | 42.6% |
| 2020 | 2,594 | 1,457 | 56.2% | 1,264 | 0 | 111 | 82 | 1,137 | 43.8% |
| 2021 | 3,014 | 1,758 | 58.3% | 1,556 | 4 | 104 | 94 | 1,256 | 41.7% |
| 2022 | 3,422 | 1,907 | 55.7% | 1,687 | 0 | 122 | 98 | 1,515 | 44.3% |
| 2023 | 4,955 | 2,751 | 55.5% | 2,388 | 0 | 203 | 160 | 2,204 | 44.5% |
| 2024 | 7,404 | 4,349 | 58.7% | 3,751 | 0 | 341 | 257 | 3,055 | 41.3% |
| 2025 | 11,672 | 6,976 | 59.8% | 6,085 | 0 | 536 | 355 | 4,696 | 40.2% |
| 2026 | 19,814 | 11,500 | 58.0% | 10,011 | 0 | 901 | 588 | 8,314 | 42.0% |
| 2027 | 42,762 | 13,487 | 31.5% | 1,728 | 11,518 | 138 | 103 | 29,275 | 68.5% |
| **Total** | **98,724** | **46,067** | **46.7%** | **30,151** | **11,538** | **2,555** | **1,823** | **52,657** | **53.3%** |

## 8. OpenReview Dates, Code Links, and Supplementary Fields by Year (TASK-02)

| Year | Papers | With First Review | Has Code Link | Code Link % | Has Supplementary | Supplementary % | Fields Available in Record | Code Link Field Breakdown |
|---:|---:|---:|---:|---:|---:|---:|---|---|
| 2017 | 490 | 490 | 4 | 0.8% | 0 | 0.0% | abstract/text | `abstract`: 4 |
| 2018 | 1,018 | 972 | 258 | 25.3% | 0 | 0.0% | abstract/text, code | `code_badge`: 249, `code_badge;abstract`: 8, `abstract`: 1 |
| 2019 | 1,579 | 1,565 | 311 | 19.7% | 0 | 0.0% | abstract/text, code | `code_badge`: 289, `code_badge;abstract`: 21, `abstract`: 1 |
| 2020 | 2,594 | 2,561 | 966 | 37.2% | 0 | 0.0% | abstract/text, code | `code`: 828, `code_badge`: 106, `code;abstract`: 26, `code_badge;abstract`: 5, `abstract`: 1 |
| 2021 | 3,014 | 2,979 | 485 | 16.1% | 1,324 | 43.9% | abstract/text, code, supplementary_material | `code_badge`: 349, `code_badge;abstract`: 89, `abstract`: 42, `code_badge;one-sentence_summary`: 3, `one-sentence_summary`: 2 |
| 2022 | 3,422 | 3,375 | 155 | 4.5% | 1,509 | 44.1% | abstract/text, code (empty), supplementary_material | `abstract`: 155 |
| 2023 | 4,955 | 4,919 | 306 | 6.2% | 2,312 | 46.7% | abstract/text, supplementary_material | `abstract`: 306 |
| 2024 | 7,404 | 7,262 | 564 | 7.6% | 3,794 | 51.2% | abstract/text, supplementary_material | `abstract`: 564 |
| 2025 | 11,672 | 11,520 | 1,114 | 9.5% | 4,540 | 38.9% | abstract/text, supplementary_material | `abstract`: 1,113, `TLDR`: 1 |
| 2026 | 19,814 | 19,474 | 1,850 | 9.3% | 7,776 | 39.2% | abstract/text, supplementary_material | `abstract`: 1,850 |
| 2027 | 42,762 | 40,777 | 2,413 | 5.6% | 17,091 | 40.0% | abstract/text, supplementary_material | `abstract`: 2,412, `TLDR`: 1 |
| **Total** | **98,724** | **95,894** | **8,426** | **8.5%** | **38,346** | **38.8%** | — | — |

### Notes on Code Fields, Supplementary Fields, and Hand-Check Sample (TASK-02)

1. **Dedicated `code` field availability:** A `code` key appears in raw OpenReview submission records only in 2018–2022 (empty on all 69 records where it appears in 2022; absent in 2017 and 2023–2027). In 2020, `code` contains author-entered URLs (recorded as `code`) alongside OpenReview/PapersWithCode badges (`code_badge`). In 2018, 2019, and 2021, non-empty `code` values are OpenReview/PapersWithCode markdown badges (`code_badge`), which are distinguished in `code_field` so downstream analyses can separate them from author-submitted links.
2. **`supplementary_material` availability:** Present in 2021–2027 (author-uploaded `.zip`/`.pdf` attachments); absent in 2017–2020.
3. **Text-scanned code domains:** Across all years 2017–2027, non-system submission content fields (`abstract`, `TL;DR`/`TLDR`, `one-sentence_summary`, etc.) are scanned identically for `github.com`, `gitlab.com`, `bitbucket.org`, `huggingface.co`, `zenodo.org`, `osf.io`, and `anonymous.4open.science`.
4. **Hidden-author papers in arXiv matching:** Papers with hidden authors (notably active `under_review` and `desk_rejected` papers in ICLR 2027) can only match via exact normalized title (`title_only`).
5. **arXiv hand-check sample:** `data/processed/handcheck_arxiv_100.csv` contains 100 randomly sampled papers (`seed = 20261217`; 60 matched, 40 unmatched) with empty `correct` and `note` columns.
