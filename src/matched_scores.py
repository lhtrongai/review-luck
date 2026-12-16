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

from flip_analysis import fit_scores, summarise, unpack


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


def matched_gap(decided, controls=(), boot=500, seed=0):
    d = summarise(decided)
    cols = [d["group"].to_numpy(float)]
    for y in sorted(d["year"].unique()):
        i = (d["year"] == y).to_numpy(float)
        m = d["mean"].to_numpy() - d.loc[d["year"] == y, "mean"].mean()
        cols += [i, i * m, i * m ** 2, i * d["sd"].to_numpy()]
    if controls:
        cols += list(pd.get_dummies(d[list(controls)].astype("category"), drop_first=True).to_numpy(float).T)
    X, y, g = np.column_stack(cols), d["accepted"].to_numpy(float), d["group"].to_numpy(bool)

    first = logistic(X, y)

    def effect(w):
        b = logistic(X, y, w, start=first)
        on = X[g] @ b
        p = lambda z: 1 / (1 + np.exp(-np.clip(z, -35, 35)))
        return np.average(p(on) - p(on - b[0]), weights=w[g])

    rng = np.random.default_rng(seed)
    n = len(d)
    sims = [effect(np.bincount(rng.integers(0, n, n), minlength=n).astype(float)) for _ in range(boot)]
    return effect(np.ones(n)), *np.percentile(sims, [2.5, 97.5])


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
