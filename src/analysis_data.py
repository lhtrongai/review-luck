"""Papers with covariates and group labels for the analysis.

random_labels(): labels drawn at random with the real yearly sizes, so every true gap is zero.
real_papers():   the real labels. It stops unless the registration has been posted and its address
                 is saved in docs/osf-registration.txt.
"""
from pathlib import Path

import numpy as np
import pandas as pd

import dataset
from prestige import AI_TOP25, paper_prestige

MAIN = [2021, 2022, 2023, 2024, 2025]
REGISTRATION = Path("docs/osf-registration.txt")
ARXIV = Path("data/interim/paper_arxiv.parquet")
CLOUD = Path("cloud/papers.parquet")  # the same papers without IDs or names, for runs in the cloud


def covariates(d):
    """Primary area, number of authors, prestige, preprint and last author. The category "none"
    means that a year has no such record."""
    p = pd.read_parquet(dataset.PAPERS, columns=["paper_id", "primary_area", "n_authors"])
    a = pd.read_parquet("data/interim/author_links.parquet",
                        columns=["paper_id", "author_position", "canonical_profile_id", "author_name"])
    a = a.sort_values("author_position").groupby("paper_id").tail(1)
    a["last_author"] = a["canonical_profile_id"].fillna(a["author_name"])
    d = d.merge(p, on="paper_id").merge(a[["paper_id", "last_author"]], on="paper_id", how="left").join(
        paper_prestige(), on="paper_id").join(paper_prestige(AI_TOP25).rename("prestige_ai"), on="paper_id")
    d["last_author"] = d["last_author"].fillna(d["paper_id"])
    d["primary_area"] = d["primary_area"].replace("", np.nan).fillna("none")
    d["prestige"] = d["prestige"].fillna("unknown")
    d["prestige_ai"] = d["prestige_ai"].fillna("unknown")
    d["authors"] = pd.cut(d["n_authors"], [-1, 2, 4, 6, 10**4], labels=["1-2", "3-4", "5-6", "7 or more"]).astype(str)
    d["desk_rejected"] = d["status"].eq("desk_rejected")
    d["preprint"] = preprint(d["paper_id"])
    return d


def preprint(paper_id):
    """Whether the first arXiv version is dated before the day of the paper's first official review."""
    if not ARXIV.exists():
        return "none"
    created = pd.read_parquet(ARXIV).set_index("paper_id")["created"]
    review = pd.read_parquet("data/interim/paper_signals.parquet").set_index("paper_id")["first_review"]
    created = pd.to_datetime(paper_id.map(created), utc=True)
    return np.where(created < paper_id.map(review).dt.floor("D"), "yes", "no")


def random_labels(seed=20261217):
    d = covariates(dataset.load())
    d = d[d["year"] <= 2026].reset_index(drop=True)
    rng = np.random.default_rng(seed)
    main = pd.read_csv("results/group_sizes.csv")
    sizes = [main.melt("year", ["experienced", "first_time", "unknown"], "value", "papers").assign(definition="label")]
    other = pd.read_csv("results/other_definition_sizes.csv").melt(["definition", "value"], var_name="year",
                                                                   value_name="papers")
    sizes.append(other[other["definition"] != "group"].assign(year=lambda t: t["year"].astype(int)))
    for (column, y), x in pd.concat(sizes).groupby(["definition", "year"]):
        i = d["year"] == y
        d.loc[i, column] = rng.choice(x["value"], i.sum(), p=x["papers"] / x["papers"].sum())
    d["group"] = (d["label"] == "first_time").astype(int)
    return d.rename(columns={"group_registered": "label_registered", "group_names_only": "label_names_only"})


def registered():
    """The registration file must exist and hold the OSF address."""
    if not REGISTRATION.exists() or "osf.io/" not in REGISTRATION.read_text(encoding="utf-8"):
        raise SystemExit(f"The registration is not posted yet ({REGISTRATION} is missing or has no address).")


