"""Decision flip probability for two groups of papers, and its split into three parts.

Input: one row per paper with columns year, scores (array), accepted (bool), withdrawn (bool)
and group (1 or 0). Nothing here knows what the group means.

Parts of the gap between group 1 and group 0:
  position: where the paper's mean score sits;
  spread:   how far reviewers are apart at the same mean score;
  chair:    how the same scores are turned into a decision.
Each part is the average of its effect over the six orders in which the three can be switched
from group 0 to group 1, so the parts add up to the gap exactly.

split_half():       papers with a decision and at least four scores (main analysis, 2021 on).
committee_model():  all papers with scores, through an ordered probit (2017-2020, and as a check
                    on the years where both can be computed).
"""
from itertools import combinations, permutations

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import norm

PARTS = ("position", "spread", "chair")
MIN_CELL = 20


# ---------- score-to-decision rule ----------

def summarise(papers):
    p = papers.reset_index(drop=True).copy()
    p["n"] = p["scores"].map(len)
    p["mean"] = p["scores"].map(np.mean)
    p["sd"] = [np.std(s, ddof=1) if len(s) > 1 else 0.0 for s in p["scores"]]
    return p


def logistic(X, y, w=None, ridge=1e-4, start=None):
    """Newton's method. A step that does not improve the fit is halved until it does; without this
    the squared score term makes some bootstrap samples jump away and never settle."""
    w = np.ones(len(X)) if w is None else w
    b = np.zeros(X.shape[1]) if start is None else start

    def loss(b):
        z = X @ b
        return w @ (np.logaddexp(0, z) - y * z) + ridge * b @ b / 2

    now = loss(b)
    for _ in range(100):
        q = 1 / (1 + np.exp(-np.clip(X @ b, -35, 35)))
        grad = X.T @ (w * (y - q)) - ridge * b
        if np.abs(grad).max() < 1e-6:
            return b
        step = np.linalg.solve((X * (w * q * (1 - q))[:, None]).T @ X + ridge * np.eye(len(b)), grad)
        size = 1.0
        while (new := loss(b + size * step)) > now and size > 1e-8:
            size /= 2
        if size <= 1e-8:
            break
        b, now = b + size * step, new
    if np.abs(grad).max() > 1e-3:
        raise RuntimeError(f"logistic regression did not converge, gradient {np.abs(grad).max():.2g}")
    return b


def dummies(d, columns):
    """Indicator columns, without the most frequent level of each variable and without "none",
    which stands for years that have no such record."""
    out = []
    for c in columns:
        v = d[c].astype(str)
        for level in v[v != "none"].value_counts().index[1:]:
            out.append((v == level).to_numpy(float))
    return np.column_stack(out) if out else np.zeros((len(d), 0))


def fit_rule(mean, sd, group, accepted, w=None):
    """Logistic regression with intercept, mean, sd and group. The small ridge only keeps the fit
    finite."""
    return logistic(np.column_stack([np.ones_like(mean), mean, sd, group]), accepted, w, ridge=1e-3)


def says_accept(mean, sd, rule, group):
    return rule[0] + rule[1] * mean + rule[2] * sd + rule[3] * group >= 0


def shapley(value):
    """value[(position, spread, chair)] with entries 0 or 1 -> gap and its three parts."""
    out = dict.fromkeys(PARTS, 0.0)
    for order in permutations(range(3)):
        state = [0, 0, 0]
        for i in order:
            before = value[tuple(state)]
            state[i] = 1
            out[PARTS[i]] += (value[tuple(state)] - before) / 6
    out["gap"] = value[1, 1, 1] - value[0, 0, 0]
    out["flip_0"], out["flip_1"] = value[0, 0, 0], value[1, 1, 1]
    return out


def given_accept(out, rate_0, rate_1):
    """Chance that the second pair rejects a paper the first pair accepts: the flips are shared
    equally between the two directions, so it is flip / (2 x acceptance rate of one pair)."""
    out["flip_if_accepted_0"] = out["flip_0"] / (2 * rate_0) if rate_0 else np.nan
    out["flip_if_accepted_1"] = out["flip_1"] / (2 * rate_1) if rate_1 else np.nan
    return out


# ---------- split-half ----------

def all_splits(p):
    """Every way to take two disjoint pairs of reviewers from each paper."""
    parts = []
    for n, g in p.groupby("n"):
        s = np.stack(g["scores"].to_list()).astype(float)
        q = np.array([t for a, b, c, d in combinations(range(n), 4)
                      for t in ((a, b, c, d), (a, c, b, d), (a, d, b, c))])
        x = s[:, q]
        parts.append(np.column_stack([
            np.repeat(g.index.to_numpy(), len(q)),
            ((x[..., 0] + x[..., 1]) / 2).ravel(), (np.abs(x[..., 0] - x[..., 1]) / 2 ** .5).ravel(),
            ((x[..., 2] + x[..., 3]) / 2).ravel(), (np.abs(x[..., 2] - x[..., 3]) / 2 ** .5).ravel(),
            np.full(len(s) * len(q), 1 / len(q))]))
    return np.concatenate(parts)


