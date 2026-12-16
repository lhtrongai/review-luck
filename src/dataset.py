"""Load the collected ICLR 2017-2027 papers with their official scores and decisions.

A paper is decided when a committee accepted or rejected it, also if the authors withdrew it after
the decision. Desk rejections are not decisions on scores and are not counted as decided.
Comments by the public that carried a score in 2017 are not reviews and are not in the scores.
"""
import numpy as np
import pandas as pd

PAPERS = "data/interim/papers.parquet"
REVIEWS = "data/interim/reviews.parquet"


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
    p["mean"] = p["scores"].map(np.mean)
    p["sd"] = [s.std(ddof=1) if len(s) > 1 else 0.0 for s in p["scores"]]
    return p
