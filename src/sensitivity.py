"""Sensitivity analyses of the headline gap (split-half, 2021-2025), section 6 of the registration.

Every analysis changes one thing and then runs the same estimator. flip_gap() takes one row per
paper with columns year, scores, group, accepted, decided, and the columns named in `extra`.

Real group labels are loaded only by real_papers(), which stops unless the registration has been
posted and its address saved in docs/osf-registration.txt. Run without arguments, this file uses
random labels.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import dataset
from flip_analysis import all_splits, logistic, pool, score_bands, shapley, summarise, table
from matched_scores import matched_gap

MAIN = [2021, 2022, 2023, 2024, 2025]
REGISTRATION = Path("docs/osf-registration.txt")


def dummies(d, columns):
    """Indicator columns, without the most frequent level of each variable."""
    out = []
    for c in columns:
        v = d[c].astype(str)
        for level in v.value_counts().index[1:]:
            out.append((v == level).to_numpy(float))
    return np.column_stack(out) if out else np.zeros((len(d), 0))


class Year:
    """One year: the papers with at least 4 scores, their splits, and the pieces of the rule."""

    def __init__(self, d, extra=(), balance=None):
        self.d = d = summarise(d)
        self.decided = d["decided"].to_numpy(bool)
        self.group_all = d["group"].to_numpy(float)
        self.base = d[["mean", "sd"]].to_numpy(float)
        self.extra = dummies(d, extra)
        self.y = d["accepted"].to_numpy(float)
        self.enough = (d["n"] >= 4).to_numpy()
        p = d[self.enough].reset_index(drop=True)
        self.group = p["group"].to_numpy(int)
        self.band = score_bands(p["mean"].to_numpy(), self.group)
        self.s = all_splits(p)
        self.paper = self.s[:, 0].astype(int)
        self.mix = pd.factorize(p[balance])[0] if balance else None

    def rule_rows(self, with_group):
        g = self.group_all * with_group
        return np.column_stack([np.ones(len(self.d)), self.base, g, self.extra])[self.decided]

    def gap(self, b, w):
        """b: intercept, mean, sd, group, extra columns."""
        s, v = self.s, w[self.enough]
        shift = (b[0] + self.extra[self.enough] @ b[4:])[self.paper]
        z1, z2 = (shift + b[1] * s[:, i] + b[2] * s[:, i + 1] for i in (1, 3))
        bands = self.band.max() + 1
        share, flip = {}, {}
        for r in (0, 1):
            differ = (z1 + r * b[3] >= 0) != (z2 + r * b[3] >= 0)
            flip[r] = np.bincount(self.paper, differ * s[:, 5], len(v))
        rate = {}
        for g in (0, 1):
            sel = np.where(self.group == g, v, 0.0)
            if g == 0 and self.mix is not None:  # give group 0 the mix of group 1
                old, new = (np.bincount(self.mix, np.where(self.group == k, v, 0.0)) for k in (0, 1))
                sel = sel * np.divide(new, old, out=np.zeros(len(old)), where=old > 0)[self.mix]
            count = np.bincount(self.band, sel, bands)
            share[g] = count / count.sum()
            for r in (0, 1):
                rate[g, r] = np.divide(np.bincount(self.band, sel * flip[r], bands), count,
                                       out=np.zeros(bands), where=count > 0)
        value = {(a, c, r): (share[a] * rate[c, r]).sum() for a in (0, 1) for c in (0, 1) for r in (0, 1)}
        return shapley(value), v.sum()


def flip_gap(papers, years=MAIN, extra=(), with_group=True, pooled_rule=False, cluster=None, balance=None,
             boot=2000, seed=0):
    """Gap, its three parts and intervals, per year and pooled.

    pooled_rule: one rule for all years with one intercept per year (the rule of Huang 2026).
    cluster:     column whose values are drawn in the bootstrap instead of papers.
    balance:     column whose mix in group 0 is weighted to that of group 1 within each year. The
                 decision rule is fitted without these weights.
    """
    parts = {y: Year(papers[papers["year"] == y], extra, balance) for y in years}
    X = {y: m.rule_rows(with_group) for y, m in parts.items()}
    Y = {y: m.y[m.decided] for y, m in parts.items()}
    if pooled_rule:
        if extra:
            raise ValueError("the pooled rule takes no extra columns")
        which = np.concatenate([np.full(len(X[y]), i) for i, y in enumerate(years)])
        XP = np.column_stack([np.eye(len(years))[which], np.concatenate([X[y][:, 1:] for y in years])])
        YP = np.concatenate([Y[y] for y in years])
    start = {}

    def rules(w):
        if pooled_rule:
            b = logistic(XP, YP, np.concatenate([w[y][parts[y].decided] for y in years]), ridge=1e-3,
                         start=start.get("pooled"))
            start.setdefault("pooled", b)
            return {y: np.concatenate([[b[i]], b[len(years):]]) for i, y in enumerate(years)}
        out = {}
        for y in years:
            out[y] = logistic(X[y], Y[y], w[y][parts[y].decided], ridge=1e-3, start=start.get(y))
            start.setdefault(y, out[y])
        return out

    def estimate(w):
        b = rules(w)
        one = {y: parts[y].gap(b[y], w[y]) for y in years}
        return {y: e for y, (e, _) in one.items()} | {"pooled": pool(list(one.values()))}

    rng = np.random.default_rng(seed)
    if cluster:
        code = pd.factorize(np.concatenate([m.d[cluster].to_numpy() for m in parts.values()]))[0]
        ends = np.cumsum([len(m.d) for m in parts.values()])[:-1]

    def draw():
        if cluster:
            k = code.max() + 1
            return dict(zip(years, np.split(np.bincount(rng.integers(0, k, k), minlength=k)[code].astype(float), ends)))
        return {y: np.bincount(rng.integers(0, len(m.d), len(m.d)), minlength=len(m.d)).astype(float)
                for y, m in parts.items()}

    point = estimate({y: np.ones(len(m.d)) for y, m in parts.items()})
    draws = {y: [] for y in [*years, "pooled"]}
    for _ in range(boot):
        for y, e in estimate(draw()).items():
            draws[y].append(e)
    return table(point, draws)


DEFINITIONS = {  # column of paper_groups.parquet, value of group 1, value of group 0, years
    "first author new": ("first_author", "first_time", "experienced", MAIN),
    "no earlier paper against 10 or more": ("earlier_papers", "0", "10+", MAIN),
    "1-2 earlier papers against 10 or more": ("earlier_papers", "1-2", "10+", MAIN),
    "3-9 earlier papers against 10 or more": ("earlier_papers", "3-9", "10+", MAIN),
    "all authors students": ("all_students", "yes", "no", MAIN),
    "no earlier ICLR submission, 2022-2025": ("no_earlier_submission", "yes", "no", MAIN[1:]),
    "last NeurIPS not counted": ("without_last_neurips", "first_time", "experienced", MAIN),
}


def random_labels(seed=20261217):
    """All papers with the covariates, and labels drawn at random with the real yearly sizes."""
    d = covariates(dataset.load())
    d = d[d["year"].isin(MAIN)].reset_index(drop=True)
    sizes = pd.read_csv("results/other_definition_sizes.csv").melt(["definition", "value"], var_name="year", value_name="papers")
    rng = np.random.default_rng(seed)
    for name, t in sizes.groupby("definition"):
        column = "label" if name == "group" else name
        for y, x in t[t["year"].astype(int).isin(MAIN)].groupby("year"):
            i = d["year"] == int(y)
            d.loc[i, column] = rng.choice(x["value"], i.sum(), p=x["papers"] / x["papers"].sum())
    d["group"] = (d["label"] == "first_time").astype(int)
    return d


def real_papers():
    if not REGISTRATION.exists():
        raise SystemExit("The registration is not posted yet (docs/osf-registration.txt is missing).")
    g = pd.read_parquet("data/processed/paper_groups.parquet").rename(columns={"group": "label"}).drop(columns="year")
    d = covariates(dataset.load())
    d = d[d["year"].isin(MAIN)].merge(g, on="paper_id")
    d["group"] = (d["label"] == "first_time").astype(int)
    return d


def covariates(d):
    """Primary area, prestige and last author. No score or decision is used."""
    from prestige import paper_prestige
    p = pd.read_parquet(dataset.PAPERS, columns=["paper_id", "primary_area", "status"])
    a = pd.read_parquet("data/interim/author_links.parquet",
                        columns=["paper_id", "author_position", "canonical_profile_id", "author_name"])
    a = a.sort_values("author_position").groupby("paper_id").tail(1)
    a["last_author"] = a["canonical_profile_id"].fillna(a["author_name"])
    d = d.merge(p[["paper_id", "primary_area"]], on="paper_id").merge(
        a[["paper_id", "last_author"]], on="paper_id", how="left").join(paper_prestige(), on="paper_id")
    d["last_author"] = d["last_author"].fillna(d["paper_id"])
    d["primary_area"] = d["primary_area"].replace("", np.nan).fillna("none")
    d["desk_rejected"] = d["status"].eq("desk_rejected")
    d["prestige"] = d["prestige"].fillna("unknown")
    return d


def confident_scores(d):
    """Scores of reviews with confidence 3 or higher."""
    r = pd.read_parquet(dataset.REVIEWS, columns=["paper_id", "rating", "confidence"]).dropna()
    s = r[r["confidence"] >= 3].groupby("paper_id")["rating"].agg(lambda x: x.to_numpy(float))
    out = d.assign(scores=d["paper_id"].map(s))
    return out[out["scores"].notna()]


def run(d, boot=2000, label_error=.02):
    """d: all papers with scores in 2021-2025, with label = first_time, experienced or unknown."""
    known = d[d["label"] != "unknown"]
    main = known[known["decided"]]
    area_years = [2023, 2024, 2025]
    rng = np.random.default_rng(1)
    out = []

    def add(name, papers, **kw):
        t = flip_gap(papers, boot=boot, **kw)
        t = t[(t["year"] == "pooled") & t["quantity"].isin(["gap", "position", "spread", "chair"])]
        n = papers[papers["year"].isin(kw.get("years", MAIN)) & (papers["scores"].map(len) >= 4)]["group"]
        out.append(t.assign(analysis=name, first_time=int(n.sum()), experienced=int((n == 0).sum())))
        print(name, flush=True)

    add("main analysis", main)
    add("one rule for all years", main, pooled_rule=True)
    add("rule without the group", main, with_group=False)
    add("rule with primary area, 2023-2025", main, years=area_years, extra=("primary_area",))
    add("rule with prestige", main[main["prestige"] != "unknown"], extra=("prestige",))
    decided = d[d["decided"]]
    for name, (column, one, zero, years) in DEFINITIONS.items():
        x = decided[decided[column].isin([one, zero])]
        add(f"definition: {name}", x.assign(group=(x[column] == one).astype(int)), years=years)
    for value, name in ((1, "first-time"), (0, "experienced")):
        add(f"unknown papers counted as {name}",
            decided.assign(group=np.where(decided["label"] == "unknown", value, decided["group"])))
    add("withdrawn after the decision left out", main[~main["withdrawn_after_decision"]])
    add("desk rejections with scores counted as rejected",
        known[known["decided"] | known["desk_rejected"]].assign(decided=True))
    add("withdrawn papers with scores added", known[~known["desk_rejected"]])
    add("reviews with confidence 1 or 2 removed", confident_scores(main))
    for k in ["top25", "industry", "other"]:
        add(f"within prestige: {k}", main[main["prestige"] == k])
    add("same mix of primary areas, 2023-2025", main, years=area_years, balance="primary_area")
    add("exactly 4 reviews", main[main["scores"].map(len) == 4])
    add("5 or more reviews", main[main["scores"].map(len) >= 5])
    add("bootstrap over last authors", main, cluster="last_author")
    for y in MAIN:
        add(f"without {y}", main, years=[z for z in MAIN if z != y])
    flip = rng.random(len(main)) < label_error
    add("labels changed at random", main.assign(group=np.where(flip, 1 - main["group"], main["group"])))
    t = pd.concat(out).drop(columns="year")

    # H3 with the same choices
    rows = []
    h3 = {"without controls": (main, ()), "with prestige": (main[main["prestige"] != "unknown"], ("prestige",)),
          "with prestige and area, 2023-2025": (main[main["year"].isin(area_years) & (main["prestige"] != "unknown")],
                                                 ("prestige", "primary_area")),
          "withdrawn papers counted as rejected": (known[~known["desk_rejected"]], ())}
    for name, (papers, controls) in h3.items():
        est, low, high = matched_gap(papers, controls, boot=boot)
        rows.append(dict(analysis="H3 " + name, quantity="acceptance", estimate=est, low=low, high=high))
        print(rows[-1]["analysis"], flush=True)
    return pd.concat([t, pd.DataFrame(rows)], ignore_index=True)


if __name__ == "__main__":
    boot = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    t = run(random_labels(), boot)
    print(t[t["quantity"].isin(["gap", "acceptance"])].round(4).to_string(index=False))
