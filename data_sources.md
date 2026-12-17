# Data Sources

## DBLP XML Dump (Step 4)

- **Source URLs:**
  - `https://dblp.org/xml/dblp.xml.gz` (size: `1,131,169,773` bytes; `Last-Modified: Tue, 15 Dec 2026 21:57:09 GMT`; ETag `"436c47ed-662b33d6b783d"`; downloaded `2026-12-16T05:03:44Z`)
  - `https://dblp.org/xml/dblp.dtd` (size: `13,134` bytes; `Last-Modified: Wed, 28 Jun 2023 14:19:09 GMT`; ETag `"334e-5ff31445d5140"`)
- **License:** CC0 1.0 Public Domain Dedication (per `dblp.dtd` header).
- **Parser:** `src/dblp_dataset.py`
- **Outputs (untracked under `data/`):**
  - `data/interim/dblp_pubs.parquet` (64,222 main-track papers; 298,869 authorships; 0 missing DBLP person IDs)
  - `data/interim/dblp_persons.parquet` (4,270,795 canonical DBLP person records from `<www key="homepages/...">`, with 2,956 `<crossref>` redirects resolved)

### Main-Track Inclusion and Workshop Exclusion Rules

Only `<inproceedings>` elements whose parent `<crossref>` matches a main conference proceedings volume are retained, excluding entries with `publtype="withdrawn"` (1 paper in `conf/icml/2009`) and authorless front-matter entries (8 entries across `conf/icml/2019` and `conf/nips/2016..2019`):

| Venue | Allowed `<crossref>` pattern | Years covered | Retained paper key prefixes | Papers |
|---|---|---|---|---:|
| ICLR | `^conf/iclr/\d{4}$` | 2013–2026 | `journals/corr/` (2013–2016: 169 papers), `conf/iclr/` (2017–2026: 16,565 papers) | 16,734 |
| ICML | `^conf/icml/\d{4}$` | 1988–2025 | `conf/icml/` | 16,885 |
| NeurIPS | `^conf/nips/\d{4}N?$` (note `conf/nips/1996N`) | 1987–2025 | `conf/nips/` | 30,603 |

*Note:* As of the 2026-12-15 DBLP dump, ICLR is indexed through 2026, while ICML and NeurIPS are indexed through 2025.

**Excluded non-main-track volumes:** Requiring exact year-only `<crossref>` values excludes all co-located workshops, challenges, demos, and side tracks:
- **ICLR:** workshop tracks (`conf/iclr/2013w`, `2014w`, `2015w`, `2017w`, `2018w`), named workshops (`conf/iclr/2019dgs`, `2019drlsp`, `2019rml`, and `conf/icbinb/2025` whose `<booktitle>` is `"ICLR"`), and Tiny Papers tracks (`conf/iclr/2023tiny`, `2024tiny`).
- **ICML:** workshops and challenges (`conf/icml/2006sna`, `2010ltr`, `2011otee`, `2011utl`, `2015mlis`, `2015mlmmi`, `2015mud`, `2016automl`, `2020xxai`, `2022hcai`, `2025terrabytes`), the ICML 2025 Position Paper track (`conf/icml/2025p`), and the unrelated conference `conf/imcl/2018`.
- **NeurIPS:** workshops and mini-symposia (`conf/nips/2008coa`, `2009mscts`, `2011mlini`, `2014hepml`, `2014mlini`, `2015coco`, `2015fe`, `2016coco`, `2016idm`, `2016tsw`, `2019emc2`, `2019ml4h`, `2019vigil`, `2020csw`, `2020ml4h`), Competitions and Demos (`conf/nips/2019demo`, `2020demo`, `2021demo`, `2022demo`, `2022cellseg`), and the standalone NeurIPS 2021 Datasets and Benchmarks proceedings (`conf/nips/2021db`).

### Person ID Resolution

