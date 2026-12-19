"""Checks asked for by the blind review of the manuscript (19 December 2026), the light part. All
exploratory or descriptive; none changes a registered test. Listed in
docs/changes-after-registration.md, item 4. Outputs in results/revision/.

python src/revision_checks.py [boot]

  agreement   chance-corrected agreement of the two pairs (Cohen's kappa) by group and year, and
              the gap split into a base-rate part and an agreement part
  rule        the yearly score-to-decision rule: coefficients, accuracy and calibration against the
              actual decisions (in sample and cross-fitted), the cut for a pair, every pair of
              scores with its classification, and the gap when the cut is moved, when the rule
              uses the mean only, and when the rule is fitted on half-panels
  bands       the merged bands of each year and of every subset run in the sensitivity table, and
              the three-part split with finer cells (common support only)
  standardise the gap with experienced papers weighted to the team size, affiliation and primary
              area of first-time papers, alone and jointly
  features    the H4 levels shared by the main run and the first run, with the interval to show
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from analysis_data import MAIN, real_papers
from flip_analysis import MIN_CELL, all_splits, dummies, logistic, pool, score_bands, shapley, summarise, table
from sensitivity import DEFINITIONS

OUT = Path("results/revision")


class Panel:
    """One year: the decided papers (for the rule) and the splits of those with at least 4 scores."""

    def __init__(self, decided):
        d = summarise(decided)
        self.d = d
        self.X = np.column_stack([np.ones(len(d)), d["mean"], d["sd"], d["group"]]).astype(float)
        self.y = d["accepted"].to_numpy(float)
        self.enough = (d["n"] >= 4).to_numpy()
        p = d[self.enough].reset_index(drop=True)
        self.p, self.size = p, len(p)
        self.group = p["group"].to_numpy(int)
        self.s = all_splits(p)
        self.paper = self.s[:, 0].astype(int)
        mean = p["mean"].to_numpy()
        self.cells = {
            "registered bands": score_bands(mean, self.group),
            "half points": pd.factorize(np.floor(mean * 2))[0],
            "quarter points": pd.factorize(np.floor(mean * 4))[0],
            "same mean and number of reviews": pd.factorize(pd.Series(list(zip(np.round(mean, 6), p["n"]))))[0],
            "same scores": pd.factorize(p["scores"].map(lambda s: tuple(sorted(s))))[0]}
        self.start = {}

    def rule(self, w, cols=(0, 1, 2, 3)):
        cols = list(cols)
        b = logistic(self.X[:, cols], self.y, w, ridge=1e-3, start=self.start.get(tuple(cols)))
        self.start.setdefault(tuple(cols), b)
        out = np.zeros(4)
        out[cols] = b
        return out

    def halves_rule(self, w):
        """Rule fitted on the two half-panels of every split, each with the paper's decision."""
        s, y = self.s, self.y[self.enough][self.paper]
        X = np.column_stack([np.ones(2 * len(s)), np.r_[s[:, 1], s[:, 3]], np.r_[s[:, 2], s[:, 4]],
                             np.r_[self.group[self.paper], self.group[self.paper]]])
        v = np.r_[s[:, 5], s[:, 5]] * .5 * np.r_[w[self.enough][self.paper], w[self.enough][self.paper]]
        b = logistic(X, np.r_[y, y], v, ridge=1e-3, start=self.start.get("halves"))
        self.start.setdefault("halves", b)
        return b

    def per_paper(self, b):
        s = self.s
        z1, z2 = b[0] + b[1] * s[:, 1] + b[2] * s[:, 2], b[0] + b[1] * s[:, 3] + b[2] * s[:, 4]
        flip, accept = {}, {}
        for r in (0, 1):
            one, two = z1 + r * b[3] >= 0, z2 + r * b[3] >= 0
            flip[r] = np.bincount(self.paper, (one != two) * s[:, 5], self.size)
            accept[r] = np.bincount(self.paper, (one * .5 + two * .5) * s[:, 5], self.size)
        return flip, accept


