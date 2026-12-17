"""Acceptance of group 1 and group 0 papers at the same scores.

matched_gap():    logistic regression of the decision on year-specific mean score and sd, the
                  group, and optional control columns; reported as the average difference in
                  acceptance probability for group 1 papers.
noise_only_gap(): the gap this regression would report if the chair ignored the group but knew each
                  paper's true quality, which noisy scores only measure in part. It is an upper
                  guide to how much of a matched-score gap score noise alone can create.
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
    n = len(d)
    sims = [effect(np.bincount(rng.integers(0, n, n), minlength=n).astype(float)) for _ in range(boot)]
    return effect(np.ones(n)), *np.percentile(sims, [2.5, 97.5]), np.std(sims)


def noise_only_gap(papers, reps=20, seed=0):
    """Redraw scores and decisions from the fitted score model with a group-blind chair who accepts
    the best papers by true quality, as many as were accepted that year."""
    rng = np.random.default_rng(seed)
    fits = {}
    for y, p in papers.groupby("year"):
        p = p.reset_index(drop=True)
        values, x, _, _ = fit_scores(p)
        fits[y] = (p, values, *unpack(x, len(values)))
    out = []
    for _ in range(reps):
        frames = []
        for y, (p, values, cuts, groups) in fits.items():
            g, n = p["group"].to_numpy(int), p["scores"].map(len).to_numpy()
            mu, s, tau = (np.array(v)[g] for v in zip(*groups))
            theta = mu + s * rng.normal(size=len(p))
            latent = np.repeat(theta, n) + np.repeat(tau, n) * rng.normal(size=n.sum())
            scores = np.split(values[np.searchsorted(cuts, latent)], np.cumsum(n)[:-1])
            accepted = theta >= np.quantile(theta, 1 - p["accepted"].mean())
            frames.append(pd.DataFrame(dict(year=y, scores=scores, group=g, accepted=accepted)))
        out.append(matched_gap(pd.concat(frames, ignore_index=True), boot=2)[0])
    return float(np.mean(out))
