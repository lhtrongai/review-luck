# Decision consistency in ICLR peer review

Code for studying how often the accept or reject decision of an ICLR submission would change with a different set of reviewers, from public review records.

`src/` first reproduces the per-year disagreement rates published in arXiv 2610.06591 (version 2) from the public `berenslab/iclr-dataset` scrape (file `data/iclr25v2.parquet`, ICLR 2017-2025). Raw data stay in `data/`, which is not tracked.

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python src/split_half.py
.venv/Scripts/python src/committee_simulation.py
```

Place `iclr25v2.parquet` in `data/raw/berenslab/` before running. Tables are written to `results/`.

## Dataset collection

The data pipeline collects public ICLR OpenReview records (submissions, reviews, meta-reviews, decisions, and public author profiles) for 2017–2027 together with DBLP main-track publication histories for ICLR, NeurIPS, and ICML, links OpenReview authors to DBLP person records, and builds local tabular datasets under `data/` for research on peer review.


## Analysis

The question is whether the chance that a decision would change with other reviewers differs between papers with and without an author already published at ICLR, NeurIPS or ICML. The plan is in `docs/preregistration-draft.md`.

| File in `src/` | What it does |
|---|---|
| `dataset.py` | loads papers, scores and decisions; writes `shared/iclr_scores_2017_2026.csv` |
| `paper_groups.py`, `prestige.py` | group and institution labels, made without using decisions |
| `flip_analysis.py` | flip probability by group and its three parts |
| `matched_scores.py` | acceptance at the same scores |
| `analysis_data.py` | puts papers, labels and covariates together; real labels are locked until the plan is registered |
| `main_analysis.py` | the main analysis |
| `sensitivity.py` | sensitivity analyses and features of stable papers |
| `synthetic_check.py` | all of the above on made-up papers with known differences |

`shared/iclr_scores_2017_2026.csv` holds the year, status and review scores of each paper, with no paper ID, title or author. It is enough for the tests on made-up data:

```
python src/synthetic_check.py                    # known differences, about 1,000 made-up datasets
python src/synthetic_check.py main_test          # false alarms of the main test
python src/synthetic_check.py false_alarms 0     # false alarms of the matched-score test, parts 0 to 3
python src/synthetic_check.py prestige_test      # matched-score test with institution prestige
python src/synthetic_check.py common_rule_test 0 # flip gap with one decision rule for both groups, parts 0 to 4
python src/synthetic_check.py join               # put the parts of the last two together
```

The last two also run on GitHub Actions (`made-up-data-tests`). They use all processor cores and take hours on a laptop. Set `WORKERS` to use fewer cores, and `OPENBLAS_NUM_THREADS=1`.
