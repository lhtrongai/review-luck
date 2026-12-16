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
