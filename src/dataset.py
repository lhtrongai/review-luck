"""Load the collected ICLR 2017-2027 papers with their official scores and decisions.

A paper is decided when a committee accepted or rejected it, also if the authors withdrew it after
the decision. Desk rejections are not decisions on scores and are not counted as decided.
Comments by the public that carried a score in 2017 are not reviews and are not in the scores.

Run as a script, this file writes SHARED: year, status and scores of every paper with a score, in
the order of load(), without paper, author or group. The tests on made-up data need nothing else.
"""
from pathlib import Path

import numpy as np
import pandas as pd

PAPERS = "data/interim/papers.parquet"
REVIEWS = "data/interim/reviews.parquet"
SHARED = Path("shared/iclr_scores_2017_2026.csv")  # year, status and scores only


def load():
    """One row per paper with at least one score. No author information is read."""
    p = pd.read_parquet(PAPERS, columns=["paper_id", "year", "status", "decision_raw"])
    r = pd.read_parquet(REVIEWS, columns=["paper_id", "rating"]).dropna(subset=["rating"])
    p["scores"] = p["paper_id"].map(r.groupby("paper_id")["rating"].agg(lambda s: s.to_numpy(float)))
    p = p[p["scores"].notna()].reset_index(drop=True)
    p["n"] = p["scores"].map(len)
    text = p["decision_raw"].fillna("")
    late = p["status"].eq("withdrawn") & text.str.startswith(("Accept", "Reject"))
    p["accepted"] = p["status"].str.startswith("accepted") | (late & text.str.startswith("Accept"))
    p["decided"] = p["accepted"] | p["status"].eq("rejected") | late
    p["withdrawn_after_decision"] = late
    p["withdrawn"] = p["status"].eq("withdrawn") & ~late
    return add_moments(p)


def add_moments(p):
    p["mean"] = p["scores"].map(np.mean)
    p["sd"] = [s.std(ddof=1) if len(s) > 1 else 0.0 for s in p["scores"]]
    return p


def load_shared():
    """The columns of load() that SHARED can give."""
    p = pd.read_csv(SHARED)
    p["scores"] = [np.array(s.split(";"), float) for s in p["scores"]]
    p["n"] = p["scores"].map(len)
    p["withdrawn_after_decision"] = p["status"].isin(["accepted, then withdrawn", "rejected, then withdrawn"])
    p["accepted"] = p["status"].str.startswith("accepted")
    p["decided"] = p["accepted"] | p["status"].str.startswith("rejected")
    p["withdrawn"] = p["status"].eq("withdrawn")
    return add_moments(p)


def main():
    p = load()
    p = p[p["year"] <= 2026].reset_index(drop=True)
    decision = np.where(p["accepted"], "accepted", "rejected")
    status = np.where(p["withdrawn_after_decision"], np.char.add(decision, ", then withdrawn"),
                      np.where(p["decided"], decision, p["status"]))
    SHARED.parent.mkdir(exist_ok=True)
    pd.DataFrame(dict(year=p["year"], status=status, scores=[";".join(f"{x:g}" for x in s) for s in p["scores"]])
                 ).to_csv(SHARED, index=False, lineterminator="\n")
    q = load_shared()
    for c in ["year", "n", "accepted", "decided", "withdrawn", "withdrawn_after_decision", "mean", "sd"]:
        assert (p[c].to_numpy() == q[c].to_numpy()).all(), c
    print(pd.crosstab(q["year"], q["status"]).to_string())


if __name__ == "__main__":
    main()