def real_papers(cloud=True):
    """cloud=False reads the original data even where the cloud copy exists (to write that copy)."""
    registered()
    if cloud and CLOUD.exists():
        d = pd.read_parquet(CLOUD)
        for c in ("scores", "confident_scores"):
            d[c] = d[c].map(lambda x: np.asarray(x, float))
        return d
    if not ARXIV.exists():
        raise SystemExit(f"{ARXIV} is missing.")
    g = pd.read_parquet("data/processed/paper_groups.parquet").rename(
        columns={"group": "label", "group_registered": "label_registered", "group_names_only": "label_names_only"}).drop(columns="year")
    d = covariates(dataset.load())
    d = d[d["year"] <= 2026].merge(g, on="paper_id")
    d["group"] = (d["label"] == "first_time").astype(int)
    return d


def losses():
    """Real papers of each group and year at every step before the analysis. Same guard. Papers
    withdrawn after the decision are decided papers and are counted apart from those withdrawn
    before it. The groups "unknown" and "authors_hidden" are the papers lost because the history
    of an author is not known."""
    registered()
    p = pd.read_parquet(dataset.PAPERS, columns=["paper_id", "year", "status", "decision_raw"])
    g = pd.read_parquet("data/processed/paper_groups.parquet")[["paper_id", "group"]]
    d = dataset.load()[["paper_id", "n", "decided"]]
    p = p[p["year"] <= 2026].merge(g, on="paper_id").merge(d, on="paper_id", how="left")
    p["decided"] = p["decided"].eq(True)
    late = p["status"].eq("withdrawn") & p["decision_raw"].fillna("").str.startswith(("Accept", "Reject"))
    p["withdrawn_before"], p["withdrawn_after"] = p["status"].eq("withdrawn") & ~late, late
    return p.groupby(["year", "group"]).agg(
        submitted=("paper_id", "size"), desk_rejected=("status", lambda s: s.eq("desk_rejected").sum()),
        withdrawn_before_decision=("withdrawn_before", "sum"), withdrawn_after_decision=("withdrawn_after", "sum"),
        decided_with_scores=("decided", "sum"),
        at_least_4_scores=("n", lambda n: (n[p.loc[n.index, "decided"]] >= 4).sum())).reset_index()


def arxiv_match_rate():
    """Share of submissions of each year with an arXiv version, and with one dated before the first
    review. All papers together, no group."""
    p = pd.read_parquet(dataset.PAPERS, columns=["paper_id", "year"])
    p = p[p["year"] <= 2026]
    a = pd.read_parquet(ARXIV)
    p["matched"] = p["paper_id"].isin(a.loc[a["arxiv_id"].notna(), "paper_id"])
    p["before_review"] = preprint(p["paper_id"]) == "yes"
    return p.groupby("year")[["matched", "before_review"]].mean().round(4).reset_index()


def control_sizes():
    """Number of decided papers per year, group and level of each control. No score or decision is
    split by group. Used to make the made-up data of synthetic_check.controls_test."""
    g = pd.read_parquet("data/processed/paper_groups.parquet")[["paper_id", "group"]]
    d = covariates(dataset.load()).merge(g, on="paper_id")
    d = d[d["decided"] & d["year"].isin(MAIN) & d["group"].isin(["first_time", "experienced"])]
    t = pd.concat([d.groupby(["year", "group", c]).size().rename("papers").reset_index().rename(columns={c: "level"})
                   .assign(control=c) for c in ["prestige", "preprint", "primary_area"]])
    t[["control", "year", "group", "level", "papers"]].to_csv("results/control_sizes.csv", index=False)
    return t


if __name__ == "__main__":
    t = control_sizes()
    t = t[t["control"] != "primary_area"]
    print(t.pivot_table(index=["control", "level"], columns=["group", "year"], values="papers", aggfunc="sum").to_string())