def decompose(m, b, w, cells="registered bands", weight0=None):
    """Gap, its three parts within the given cells (cells without both groups left out), and the
    flip probability, pair acceptance rate and kappa of each group over all its papers.
    weight0: extra weight of each group 0 paper with at least 4 scores."""
    v = w[m.enough]
    if weight0 is not None:
        v = v * np.where(m.group == 0, weight0, 1.0)
    flip, accept = m.per_paper(b)
    c = m.cells[cells]
    k = c.max() + 1
    sel = {g: np.where(m.group == g, v, 0.0) for g in (0, 1)}
    count = {g: np.bincount(c, sel[g], k) for g in (0, 1)}
    keep = (count[0] > 0) & (count[1] > 0)
    out, share, rate = {}, {}, {}
    for g in (0, 1):
        share[g] = np.where(keep, count[g], 0) / count[g][keep].sum()
        out[f"kept_{g}"] = count[g][keep].sum() / count[g].sum()
        for r in (0, 1):
            rate[g, r] = np.divide(np.bincount(c, sel[g] * flip[r], k), count[g], out=np.zeros(k), where=count[g] > 0)
    out |= shapley({(a, s, r): (share[a] * rate[s, r]).sum() for a in (0, 1) for s in (0, 1) for r in (0, 1)})
    for g in (0, 1):
        f, a = sel[g] @ flip[g] / sel[g].sum(), sel[g] @ accept[g] / sel[g].sum()
        out |= {f"all_flip_{g}": f, f"pair_rate_{g}": a, f"chance_{g}": 2 * a * (1 - a),
                f"kappa_{g}": 1 - f / (2 * a * (1 - a))}
    out["all_gap"] = out["all_flip_1"] - out["all_flip_0"]
    out["kappa_gap"] = out["kappa_1"] - out["kappa_0"]
    # the flip probability group 1 would have with the kappa of group 0 at its own acceptance rate
    same = (1 - out["kappa_0"]) * out["chance_1"]
    out["gap_base_rate"], out["gap_agreement"] = same - out["all_flip_0"], out["all_flip_1"] - same
    return out, w[m.enough].sum()


def pooled_ratio(e):
    return {f"kappa_of_pooled_{g}": 1 - e[f"all_flip_{g}"] / e[f"chance_{g}"] for g in (0, 1)}


def bootstrap(parts, fn, boot, seed=0):
    """fn(year, panel, weights) -> (estimates, weight). Papers drawn within years."""
    rng = np.random.default_rng(seed)

    def once(w):
        one = {y: fn(y, m, w[y]) for y, m in parts.items()}
        out = {y: e for y, (e, _) in one.items()}
        out["pooled"] = pool(list(one.values()))
        if "chance_0" in out["pooled"]:
            out["pooled"] |= pooled_ratio(out["pooled"])
        return out

    point = once({y: np.ones(len(m.d)) for y, m in parts.items()})
    draws = {y: [] for y in point}
    for _ in range(boot):
        e = once({y: np.bincount(rng.integers(0, len(m.d), len(m.d)), minlength=len(m.d)).astype(float)
                  for y, m in parts.items()})
        for y in draws:
            draws[y].append(e[y])
    return table(point, draws)


# ---------- agreement ----------

def agreement(parts, boot):
    t = []
    for name, cols in (("rule with group term", (0, 1, 2, 3)), ("one rule for both groups", (0, 1, 2))):
        t.append(bootstrap(parts, lambda y, m, w: decompose(m, m.rule(w, cols), w), boot).assign(rule=name))
        print("agreement", name, flush=True)
    t = pd.concat(t)
    keep = ["all_flip_0", "all_flip_1", "all_gap", "pair_rate_0", "pair_rate_1", "chance_0", "chance_1",
            "kappa_0", "kappa_1", "kappa_gap", "kappa_of_pooled_0", "kappa_of_pooled_1", "gap_base_rate",
            "gap_agreement"]
    return t[t["quantity"].isin(keep)]


# ---------- the decision rule ----------

def auc(score, y):
    r = pd.Series(score).rank().to_numpy()
    pos = y == 1
    return (r[pos].sum() - pos.sum() * (pos.sum() + 1) / 2) / (pos.sum() * (~pos).sum())


