# Dataset Coverage Report

*(Step 2 OpenReview counts and public-source comparison populated on 2026-12-16; Steps 3–6 linking and profile coverage sections will be added in Step 7.)*

## Download Dates

- **OpenReview (ICLR 2017–2027):** `2026-12-16`
- **DBLP XML dump (`dblp.xml.gz`):** `Last-Modified: Tue, 15 Dec 2026 21:57:09 GMT` (downloaded `2026-12-16`)

## Submissions by Year and Status (ICLR 2017–2027)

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

*Notes:*
- In 2017 and 2018, `"Invite to Workshop Track"` decisions (47 in 2017; 90 in 2018) are classified as `rejected` from the main conference track; the verbatim decision string is preserved in `decision_raw`.
- In 2018, 12 `Blind_Submission` entries have 0 reviews, 0 replies, and no decision note; they are marked `unknown`.
- In 2026, all 19,814 papers and 75,859 reviews have `iclr2026_rating_reset_flag = True` (ratings were reset to pre-rebuttal values after the November 2025 incident).
- In 2027, final decisions have not yet been released as of `2026-12-16`; active submissions remain double-blind (`under_review`, authors hidden), while withdrawn submissions reveal authors.

## Comparison Against Public Submission Counts

| Year | This Dataset | `berenslab/iclr-dataset` (`iclr25v2.parquet`) | Diff vs berenslab | DBLP Accepted | This Dataset Accepted | External Reference / Notes |
|---:|---:|---:|---:|---:|---:|---|
| 2017 | 490 | 489 | +1 | 198 | 198 | Exact match on accepted papers; +1 submission in OpenReview API |
| 2018 | 1,018 | 1,012 | +6 | 336 | 337 | Includes 12 reviewless `Blind_Submission` entries; +1 accepted vs DBLP |
| 2019 | 1,579 | 1,569 | +10 | 502 | 502 | Exact match on accepted papers; +10 withdrawn/rejected vs earlier scrape |
| 2020 | 2,594 | 2,593 | +1 | 687 | 687 | Exact match on accepted papers |
| 2021 | 3,014 | 3,009 | +5 | 860 | 859 | -1 accepted vs DBLP |
| 2022 | 3,422 | 3,422 | 0 | 1,094 | 1,094 | Exact match on both total submissions and DBLP accepted |
| 2023 | 4,955 | 4,955 | 0 | 1,573 | 1,573 | Exact match on both total submissions and DBLP accepted |
| 2024 | 7,404 | 7,401 | +3 | 2,260 | 2,260 | Exact match on DBLP accepted (2,260); Paper Copilot reports ~7,262–7,404 |
| 2025 | 11,672 | 11,663 | +9 | 3,704 | 3,703 | Paper Copilot reports 11,672 total / 3,703 accepted (exact match) |
| 2026 | 19,814 | — | — | 5,351 | 5,351 | Paper Copilot reports 19,814 tracked / 5,351 accepted (exact match) |
| 2027 | 42,762 | — | — | — | 0 | Paper Copilot early tracking reports ~42,762 total, 7,400+ withdrawn, ~2,200+ desk-rejected |
