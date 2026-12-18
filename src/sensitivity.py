"""Sensitivity analyses of the headline gap (split-half, 2021-2025), section 6 of the registration.

Every analysis changes one thing and then runs the same estimator. flip_gap() takes one row per
paper with columns year, scores, group, accepted, decided, and the columns named in `extra`.

levels() gives the flip probability of each group at every level of a feature (H4).
Labels are random unless the first argument is "real" (see analysis_data.py).

Changes after registration (docs/changes-after-registration.md): an analysis of a subset of papers
(exactly 4 or 5 or more reviews) keeps the decision rule fitted to all decided papers; the rule with
prestige keeps papers of unknown prestige as a level of its own; the other definitions are also run
with one rule for both groups; papers with hidden authors are left out when unknown papers are
assigned to a group; every H3 result keeps the controls of the main H3 that it does not change and
carries its noise-only gap; analyses that are not in section 6 are marked in the column "planned".
"""
import sys

import numpy as np
import pandas as pd

import dataset
from analysis_data import MAIN, random_labels, real_papers
from flip_analysis import MIN_CELL, all_splits, dummies, logistic, pool, score_bands, shapley, summarise, table
from matched_scores import matched_gap, noise_only_gap, score_models

CONTROLS = ("prestige", "preprint", "primary_area")  # the controls of the main H3


class Year:
    """One year: the papers with at least 4 scores, their splits, and the pieces of the rule."""

    def __init__(self, d, extra=(), balance=None, only=None):
        self.d = d = summarise(d)
        self.decided = d["decided"].to_numpy(bool)
        self.group_all = d["group"].to_numpy(float)
        self.base = d[["mean", "sd"]].to_numpy(float)
        self.extra = dummies(d, extra)
        self.y = d["accepted"].to_numpy(float)
        self.enough = (d["n"] >= 4).to_numpy() & (d[only].to_numpy(bool) if only else True)
        p = d[self.enough].reset_index(drop=True)
        self.group = p["group"].to_numpy(int)
        self.band = score_bands(p["mean"].to_numpy(), self.group)
        self.s = all_splits(p)
        self.paper = self.s[:, 0].astype(int)
        self.mix = pd.factorize(p[balance])[0] if balance else None

    def rule_rows(self, with_group):
        g = self.group_all * with_group
        return np.column_stack([np.ones(len(self.d)), self.base, g, self.extra])[self.decided]

    def flips(self, b):
        """Flip rate of every paper under the rule of group 0 and of group 1."""
        s = self.s
        shift = (b[0] + self.extra[self.enough] @ b[4:])[self.paper]
        z1, z2 = (shift + b[1] * s[:, i] + b[2] * s[:, i + 1] for i in (1, 3))
        flip = {}
        for r in (0, 1):
            differ = (z1 + r * b[3] >= 0) != (z2 + r * b[3] >= 0)
            flip[r] = np.bincount(self.paper, differ * s[:, 5], len(self.group))
        return flip

    def gap(self, b, w):
        """b: intercept, mean, sd, group, extra columns."""
        v, flip = w[self.enough], self.flips(b)
        bands = self.band.max() + 1
        share, rate = {}, {}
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
             only=None, boot=2000, seed=0):
    """Gap, its three parts and intervals, per year and pooled.

    pooled_rule: one rule for all years with one intercept per year (the rule of Huang 2026).
    cluster:     column whose values are drawn in the bootstrap instead of papers.
    balance:     column whose mix in group 0 is weighted to that of group 1 within each year. The
                 decision rule is fitted without these weights.
    only:        boolean column; flips are counted only for these papers, the rule uses all.
    """
    parts = {y: Year(papers[papers["year"] == y], extra, balance, only) for y in years}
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