def rule_diagnostics(parts, folds=10, seed=0):
    rng = np.random.default_rng(seed)
    coef, fit, calib, pairs, pair_check = [], [], [], [], []
    for y, m in parts.items():
        n = len(m.d)
        for name, cols in (("rule with group term", (0, 1, 2, 3)), ("one rule for both groups", (0, 1, 2)),
                           ("mean only, group term", (0, 1, 3))):
            b = m.rule(np.ones(n), cols)
            coef.append(dict(year=y, rule=name, intercept=b[0], mean=b[1], sd=b[2], group=b[3],
                             cut_0=-b[0] / b[1], cut_1=-(b[0] + b[3]) / b[1], sd_per_point=-b[2] / b[1]))
            fold = rng.permutation(n) % folds
            cross = np.zeros(n)
            for f in range(folds):
                cf = m.rule((fold != f).astype(float), cols)
                cross[fold == f] = m.X[fold == f] @ cf
            inside = m.X @ b
            for kind, z in (("in sample", inside), ("cross-fitted", cross)):
                prob = 1 / (1 + np.exp(-z))
                for g, sel in (("all", np.ones(n, bool)), (0, m.X[:, 3] == 0), (1, m.X[:, 3] == 1)):
                    fit.append(dict(year=y, rule=name, fit=kind, group=g, papers=int(sel.sum()),
                                    accuracy=((z[sel] >= 0) == m.y[sel]).mean(),
                                    brier=((prob[sel] - m.y[sel]) ** 2).mean(), auc=auc(z[sel], m.y[sel]),
                                    accepted=m.y[sel].mean(), predicted=prob[sel].mean()))
                if kind == "cross-fitted" and name == "rule with group term":
                    edges = np.quantile(prob, np.linspace(0, 1, 11))
                    bin_ = np.clip(np.searchsorted(edges, prob, side="right") - 1, 0, 9)
                    for g in (0, 1):
                        sel = m.X[:, 3] == g
                        for k in range(10):
                            i = sel & (bin_ == k)
                            if i.any():
                                calib.append(dict(year=y, group=g, decile=k + 1, papers=int(i.sum()),
                                                  predicted=prob[i].mean(), accepted=m.y[i].mean()))
        b = m.rule(np.ones(n))
        values = np.unique(np.concatenate(m.d["scores"].to_list()))
        s = m.s
        for g in (0, 1):
            sel = m.group[m.paper] == g
            halves = np.r_[np.c_[s[sel, 1], s[sel, 2]], np.c_[s[sel, 3], s[sel, 4]]]
            weight = np.r_[s[sel, 5], s[sel, 5]] / 2
            for i, a in enumerate(values):
                for c in values[i:]:
                    mean, sd = (a + c) / 2, abs(a - c) / 2 ** .5
                    hit = np.isclose(halves[:, 0], mean) & np.isclose(halves[:, 1], sd)
                    pairs.append(dict(year=y, group=g, low=a, high=c, pair_mean=mean, pair_sd=sd,
                                      accept_rule_0=bool(b[0] + b[1] * mean + b[2] * sd >= 0),
                                      accept_rule_1=bool(b[0] + b[1] * mean + b[2] * sd + b[3] >= 0),
                                      share_of_halves=weight[hit].sum() / (m.group == g).sum()))
            # how often a half-panel gives the decision the paper actually got
            z1 = b[0] + b[1] * s[sel, 1] + b[2] * s[sel, 2] + g * b[3] >= 0
            z2 = b[0] + b[1] * s[sel, 3] + b[2] * s[sel, 4] + g * b[3] >= 0
            actual = m.y[m.enough][m.paper[sel]] == 1
            agree = np.bincount(m.paper[sel], ((z1 == actual) * .5 + (z2 == actual) * .5) * s[sel, 5], m.size)
            full = (m.X[m.enough] @ b >= 0) == m.y[m.enough]
            pair_check.append(dict(year=y, group=g, papers=int((m.group == g).sum()),
                                   half_panel_matches_decision=agree[m.group == g].mean(),
                                   full_panel_matches_decision=full[m.group == g].mean()))
    return pd.DataFrame(coef), pd.DataFrame(fit), pd.DataFrame(calib), pd.DataFrame(pairs), pd.DataFrame(pair_check)