def score_bands(mean, group):
    """Half-point bands of the mean score, merged until both groups have MIN_CELL papers."""
    half = np.floor(mean * 2).astype(int)
    band, label, c0, c1 = {}, 0, 0, 0
    for h in np.unique(half):
        band[h] = label
        c0 += ((half == h) & (group == 0)).sum()
        c1 += ((half == h) & (group == 1)).sum()
        if min(c0, c1) >= MIN_CELL:
            label, c0, c1 = label + 1, 0, 0
    top = max(label - 1, 0)
    return np.array([min(band[h], top) for h in half])


class SplitHalfYear:
    def __init__(self, decided):
        """decided: papers of one year with a decision (any number of scores)."""
        d = summarise(decided)
        self.d = d
        self.enough = (d["n"] >= 4).to_numpy()
        p = d[self.enough].reset_index(drop=True)
        self.group = p["group"].to_numpy(int)
        self.band = score_bands(p["mean"].to_numpy(), self.group)
        self.splits = all_splits(p)
        self.paper = self.splits[:, 0].astype(int)
        self.size = len(p)
        self.papers = len(d)

    def estimate(self, w=None):
        """w: bootstrap weight of every decided paper of the year."""
        d = self.d
        w = np.ones(len(d)) if w is None else w
        rule = fit_rule(d["mean"].to_numpy(), d["sd"].to_numpy(), d["group"].to_numpy(float),
                        d["accepted"].to_numpy(float), w)
        s, v = self.splits, w[self.enough]
        bands = self.band.max() + 1
        share, flip, rate = {}, {}, {}
        for g in (0, 1):
            sel = np.where(self.group == g, v, 0.0)
            count = np.bincount(self.band, sel, bands)
            share[g] = count / count.sum()
            for r in (0, 1):
                one = says_accept(s[:, 1], s[:, 2], rule, r)
                two = says_accept(s[:, 3], s[:, 4], rule, r)
                if g == r:
                    half = np.bincount(self.paper, (one * .5 + two * .5) * s[:, 5], self.size)
                    rate[g] = (sel * half).sum() / sel.sum()
                f = one != two
                f = np.bincount(self.paper, f * s[:, 5], self.size)
                flip[g, r] = np.divide(np.bincount(self.band, sel * f, bands), count,
                                       out=np.zeros(bands), where=count > 0)
        value = {(a, b, c): (share[a] * flip[b, c]).sum()
                 for a in (0, 1) for b in (0, 1) for c in (0, 1)}
        return given_accept(shapley(value), rate[0], rate[1]), v.sum()


def pool(per_year):
    """Average over years, each weighted by its number of papers."""
    w = np.array([n for _, n in per_year], float)
    return {k: float(np.average([e[k] for e, _ in per_year], weights=w)) for k in per_year[0][0]}


def table(point, draws):
    rows = []
    for y, e in point.items():
        b = pd.DataFrame(draws[y])
        for k, v in e.items():
            rows.append(dict(year=y, quantity=k, estimate=v, se=b[k].std(),
                             low=b[k].quantile(.025), high=b[k].quantile(.975),
                             low90=b[k].quantile(.05), high90=b[k].quantile(.95)))
    return pd.DataFrame(rows)


# ---------- ordered probit and simulated committees of two ----------

Z = np.linspace(-5, 5, 81)
WZ = norm.pdf(Z) / norm.pdf(Z).sum()


def unpack(p, cats):
    """Group 0 has mean 0 and reviewer spread 1; group 1 has its own mean and spread."""
    cuts = p[0] + np.concatenate([[0], np.cumsum(np.exp(p[1:cats - 1]))])
    s0, mu1, s1, tau1 = np.exp(p[cats - 1]), p[cats], np.exp(p[cats + 1]), np.exp(p[cats + 2])
    return cuts, ((0.0, s0, 1.0), (mu1, s1, tau1))


def category_probs(theta, tau, cuts):
    cdf = norm.cdf((cuts[None, :] - theta[:, None]) / tau)
    cdf = np.column_stack([np.zeros(len(theta)), cdf, np.ones(len(theta))])
    return np.clip(np.diff(cdf, axis=1), 1e-300, None)