def levels(papers, features, years=MAIN, boot=2000, seed=0):
    """Flip probability by group and level of each feature, over all papers of the years. Levels with
    fewer than MIN_CELL papers in either group are left out."""
    parts = [Year(papers[papers["year"] == y]) for y in years]
    table_ = pd.concat([m.d[m.enough] for m in parts], ignore_index=True)
    keys = []
    for f in features:
        v = table_[f].astype(str)
        keys += [(f, level, g, ((v == level) & (table_["group"] == g)).to_numpy())
                 for level in sorted(v.unique()) if level != "none" for g in (1, 0)]
    enough = pd.Series({(f, level, g): i.sum() for f, level, g, i in keys}).groupby(level=[0, 1]).min() >= MIN_CELL
    keys = [k for k in keys if enough[k[:2]]]
    start = [logistic(m.rule_rows(True), m.y[m.decided], ridge=1e-3) for m in parts]

    def estimate(weights):
        flip = []
        for m, w, b in zip(parts, weights, start):
            f = m.flips(logistic(m.rule_rows(True), m.y[m.decided], w[m.decided], ridge=1e-3, start=b))
            flip.append(np.where(m.group == 1, f[1], f[0]))
        flip, w = np.concatenate(flip), np.concatenate([w[m.enough] for m, w in zip(parts, weights)])
        return [(w[i] @ flip[i]) / max(w[i].sum(), 1e-9) for *_, i in keys]

    rng = np.random.default_rng(seed)
    sims = [estimate([np.bincount(rng.integers(0, len(m.d), len(m.d)), minlength=len(m.d)).astype(float) for m in parts])
            for _ in range(boot)]
    low, high = np.percentile(sims, [2.5, 97.5], axis=0)
    out = pd.DataFrame([k[:3] + (int(k[3].sum()),) for k in keys], columns=["feature", "level", "group", "papers"])
    return out.assign(flip=estimate([np.ones(len(m.d)) for m in parts]), low=low, high=high)


def confident_scores(d):
    """Scores of reviews with confidence 3 or higher."""
    if "confident_scores" in d:
        out = d.assign(scores=d["confident_scores"])
        return out[out["scores"].map(len) > 0]
    r = pd.read_parquet(dataset.REVIEWS, columns=["paper_id", "rating", "confidence"]).dropna()
    s = r[r["confidence"] >= 3].groupby("paper_id")["rating"].agg(lambda x: x.to_numpy(float))
    out = d.assign(scores=d["paper_id"].map(s))
    return out[out["scores"].notna()]


def relabel(d, column):
    """The papers with the group of another label column."""
    x = d[d[column].isin(["first_time", "experienced"]) & ~d["desk_rejected"]]
    return x.assign(label=x[column], group=(x[column] == "first_time").astype(int))