def rule_variants(parts, boot):
    """The gap when the cut moves by delta score points, with other rules, and with the rule fitted
    on half-panels."""
    out = []
    variants = {f"cut moved by {d:+.2f}": (lambda d: lambda m, w: shift(m.rule(w), d))(d)
                for d in (-0.5, -0.25, -0.1, 0.1, 0.25, 0.5)}
    variants |= {"registered rule": lambda m, w: m.rule(w),
                 "mean only, group term": lambda m, w: m.rule(w, (0, 1, 3)),
                 "mean only, one rule for both groups": lambda m, w: m.rule(w, (0, 1)),
                 "fitted on half-panels": lambda m, w: m.halves_rule(w)}
    for name, make in variants.items():
        t = bootstrap(parts, lambda y, m, w: decompose(m, make(m, w), w), boot)
        out.append(t[t["quantity"].isin(["gap", "position", "spread", "chair", "all_flip_0", "all_flip_1",
                                          "kappa_0", "kappa_1", "kappa_gap"])].assign(rule=name))
        print("rule", name, flush=True)
    return pd.concat(out)


def shift(b, delta):
    b = b.copy()
    b[0] -= b[1] * delta
    return b


# ---------- bands ----------

def band_table(parts):
    rows = []
    for y, m in parts.items():
        band, mean = m.cells["registered bands"], m.p["mean"].to_numpy()
        for k in range(band.max() + 1):
            i = band == k
            rows.append(dict(year=y, band=k + 1, lowest_mean=mean[i].min(), highest_mean=mean[i].max(),
                             first_time=int((i & (m.group == 1)).sum()), experienced=int((i & (m.group == 0)).sum())))
    return pd.DataFrame(rows)


def subset_bands(d):
    """Number of merged bands in every year of the subsets run in the sensitivity table."""
    known = d[d["label"].isin(["first_time", "experienced"]) & ~d["desk_rejected"]]
    main = known[known["decided"] & known["year"].isin(MAIN)]
    decided = d[d["decided"] & d["year"].isin(MAIN)]
    subsets = {"main analysis": main}
    for name, (column, one, zero, years) in DEFINITIONS.items():
        x = decided[decided[column].isin([one, zero]) & decided["year"].isin(years)]
        subsets[f"definition: {name}"] = x.assign(group=(x[column] == one).astype(int))
    for k in ["top25", "industry", "other"]:
        subsets[f"within prestige: {k}"] = main[main["prestige"] == k]
    subsets["exactly 4 reviews"] = main[main["n"] == 4]
    subsets["5 or more reviews"] = main[main["n"] >= 5]
    rows = []
    for name, x in subsets.items():
        for y, p in x.groupby("year"):
            p = p[p["n"] >= 4]
            g = p["group"].to_numpy(int)
            band = score_bands(p["mean"].to_numpy(), g)
            per = [((band == k) & (g == 1)).sum() for k in range(band.max() + 1)]
            per0 = [((band == k) & (g == 0)).sum() for k in range(band.max() + 1)]
            rows.append(dict(analysis=name, year=y, first_time=int(g.sum()), experienced=int((g == 0).sum()),
                             bands=int(band.max() + 1), smallest_first_time=int(min(per)),
                             smallest_experienced=int(min(per0)),
                             position_fixed_at_zero=bool(band.max() == 0),
                             under_min_cell=bool(min(min(per), min(per0)) < MIN_CELL)))
    return pd.DataFrame(rows)


def finer_cells(parts, boot):
    out = []
    for cells in parts[MAIN[0]].cells:
        t = bootstrap(parts, lambda y, m, w: decompose(m, m.rule(w), w, cells), boot)
        out.append(t[t["quantity"].isin(["gap", "position", "spread", "chair", "kept_0", "kept_1"])].assign(cells=cells))
        print("cells", cells, flush=True)
    return pd.concat(out)


# ---------- standardisation ----------