Author names on `<inproceedings>` records are mapped to canonical DBLP person IDs (`pid`) via `<www key="homepages/<pid>">` records in the same dump, resolving `<crossref>` redirects transitively. All 298,869 authorships across the 64,222 retained papers mapped to a unique canonical `pid` with 0 missing values and 0 collisions.

## OpenReview (Step 2)

- **Terms of Use checked:** `https://openreview.net/legal/terms` (last updated November 5, 2026). The OpenReview API is provided for programmatic search and download according to platform access rules; comments/reviews are licensed under CC BY 4.0 and metadata under CC0 1.0.
- **Access and privacy controls:** Authenticated REST sessions (`api.openreview.net` for 2017–2023; `api2.openreview.net` for 2024–2027) at ≤1 request/second (`1.05s` minimum interval) with exponential backoff on HTTP 429/5xx. Every submission note, direct reply, and API v2 field with explicit `readers` is filtered to retain **only records readable by `"everyone"`** (`"everyone" in readers` and `"everyone" not in nonreaders`). Raw email addresses in legacy `authorids` are never written to `authorships.parquet` (only `~...` OpenReview profile IDs are retained).
- **Download dates:** `2026-12-16` (UTC `2026-12-16T08:20Z`–`2026-12-16T08:47Z`).
- **Collector:** `src/openreview_collect.py`
- **Outputs (untracked under `data/`):**
  - Raw public JSON batches per year under `data/raw/openreview/<year>/`
  - `data/interim/papers.parquet` (98,724 submissions across 2017–2027)
  - `data/interim/reviews.parquet` (337,244 official reviews across 2017–2027)
  - `data/interim/authorships.parquet` (322,291 public paper–author pairs; 295,759 with OpenReview `~` profile IDs across 120,627 unique profile IDs; 1-indexed `author_position`)

### Venue IDs and Invitations by Year

| Year | API | Submission / Withdrawn / Desk-Rejected Invitations | Official Review Invitation Pattern | Meta-Review / Decision Invitation Pattern |
|---|---|---|---|---|
| 2017 | v1 | `ICLR.cc/2017/conference/-/submission` | `.../paper{N}/official/review` (excludes `.../public/review`) | `.../paper{N}/acceptance` |
| 2018 | v1 | `ICLR.cc/2018/Conference/-/Blind_Submission`, `Withdrawn_Submission`, `Desk_Rejected_Submission` (0) | `.../-/Paper{N}/Official_Review` | `ICLR.cc/2018/Conference/-/Acceptance_Decision` |
| 2019 | v1 | `ICLR.cc/2019/Conference/-/Blind_Submission`, `Withdrawn_Submission`, `Desk_Rejected_Submission` (0) | `.../-/Paper{N}/Official_Review` | `.../-/Paper{N}/Meta_Review` (holds final `recommendation`) |
| 2020 | v1 | `ICLR.cc/2020/Conference/-/Blind_Submission`, `Withdrawn_Submission`, `Desk_Rejected_Submission` | `.../Paper{N}/-/Official_Review` | `.../Paper{N}/-/Decision` |
| 2021 | v1 | `ICLR.cc/2021/Conference/-/Blind_Submission`, `Withdrawn_Submission`, `Desk_Rejected_Submission` | `.../Paper{N}/-/Official_Review` | `.../Paper{N}/-/Decision` |
| 2022 | v1 | `ICLR.cc/2022/Conference/-/Blind_Submission`, `Withdrawn_Submission`, `Desk_Rejected_Submission` | `.../Paper{N}/-/Official_Review` | `.../Paper{N}/-/Decision` |
| 2023 | v1 | `ICLR.cc/2023/Conference/-/Blind_Submission`, `Withdrawn_Submission`, `Desk_Rejected_Submission` | `.../Paper{N}/-/Official_Review` | `.../Paper{N}/-/Decision` (includes metareview summary) |
| 2024 | v2 | `ICLR.cc/2024/Conference/-/Submission` (final state via `content.venueid`: `Conference`, `Rejected_Submission`, `Withdrawn_Submission`, `Desk_Rejected_Submission`) | `.../Submission{N}/-/Official_Review` | `.../Submission{N}/-/Meta_Review`, `.../Submission{N}/-/Decision` |
| 2025 | v2 | `ICLR.cc/2025/Conference/-/Submission` (final state via `content.venueid`) | `.../Submission{N}/-/Official_Review` | `.../Submission{N}/-/Meta_Review`, `.../Submission{N}/-/Decision` |
| 2026 | v2 | `ICLR.cc/2026/Conference/-/Submission` (final state via `content.venueid`) | `.../Submission{N}/-/Official_Review` | `.../Submission{N}/-/Meta_Review`, `.../Submission{N}/-/Decision` |
| 2027 | v2 | `ICLR.cc/2027/Conference/-/Submission` (active cycle as of 2026-12-16: `Submission`, `Withdrawn_Submission`, `Desk_Rejected_Submission`) | `.../Submission{N}/-/Official_Review` | Not yet released as of 2026-12-16 |

