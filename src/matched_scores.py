"""Acceptance of group 1 and group 0 papers at the same scores.

matched_gap():    logistic regression of the decision on year-specific mean score and sd, the
                  group, and optional control columns; reported as the average difference in
                  acceptance probability for group 1 papers.
noise_only_gap(): the gap this regression would report if the chair ignored the group but knew each
                  paper's true quality, which noisy scores only measure in part. It is an upper
                  guide to how much of a matched-score gap score noise alone can create.
score_models():   the score model of each year (section 5.2 of the registration), fitted to all
                  papers with scores, withdrawn ones included.

Changes after registration (docs/changes-after-registration.md): the bootstrap draws papers within
each year; the noise-only gap uses the score model of section 5.2 and the same papers and controls as
the result it is printed next to.
"""
import numpy as np
import pandas as pd

from flip_analysis import dummies, fit_scores, logistic, summarise, unpack


def matched_gap(decided, controls=(), boot=500, seed=0):
    """Estimate, 95% interval and standard error."""
    d = summarise(decided)
    cols = [d["group"].to_numpy(float)]
    for y in sorted(d["year"].unique()):
        i = (d["year"] == y).to_numpy(float)
        m = d["mean"].to_numpy() - d.loc[d["year"] == y, "mean"].mean()
        cols += [i, i * m, i * m ** 2, i * d["sd"].to_numpy()]
    if controls:
        cols += list(dummies(d, controls).T)
    X, y, g = np.column_stack(cols), d["accepted"].to_numpy(float), d["group"].to_numpy(bool)

    first = logistic(X, y, ridge=1e-3)

    def effect(w):
        b = logistic(X, y, w, ridge=1e-3, start=first)
        on = X[g] @ b
        p = lambda z: 1 / (1 + np.exp(-np.clip(z, -35, 35)))
        return np.average(p(on) - p(on - b[0]), weights=w[g])

    rng = np.random.default_rng(seed)
    n, rows = len(d), [np.flatnonzero(d["year"].to_numpy() == y) for y in sorted(d["year"].unique())]

    def draw():
        w = np.zeros(n)
        for r in rows:
            w[r] = np.bincount(rng.integers(0, len(r), len(r)), minlength=len(r))
        return w

    if not boot:
        return effect(np.ones(n)), np.nan, np.nan, np.nan
    sims = [effect(draw()) for _ in range(boot)]
    return effect(np.ones(n)), *np.percentile(sims, [2.5, 97.5]), np.std(sims)


def score_models(papers):
    """Year -> score values, cutpoints and (mean, quality sd, reviewer spread) of each group, fitted
    to all papers with scores of the year (decided and withdrawn, not desk-rejected)."""
    out = {}
    for y, p in papers.groupby("year"):
        values, x, _, _ = fit_scores(p.reset_index(drop=True))
        out[y] = (values, *unpack(x, len(values)))
    return out


def noise_only_gap(papers, models, controls=(), reps=20, seed=0):
    """Redraw scores and decisions of `papers` from the score models with a group-blind chair who
    accepts the best papers by true quality, as many as `papers` had accepted that year, and run
    the regression of matched_gap with the same controls."""
    rng = np.random.default_rng(seed)
    years = {y: p.reset_index(drop=True) for y, p in papers.groupby("year")}
    out = []
    for _ in range(reps):
        frames = []
        for y, p in years.items():
            values, cuts, groups = models[y]
            g, n = p["group"].to_numpy(int), p["scores"].map(len).to_numpy()
            mu, s, tau = (np.array(v)[g] for v in zip(*groups))
            theta = mu + s * rng.normal(size=len(p))
            latent = np.repeat(theta, n) + np.repeat(tau, n) * rng.normal(size=n.sum())
            scores = np.split(values[np.searchsorted(cuts, latent)], np.cumsum(n)[:-1])
            accepted = theta >= np.quantile(theta, 1 - p["accepted"].mean())
            frames.append(p[list(controls)].assign(year=y, scores=scores, group=g, accepted=accepted))
        out.append(matched_gap(pd.concat(frames, ignore_index=True), controls, boot=0)[0])
    return float(np.mean(out))