def balance_weights(m, w, columns):
    """Weights that give the experienced papers with at least 4 scores the mix of first-time papers:
    the odds of being first-time from a logistic regression on the columns (all levels, main
    effects), fitted to the papers with at least 4 scores."""
    p = m.p
    X = np.column_stack([np.ones(len(p)), dummies(p, columns)])
    v = w[m.enough]
    b = logistic(X, m.group.astype(float), v, ridge=1e-2, start=m.start.get(("balance", tuple(columns))))
    m.start.setdefault(("balance", tuple(columns)), b)
    odds = np.exp(X @ b)
    w0 = np.where(m.group == 0, odds, 0) * v
    return odds * (np.where(m.group == 1, v, 0).sum() / w0.sum())


def standardise(parts, boot):
    out = []
    sets = {"team size": ["authors"], "affiliation": ["prestige"], "team size and affiliation": ["authors", "prestige"],
            "primary area, team size and affiliation": ["primary_area", "authors", "prestige"],
            "primary area, team size, affiliation and preprint": ["primary_area", "authors", "prestige", "preprint"]}
    for name, columns in sets.items():
        t = bootstrap(parts, lambda y, m, w: decompose(m, m.rule(w), w, weight0=balance_weights(m, w, columns)), boot)
        out.append(t[t["quantity"].isin(["gap", "position", "spread", "chair", "all_flip_0", "all_flip_1",
                                          "kappa_0", "kappa_1", "kappa_gap"])].assign(weighted_by=name))
        print("standardise", name, flush=True)
    rows = []
    for name, columns in sets.items():
        for y, m in parts.items():
            wt = balance_weights(m, np.ones(len(m.d)), columns)[m.group == 0]
            rows.append(dict(weighted_by=name, year=y, experienced=len(wt),
                             effective_experienced=wt.sum() ** 2 / (wt ** 2).sum(), largest_weight=wt.max()))
    return pd.concat(out), pd.DataFrame(rows)


def shared_levels():
    """H4 levels that hold the same papers in the main run (2021-2025, S25) and in the first run
    (2024-2025, S27): the primary areas that exist only from 2024. Their point estimates agree and
    the intervals differ only by the bootstrap draws; the interval of the main run is the one to show
    in both tables."""
    main = pd.read_csv("results/main/features.csv")
    first = pd.read_csv("results/first_run/features.csv")
    t = main.merge(first, on=["feature", "level", "group"], suffixes=("_main", "_first"))
    t = t[(t["feature"] == "primary_area") & (t["papers_main"] == t["papers_first"])]
    return t.assign(same_point=np.isclose(t["flip_main"], t["flip_first"]))


if __name__ == "__main__":
    boot = next((int(x) for x in sys.argv[1:] if x.isdigit()), 2000)
    jobs = [a for a in sys.argv[1:] if not a.isdigit()] or ["agreement", "rule", "bands", "standardise"]
    d = real_papers()
    known = d[d["label"].isin(["first_time", "experienced"]) & ~d["desk_rejected"]]
    decided = known[known["decided"]]
    parts = {y: Panel(decided[decided["year"] == y]) for y in MAIN}
    OUT.mkdir(parents=True, exist_ok=True)
    if "agreement" in jobs:
        agreement(parts, boot).round(6).to_csv(OUT / "agreement_kappa.csv", index=False)
    if "rule" in jobs:
        for name, t in zip(["rule_coefficients", "rule_fit", "rule_calibration", "rule_pairs", "rule_half_panels"],
                           rule_diagnostics(parts)):
            t.round(6).to_csv(OUT / f"{name}.csv", index=False)
        rule_variants(parts, boot // 4).round(6).to_csv(OUT / "rule_variants.csv", index=False)
    if "bands" in jobs:
        band_table(parts).round(4).to_csv(OUT / "bands_by_year.csv", index=False)
        subset_bands(d).to_csv(OUT / "bands_of_subsets.csv", index=False)
        finer_cells(parts, boot // 4).round(6).to_csv(OUT / "finer_cells.csv", index=False)
    if "features" in jobs or jobs == ["agreement", "rule", "bands", "standardise"]:
        shared_levels().round(6).to_csv(OUT / "h4_shared_levels.csv", index=False)
    if "standardise" in jobs:
        a, b = standardise(parts, boot // 4)
        a.round(6).to_csv(OUT / "standardised_gap.csv", index=False)
        b.round(4).to_csv(OUT / "standardised_weights.csv", index=False)