### Year-Specific Schema and Data Notes

- **Rating and sub-score forms:**
  - 2017–2019, 2021: `rating` (1–10), `confidence` (1–5).
  - 2020: `rating` (1–8), no numeric `confidence`; form records `experience_assessment`, `review_assessment:_thoroughness_in_paper_reading`, `review_assessment:_checking_correctness_of_experiments`, and `review_assessment:_checking_correctness_of_derivations_and_theory`.
  - 2022–2023: overall score stored in `recommendation` (1–10), plus `confidence`, `correctness`, `technical_novelty_and_significance`, `empirical_novelty_and_significance`, and `flag_for_ethics_review`.
  - 2024–2026: `rating` (1–10), `confidence` (1–5), `soundness`, `presentation`, `contribution`, and `flag_for_ethics_review`.
  - 2027: `rating`, `confidence`, `soundness`, `presentation`, `informativeness`, and `flag_for_ethics_review`.
  - All sub-scores are stored in dedicated columns plus `subscores_json`.
- **Primary area:** Available in 2023 (`Please_choose_the_closest_area_that_your_submission_falls_into`) and 2024–2027 (`primary_area`); absent in 2017–2022.
- **Edit history (`first_rating` vs `final_rating`):**
  - API v1 `/references` exposes public initial creation snapshots for 2017–2023 (recording 238 rating changes in 2018 and 796 in 2019; 0 public pre-rebuttal changes exposed in 2017 and 2020–2023).
  - API v2 `/notes/edits` only exposes the venue-level `/-/Edit` visibility-release record (with `rating=None`) to `"everyone"`, not reviewer revision edits; `first_rating` is populated only where `tmdate <= tcdate + 1000ms` (unmodified reviews).
- **ICLR 2026 rating reset:** All 2026 papers and reviews carry `iclr2026_rating_reset_flag = True` to mark the November 2025 incident in which ratings were reset to pre-rebuttal values; values are recorded verbatim from the API without adjustment.
- **ICLR 2027 status:** As of 2026-12-16, ICLR 2027 is in the active review/rebuttal phase (`33,001` active submissions marked `under_review` with anonymous authors; `7,511` withdrawn submissions with revealed structured author dicts including `username` and `fullname`; `2,250` desk-rejected submissions with hidden authors; `126,407` public official reviews).

## OpenReview Profiles (Step 3)

- **Endpoint:** `POST https://api2.openreview.net/profiles/search` (`{"ids": [...]}` in batches of 500 at ≤1 request/second).
- **Download date:** `2026-12-16` (`2026-12-16T08:54Z`–`2026-12-16T09:00Z`).
- **Privacy and public-only filtering:** Only profiles with `"everyone"` in `readers` and not in `nonreaders` are kept (8,483 non-public/inactive records filtered out). Any email fields are reduced to unique lowercase domains only before saving; full email addresses, `dobTimestamp`, and private fields are never saved to disk.
- **Collector:** `src/openreview_profiles.py`
- **Outputs (untracked under `data/`):**
  - Sanitized raw batches under `data/raw/profiles/`
  - `data/interim/profiles.parquet`: `110,404` canonical public profiles covering `111,997` of `120,627` unique requested OpenReview profile IDs (`92.8%`; accounting for merged alias usernames), with `48,752` (`44.2%`) listing a DBLP URL and `110,117` (`99.7%`) containing career history entries.

