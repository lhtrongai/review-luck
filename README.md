# Decision flip probability within ICLR review panels

Code, preregistration and aggregate results for the paper

> Trong Hoang Le. *Decision flip probability within ICLR review panels by prior publication at ICLR, NeurIPS or ICML, 2021–2025.* Submitted to *Scientometrics*, 2026.

The study asks how often two disjoint pairs of reviewers from the same ICLR panel would lead to different decisions, and whether this differs between papers with and without an author already published at ICLR, NeurIPS or ICML. It uses only public records from OpenReview, DBLP and arXiv.

- **Preregistration:** OSF, https://osf.io/g2jws (text also in `docs/preregistration.md`).
- **Code at registration:** git tag `registration-code` (commit `ae4181b`).
- **Changes after registration:** `docs/changes-after-registration.md`, with dates and reasons. Outputs of the registered code are kept unchanged in `results/registered_code/`; outputs of the corrected code are in `results/`.
- **Code and results of the submitted manuscript:** commit `fa99f2f` and later.

## What is and is not in this repository

Included:

- all code (`src/`) and the GitHub Actions workflows used for the long runs (`.github/workflows/`);
- aggregate result tables (`results/`), coverage report (`COVERAGE.md`) and data sources with access dates (`data_sources.md`);
- `shared/iclr_scores_2017_2026.csv`: year, status and review scores of each ICLR 2017–2026 submission, with no paper ID, title, author or group label. It is enough for the tests on made-up data.

Not included: raw downloads and the per-paper analysis file with author-experience labels. Names and submission IDs were removed from that file, but public score combinations could still link a row to an individual paper, so it is not released. Every per-paper file can be rebuilt from the public sources with the code below.

## Setup

Python 3.13 or later.

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
```

## Reproduce

### 1. Tests on made-up data (no download needed)

```
python src/synthetic_check.py                    # known differences, about 1,000 made-up datasets
python src/synthetic_check.py main_test          # false alarms of the main test
python src/synthetic_check.py false_alarms 0     # false alarms of the matched-score test, parts 0 to 3
python src/synthetic_check.py prestige_test      # matched-score test with institution prestige
python src/synthetic_check.py common_rule_test 0 # flip gap with one decision rule for both groups, parts 0 to 4
python src/synthetic_check.py join               # put the parts of the last two together
```

The long ones also run on GitHub Actions (`made-up-data-tests`, `controls-test`). They use all processor cores and take hours on a laptop; set `WORKERS` to use fewer cores, and `OPENBLAS_NUM_THREADS=1`.

### 2. Reproduction of published ICLR disagreement rates

Place `iclr25v2.parquet` from the public `berenslab/iclr-dataset` in `data/raw/berenslab/`, then:

```
python src/split_half.py
python src/committee_simulation.py
```

### 3. Building the dataset from public sources

Run from the repository root; outputs go to `data/` (not tracked). Sources, access dates and rate limits are in `data_sources.md`.

| Step | Script | What it does |
|---|---|---|
| 1 | `openreview_collect.py` | ICLR 2017–2027 submissions, reviews, meta-reviews and decisions from OpenReview |
| 2 | `openreview_profiles.py` | public OpenReview author profiles |
| 3 | `dblp_dataset.py` | DBLP XML dump, main-track ICLR, NeurIPS and ICML papers |
| 4 | `link_authors_dblp.py` | links OpenReview authorships to DBLP persons |
| 5 | `build_author_history.py` | earlier publications of every authorship |
| 6 | `build_coverage_and_handcheck.py` | `COVERAGE.md` and the authorship hand-check sample |
| 7 | `arxiv_harvest.py`, `match_arxiv.py` | arXiv metadata and the earliest matching preprint |
| 8 | `openreview_signals.py`, `build_arxiv_coverage_and_handcheck.py` | submission and review dates, coverage tables |
| 9 | `dblp_first_year.py` | first DBLP record of every candidate person |
| 10 | `dataset.py`, `paper_groups.py`, `prestige.py` | scores, decisions, group and prestige labels (made without the decision) |

The two OpenReview scripts log in with an OpenReview account read from the environment (`OPENREVIEW_USERNAME`, `OPENREVIEW_PASSWORD`; the scripts read them from the Windows registry, adapt `read_credentials_from_registry()` on other systems).

### 4. Analysis

```
python src/main_analysis.py real          # main analysis (sections 5-6 of the registration)
python src/main_analysis.py real first    # first run on 2024-2025
python src/sensitivity.py real            # sensitivity analyses
python src/review_checks.py local         # checks after the review of the results
python src/revision_checks.py             # checks asked for by the review of the manuscript
python src/revision_heavy.py 2000 cluster # heavy part: cluster, benchmark, spread, newton
python src/reproduce_ibrahim.py           # raw acceptance near the line by institution prestige
```

`analysis_data.real_papers()` refuses to load real labels unless `docs/osf-registration.txt` holds the OSF address. `src/cloud_export.py` writes `cloud/papers.parquet`, the per-paper file without IDs or names that the `real-analysis`, `review-checks` and `revision-checks` workflows used; that file is not public, so those workflows only run in a copy where it is provided.

| Module | Role |
|---|---|
| `flip_analysis.py` | flip probability by group and its three parts |
| `matched_scores.py` | acceptance at the same scores |
| `reviews.py` | scores, decisions and the score-to-decision rule |
| `analysis_data.py` | papers, labels and covariates together |
| `label_audit.py`, `revision_labels.py` | hand audit of 50 labels and other label definitions |

## License

Code: MIT License (`LICENSE`). Documentation and result tables (`docs/`, `results/`, `*.md`): CC BY 4.0. Source records from OpenReview, DBLP and arXiv remain under the terms of those services.

## Citation

Le, T. H. (2026). Decision flip probability within ICLR review panels by prior publication at ICLR, NeurIPS or ICML, 2021–2025. Manuscript submitted to *Scientometrics*. Preregistration: https://osf.io/g2jws
