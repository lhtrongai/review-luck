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

*(Pending resolution of OpenReview API authentication.)*