## arXiv Metadata via OAI-PMH (TASK-02 Step 1)

- **Documentation and Terms of Use checked (`2026-12-17`):**
  - Bulk metadata access / OAI-PMH documentation: `https://info.arxiv.org/help/oa/index.html` and `https://info.arxiv.org/help/bulk_data.html`
  - API Terms of Use: `https://info.arxiv.org/help/api/tou.html`
  - Metadata harvesting policy: `https://info.arxiv.org/help/oa/metadataPolicy.html`
- **OAI-PMH base URL:** `https://oaipmh.arxiv.org/oai` (OAI-PMH v2.0; updated from `http://export.arxiv.org/oai2` in March 2025).
- **Metadata format:** `arXiv` (exposes `<created>` as the date of the first version, `<updated>`, separated author names, `<title>`, `<categories>`, and `<abstract>`).
- **Published rate limit:** No more than 1 request every 3 seconds, limited to a single connection at a time across all machines under the harvester's control (enforced in `src/arxiv_harvest.py` via a single `requests.Session`, ≥3.1s minimum start-to-start interval, ≥0.5s post-response gap, and `Retry-After` / exponential backoff on HTTP 429/5xx).
- **License:** Descriptive metadata about arXiv e-prints obtained via OAI-PMH is made available under the **Creative Commons Universal (CC0 1.0) Public Domain Declaration** (metadata may be reused in non-commercial and commercial systems; full-text e-prints remain subject to separate copyright/distribution licenses and are not harvested).
- **Harvest scope:** Sets `cs`, `stat`, `eess`, `math`, `physics`, and `q-bio`, datestamps `from=2016-01-01` to `until=2026-12-17`, no login (harvested `2026-12-17T00:44Z`–`2026-12-17T06:02Z`; parsed `2026-12-17T06:17Z`).
- **Harvester:** `src/arxiv_harvest.py` (resumable via per-set `state.json` resumption tokens with datestamp fallback on daily token expiry).
- **Outputs (untracked under `data/`):**
  - Compressed raw OAI-PMH XML responses under `data/raw/arxiv/<set>/page_*.xml.gz` (`2,180` pages total: `cs` 770 pages / `1,000,822` raw; `stat` 107 / `138,272`; `eess` 113 / `145,901`; `math` 456 / `592,342`; `physics` 701 / `911,161`; `q-bio` 33 / `41,686`)
  - `data/interim/arxiv.parquet`: `2,306,791` unique arXiv records (`2,830,184` raw records; `523,393` cross-set duplicates dropped by `arxiv_id`)
- **First-version (`v1`) date note (TASK-02 Step 2):** Following arXiv's March 2025 OAI-PMH rewrite (`https://oaipmh.arxiv.org/oai`), the `<created>` element in `metadataPrefix=arXiv` reports the creation date of the *latest* version rather than `v1` for multi-version papers (`24,541 / 46,067` matched ICLR papers). To ensure `data/interim/paper_arxiv.parquet` records the true first-version date, `src/match_arxiv.py` resolves exact `v1` `<published>` dates (`YYYY-MM-DD`, verified identical to `arXivRaw` `v1`) for all `45,505` unique candidate arXiv IDs via the official arXiv Atom API (`POST https://export.arxiv.org/api/query`, 500 IDs/request, 1 connection, ≤1 request per 3 seconds, CC0 1.0 metadata, cached under `data/raw/arxiv/v1_dates/`).