def run(d, boot=2000, label_error=.02):
    """d: all papers with scores in 2021-2025, with label = first_time, experienced or unknown."""
    d = d[d["year"].isin(MAIN)]
    known = d[d["label"].isin(["first_time", "experienced"])]
    main = known[known["decided"]]
    area_years = [2023, 2024, 2025]
    rng = np.random.default_rng(1)
    out = []

    def add(name, papers, planned="registered", **kw):
        t = flip_gap(papers, boot=boot, **kw)
        t = t[(t["year"] == "pooled") & t["quantity"].isin(["gap", "position", "spread", "chair"])]
        n = papers[papers["year"].isin(kw.get("years", MAIN)) & (papers["scores"].map(len) >= 4)]
        n = n[n[kw["only"]]]["group"] if kw.get("only") else n["group"]
        out.append(t.assign(analysis=name, planned=planned, first_time=int(n.sum()), experienced=int((n == 0).sum())))
        print(name, flush=True)

    add("main analysis", main)
    add("one rule for all years", main, pooled_rule=True)
    add("rule with primary area, 2023-2025", main, years=area_years, extra=("primary_area",))
    add("rule with prestige", main, extra=("prestige",))
    decided = d[d["decided"]]
    for name, (column, one, zero, years) in DEFINITIONS.items():
        x = decided[decided[column].isin([one, zero])]
        x = x.assign(group=(x[column] == one).astype(int))
        add(f"definition: {name}", x, years=years)
        add(f"definition: {name}, one rule for both groups", x, "added after code review", years=years, with_group=False)
    for column, name in (("label_registered", "labels of the registered code"),
                         ("label_names_only", "labels without DBLP pages named on profiles")):
        x = relabel(d, column)
        x = x[x["decided"]]
        add(name, x, "added after code review")
        add(f"{name}, one rule for both groups", x, "added after code review", with_group=False)
    named = decided[decided["label"].isin(["first_time", "experienced", "unknown"])]
    for value, name in ((1, "first-time"), (0, "experienced")):
        add(f"unknown papers counted as {name}",
            named.assign(group=np.where(named["label"] == "unknown", value, named["group"])))
    add("withdrawn after the decision left out", main[~main["withdrawn_after_decision"]])
    add("desk rejections with scores counted as rejected",
        known[known["decided"] | known["desk_rejected"]].assign(decided=True))
    add("withdrawn papers with scores added", known[~known["desk_rejected"]])
    add("reviews with confidence 1 or 2 removed", confident_scores(main))
    for k in ["top25", "industry", "other"]:
        add(f"within prestige: {k}", main[main["prestige"] == k])
    add("same mix of primary areas, 2023-2025", main, years=area_years, balance="primary_area")
    add("exactly 4 reviews", main.assign(subset=main["scores"].map(len) == 4), only="subset")
    add("5 or more reviews", main.assign(subset=main["scores"].map(len) >= 5), only="subset")
    add("bootstrap over last authors", main, cluster="last_author")
    for y in MAIN:
        add(f"without {y}", main, years=[z for z in MAIN if z != y])
    flip = rng.random(len(main)) < label_error
    add("labels changed at random", main.assign(group=np.where(flip, 1 - main["group"], main["group"])))
    t = pd.concat(out).drop(columns="year")

    # H3 with the same choices; each keeps the controls of the main H3 that it does not change
    rows = []
    ranked = main[main["prestige"] != "unknown"]
    rest = ("preprint", "primary_area")
    with_withdrawn = known[~known["desk_rejected"] & (known["prestige"] != "unknown")]
    registered_labels = relabel(d, "label_registered")
    h3 = {"main": (ranked, CONTROLS, "registered"),
          "with AI ranking instead of prestige": (ranked, ("prestige_ai", *rest), "registered"),
          **{f"within prestige: {k}": (main[main["prestige"] == k], rest, "registered") for k in ["top25", "industry", "other"]},
          "withdrawn papers counted as rejected": (with_withdrawn, CONTROLS, "registered"),
          "labels of the registered code": (registered_labels[registered_labels["decided"] & (registered_labels["prestige"] != "unknown")],
                                            CONTROLS, "added after code review"),
          "with prestige only": (ranked, ("prestige",), "exploratory"),
          "with preprint only": (main, ("preprint",), "exploratory"),
          "with area only, 2023-2025": (main[main["year"].isin(area_years)], ("primary_area",), "exploratory")}
    models = score_models(known[~known["desk_rejected"]])
    model_registered = score_models(registered_labels)
    for name, (papers, controls, planned) in h3.items():
        est, low, high, se = matched_gap(papers, controls, boot=boot)
        noise = noise_only_gap(papers, model_registered if name.startswith("labels") else models, controls)
        rows.append(dict(analysis="H3 " + name, planned=planned, quantity="acceptance", estimate=est, low=low,
                         high=high, se=se, noise_only=noise, first_time=int(papers["group"].sum()),
                         experienced=int((papers["group"] == 0).sum())))
        print(rows[-1]["analysis"], flush=True)
    return pd.concat([t, pd.DataFrame(rows)], ignore_index=True)


if __name__ == "__main__":
    real = sys.argv[1:2] == ["real"]
    boot = [int(x) for x in sys.argv[1:] if x.isdigit()]
    t = run(real_papers() if real else random_labels(), *boot)
    if real:
        t.round(5).to_csv("results/sensitivity.csv", index=False)
    print(t[t["quantity"].isin(["gap", "acceptance"])].round(4).to_string(index=False))