def fit_scores(papers):
    """Maximum likelihood for one year. Returns score values, parameters, and for every paper the
    approximate change in the parameters when that paper is counted once more (inverse Hessian
    times score), plus the counts of each score per paper."""
    values = np.unique(np.concatenate(papers["scores"].to_list()))
    cats, g = len(values), papers["group"].to_numpy(int)
    counts = np.array([[(np.asarray(s) == v).sum() for v in values] for s in papers["scores"]], float)
    data = [np.unique(counts[g == k], axis=0, return_inverse=True, return_counts=True) for k in (0, 1)]

    def pattern_loglik(p):
        cuts, groups = unpack(p, cats)
        out = []
        for (pat, _, _), (mu, s, tau) in zip(data, groups):
            ll = pat @ np.log(category_probs(mu + s * Z, tau, cuts)).T + np.log(WZ)
            top = ll.max(1)
            out.append(top + np.log(np.exp(ll - top[:, None]).sum(1)))
        return out

    def loss(p):
        return -sum((freq * ll).sum() for (_, _, freq), ll in zip(data, pattern_loglik(p)))

    share = counts.sum(0) / counts.sum()
    cuts = norm.ppf(np.cumsum(share)[:-1]) * 1.3
    start = np.concatenate([[cuts[0]], np.log(np.diff(cuts)), [np.log(.85), 0, np.log(.85), 0]])
    x = minimize(loss, start, method="BFGS", options=dict(gtol=1e-2, maxiter=500)).x
    h, m = 1e-3, len(x)
    E = np.eye(m) * h
    H = np.array([[(loss(x + E[i] + E[j]) - loss(x + E[i] - E[j]) - loss(x - E[i] + E[j])
                    + loss(x - E[i] - E[j])) / (4 * h * h) for j in range(m)] for i in range(m)])
    gradient = np.zeros((len(papers), m))
    for i in range(m):
        up, down = pattern_loglik(x + E[i]), pattern_loglik(x - E[i])
        for k in (0, 1):
            gradient[g == k, i] = ((up[k] - down[k]) / (2 * h))[data[k][1].ravel()]
    influence = gradient @ np.linalg.inv((H + H.T) / 2)
    return values, x, influence, counts


def model_flip(p, values, rule, data):
    """Exact flip probability of two committees of two, for every combination of parts."""
    cats = len(values)
    cuts, groups = unpack(p, cats)
    a, b = np.meshgrid(values, values, indexing="ij")
    yes = {r: says_accept((a + b) / 2, np.abs(a - b) / 2 ** .5, rule, r).astype(float) for r in (0, 1)}
    value, rate = {}, {}
    for g in (0, 1):
        mu, s, tau = groups[g]
        theta = mu + s * Z
        pat, freq = data[g]
        ll = pat @ np.log(category_probs(theta, tau, cuts)).T + np.log(WZ)
        post = np.exp(ll - ll.max(1, keepdims=True))
        weight = freq @ (post / post.sum(1, keepdims=True)) / freq.sum()
        for spread in (0, 1):
            q = category_probs(theta, groups[spread][2], cuts)
            for r in (0, 1):
                acc = np.einsum("ti,ij,tj->t", q, yes[r], q)
                value[g, spread, r] = (weight * 2 * acc * (1 - acc)).sum()
                if g == spread == r:
                    rate[g] = (weight * acc).sum()
    return given_accept(shapley(value), rate[0], rate[1])


class ModelYear:
    def __init__(self, papers):
        self.p = p = summarise(papers)
        self.values, self.x, self.influence, counts = fit_scores(p)
        self.papers = len(p)
        self.done = ~p["withdrawn"].to_numpy(bool)
        g = p["group"].to_numpy(int)
        self.data = []
        for k in (0, 1):
            rows = np.flatnonzero(self.done & (g == k))
            pat, index = np.unique(counts[rows], axis=0, return_inverse=True)
            self.data.append((pat, rows, index.ravel()))

    def estimate(self, w=None):
        """w: bootstrap weight of every paper of the year."""
        w = np.ones(len(self.p)) if w is None else w
        x = self.x + (w - 1) @ self.influence
        d, v = self.p[self.done], w[self.done]
        rule = fit_rule(d["mean"].to_numpy(), d["sd"].to_numpy(), d["group"].to_numpy(float),
                        d["accepted"].to_numpy(float), v)
        data = [(pat, np.bincount(index, w[rows], len(pat))) for pat, rows, index in self.data]
        out = model_flip(x, self.values, rule, data)
        return out | dict(log_spread=x[len(self.values) + 2]), v.sum()


def bootstrap(model, years, boot, seed):
    """Percentile intervals from a bootstrap over papers within years. The decision rule is refitted
    every time; the score model moves by one Newton step."""
    rng = np.random.default_rng(seed)
    point = {y: m.estimate() for y, m in model.items()}
    draws = {y: [] for y in [*years, "pooled"]}
    for _ in range(boot):
        one = []
        for y, m in model.items():
            n = m.papers
            one.append(m.estimate(np.bincount(rng.integers(0, n, n), minlength=n).astype(float)))
            draws[y].append(one[-1][0])
        draws["pooled"].append(pool(one))
    point = {y: e for y, (e, _) in point.items()} | {"pooled": pool(list(point.values()))}
    return table(point, draws)


def split_half(decided, years, boot=2000, seed=0):
    return bootstrap({y: SplitHalfYear(decided[decided["year"] == y]) for y in years}, years, boot, seed)


def committee_model(papers, years, boot=2000, seed=0):
    """Same quantities as split_half from the score model, plus log_spread: the log ratio of
    reviewer spread in group 1 to group 0. Withdrawn papers inform the score model only."""
    return bootstrap({y: ModelYear(papers[papers["year"] == y]) for y in years}, years, boot, seed)
