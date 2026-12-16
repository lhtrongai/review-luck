"""Load public ICLR scores and decisions, and fit the score-to-decision rule."""
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "raw" / "berenslab" / "iclr25v2.parquet"
RESULTS = ROOT / "results"
YEARS = list(range(2017, 2026))


def load():
    """One row per paper with at least one score. Author columns are never read."""
    d = pd.read_parquet(SOURCE, columns=["year", "decision", "scores"])
    d["scores"] = [np.asarray(s, dtype=float) for s in d["scores"]]
    d["n"] = d["scores"].map(len)
    d = d[d["n"] > 0].reset_index(drop=True)
    d["withdrawn"] = d["decision"].eq("Withdrawn")
    # Workshop invitations and scored desk rejections count as not accepted.
    d["accepted"] = d["decision"].str.startswith("Accept")
    d["mean"] = d["scores"].map(np.mean)
    d["sd"] = [s.std(ddof=1) if len(s) > 1 else 0.0 for s in d["scores"]]
    return d


def design(mean, sd, year):
    """Columns: mean score, score standard deviation, one indicator per year."""
    year = np.broadcast_to(year, np.shape(mean))
    return np.column_stack([mean, sd] + [(year == y).astype(float) for y in YEARS])


def fit_rule(decided):
    """Pooled logistic regression. Returns slope of mean, slope of sd, intercept per year."""
    X = design(decided["mean"].to_numpy(), decided["sd"].to_numpy(), decided["year"].to_numpy())
    m = LogisticRegression(max_iter=2000).fit(X, decided["accepted"].to_numpy())
    c = m.coef_[0]
    return c[0], c[1], {y: m.intercept_[0] + c[2 + i] for i, y in enumerate(YEARS)}


def accept(mean, sd, rule, year):
    b_mean, b_sd, alpha = rule
    return alpha[year] + b_mean * mean + b_sd * sd >= 0
