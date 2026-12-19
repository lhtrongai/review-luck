"""Checks asked for by the blind review of the manuscript (19 December 2026), the part with many
refits. All exploratory; none changes a registered test. Listed in docs/changes-after-registration.md,
item 4. Outputs in results/revision/.

python src/revision_heavy.py [boot]         real labels (run in the cloud)
python src/revision_heavy.py test [boot]    same, written to results/revision/test (for a quick look)

  cluster     H2 and H3 with a bootstrap over last authors instead of papers
  benchmark   the noise-only gap of H3 with 200 redraws and its Monte Carlo error, and with the
              score model refitted on bootstrap samples of papers (parameter uncertainty)
  spread      H2 when reviewer SD may change with the latent value of the paper, with likelihood
              ratio tests and a posterior predictive check of the split-half flip probability
  newton      the one-step bootstrap of the score model against full refits
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import chi2, norm

from analysis_data import MAIN, real_papers
from flip_analysis import (WZ, Z, ModelYear, all_splits, category_probs, dummies, fit_rule, fit_scores,
                           logistic, pool, says_accept, summarise, unpack)
from matched_scores import score_models

OUT = Path("results/revision")
EARLY = [2017, 2018, 2019, 2020]
CONTROLS = ("prestige", "preprint", "primary_area")


def split(d):
    known = d[d["label"].isin(["first_time", "experienced"]) & ~d["desk_rejected"]]
    return known, known[known["decided"]]


# ---------- H3 with clusters ----------

def design(decided, controls):
    """The regression of matched_scores.matched_gap."""
    d = summarise(decided)
    cols = [d["group"].to_numpy(float)]
    for y in sorted(d["year"].unique()):
        i = (d["year"] == y).to_numpy(float)
        m = d["mean"].to_numpy() - d.loc[d["year"] == y, "mean"].mean()
        cols += [i, i * m, i * m ** 2, i * d["sd"].to_numpy()]
    if controls:
        cols += list(dummies(d, controls).T)
    return d, np.column_stack(cols), d["accepted"].to_numpy(float), d["group"].to_numpy(bool)


def effect_of(X, y, g, first):
    def effect(w):
        b = logistic(X, y, w, ridge=1e-3, start=first)
        on = X[g] @ b
        p = lambda z: 1 / (1 + np.exp(-np.clip(z, -35, 35)))
        return np.average(p(on) - p(on - b[0]), weights=w[g])
    return effect


def h3_cluster(decided, controls, boot, seed=0):
    d, X, y, g = design(decided, controls)
    effect = effect_of(X, y, g, logistic(X, y, ridge=1e-3))
    code = pd.factorize(d["last_author"])[0]
    k = code.max() + 1
    rng = np.random.default_rng(seed)
    sims = np.array([effect(np.bincount(rng.integers(0, k, k), minlength=k)[code].astype(float))
                     for _ in range(boot)])
    est = effect(np.ones(len(d)))
    return dict(estimate=est, low=np.percentile(sims, 2.5), high=np.percentile(sims, 97.5), se=sims.std(),
                p=2 * norm.sf(abs(est / sims.std())), clusters=k, papers=len(d))


# ---------- H2 with clusters ----------

def h2_cluster(known, years, boot, seed=0):
    models = {y: ModelYear(known[known["year"] == y]) for y in years}
    authors = np.concatenate([m.p["last_author"].to_numpy() for m in models.values()])
    code = pd.factorize(authors)[0]
    k, ends = code.max() + 1, np.cumsum([m.papers for m in models.values()])[:-1]
    rng = np.random.default_rng(seed)

    def pooled(w):
        one = [(m.x + (v - 1) @ m.influence)[len(m.values) + 2] for m, v in zip(models.values(), w)]
        return np.average(one, weights=[v[m.done].sum() for m, v in zip(models.values(), w)])  # as the registered pooling

    est = pooled([np.ones(m.papers) for m in models.values()])
    sims = np.array([pooled(np.split(np.bincount(rng.integers(0, k, k), minlength=k)[code].astype(float), ends))
                     for _ in range(boot)])
    return dict(estimate=est, low=np.percentile(sims, 2.5), high=np.percentile(sims, 97.5), se=sims.std(),
                p=2 * norm.sf(abs(est / sims.std())), clusters=k, papers=len(code))


def cluster(known, decided, boot):
    rows = []
    for name, years in (("H2 years", EARLY + MAIN), ("2017-2020", EARLY), ("2021-2025", MAIN)):
        rows.append(dict(test="H2 log spread ratio", sample=name, bootstrap="last authors")
                    | h2_cluster(known[known["year"].isin(years)], years, boot))
        print("H2 cluster", name, flush=True)
    x = decided[decided["year"].isin(MAIN)]
    ranked = x[x["prestige"] != "unknown"]
    for name, papers in (("all decided papers", ranked), ("at least 4 scores", ranked[ranked["n"] >= 4])):
        rows.append(dict(test="H3 acceptance at the same scores", sample=name, bootstrap="last authors")
                    | h3_cluster(papers, CONTROLS, boot))
        print("H3 cluster", name, flush=True)
    return pd.DataFrame(rows)


# ---------- noise-only benchmark ----------

def noise_draws(papers, models, controls, reps, rng):
    """matched_scores.noise_only_gap, returning every redraw."""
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
        d, X, yy, g = design(pd.concat(frames, ignore_index=True), controls)
        b = logistic(X, yy, ridge=1e-3)
        on = X[g] @ b
        p = lambda z: 1 / (1 + np.exp(-np.clip(z, -35, 35)))
        out.append(np.mean(p(on) - p(on - b[0])))
    return np.array(out)


def benchmark(known, decided, outer, reps=200, inner=20, seed=0):
    x = decided[decided["year"].isin(MAIN)]
    ranked = x[x["prestige"] != "unknown"]
    pool_ = known[known["year"].isin(MAIN)]
    models = score_models(pool_)
    rng = np.random.default_rng(seed)
    rows = []
    for name, papers, controls in (("all decided papers, controls", ranked, CONTROLS),
                                   ("at least 4 scores, controls", ranked[ranked["n"] >= 4], CONTROLS),
                                   ("all decided papers, no controls", x, ())):
        many = noise_draws(papers, models, controls, reps, rng)
        refits = []
        for _ in range(outer):
            boot = pd.concat([p.sample(len(p), replace=True, random_state=rng.integers(2 ** 31))
                              for _, p in pool_.groupby("year")])
            refits.append(noise_draws(papers, score_models(boot), controls, inner, rng).mean())
        refits = np.array(refits)
        rows.append(dict(papers=name, redraws=reps, mean=many.mean(), mc_se=many.std(ddof=1) / reps ** .5,
                         sd_one_draw=many.std(ddof=1), first_20_mean=many[:20].mean(),
                         refits=outer, refit_mean=refits.mean(), refit_sd=refits.std(ddof=1),
                         refit_low=np.percentile(refits, 2.5), refit_high=np.percentile(refits, 97.5)))
        print("benchmark", name, flush=True)
    return pd.DataFrame(rows)


# ---------- reviewer SD that changes with the latent value ----------

class Scores:
    """The score model of flip_analysis.fit_scores with reviewer SD tau_g * exp(gamma_g * theta).
    form: "constant" (gamma = 0, the registered model), "common" (one gamma), "group" (one per group)."""

    def __init__(self, papers, form):
        self.p = p = summarise(papers)
        self.values = np.unique(np.concatenate(p["scores"].to_list()))
        self.cats, self.form = len(self.values), form
        self.g = p["group"].to_numpy(int)
        self.counts = np.array([[(np.asarray(s) == v).sum() for v in self.values] for s in p["scores"]], float)
        self.data = [np.unique(self.counts[self.g == k], axis=0, return_inverse=True, return_counts=True)
                     for k in (0, 1)]
        self.extra = {"constant": 0, "common": 1, "group": 2}[form]

    def unpack(self, q):
        cuts, groups = unpack(q[:self.cats + 3], self.cats)
        gamma = {"constant": (0.0, 0.0), "common": (q[-1], q[-1]), "group": tuple(q[-2:])}[self.form]
        return cuts, groups, gamma

    def probs(self, q, k, tau_of=None):
        """Score probabilities on the grid of theta for group k, and the grid."""
        cuts, groups, gamma = self.unpack(q)
        mu, s, tau = groups[k]
        theta = mu + s * Z
        j = k if tau_of is None else tau_of
        t = groups[j][2] * np.exp(gamma[j] * theta)
        cdf = norm.cdf((cuts[None, :] - theta[:, None]) / t[:, None])
        cdf = np.column_stack([np.zeros(len(theta)), cdf, np.ones(len(theta))])
        return np.clip(np.diff(cdf, axis=1), 1e-300, None), theta

    def loglik(self, q, freq=None):
        total = 0.0
        for k in (0, 1):
            pat, inverse, count = self.data[k]
            f = count if freq is None else freq[k]
            ll = pat @ np.log(self.probs(q, k)[0]).T + np.log(WZ)
            top = ll.max(1)
            total += f @ (top + np.log(np.exp(ll - top[:, None]).sum(1)))
        return total

    def fit(self, start=None, freq=None, gtol=1e-4):
        if start is None:
            share = self.counts.sum(0) / self.counts.sum()
            cuts = norm.ppf(np.cumsum(share)[:-1]) * 1.3
            start = np.concatenate([[cuts[0]], np.log(np.diff(cuts)), [np.log(.85), 0, np.log(.85), 0],
                                    np.zeros(self.extra)])
        r = minimize(lambda q: -self.loglik(q, freq), start, method="BFGS", options=dict(gtol=gtol, maxiter=2000))
        return r.x, -r.fun

    def hessian(self, q, h=1e-3):
        m, E = len(q), np.eye(len(q)) * h
        f = lambda x: -self.loglik(x)
        H = np.array([[(f(q + E[i] + E[j]) - f(q + E[i] - E[j]) - f(q - E[i] + E[j]) + f(q - E[i] - E[j]))
                       / (4 * h * h) for j in range(m)] for i in range(m)])
        return np.linalg.inv((H + H.T) / 2)

    def log_ratio(self, q):
        """Log of the reviewer SD of group 1 over group 0 at the same latent value, averaged over the
        latent values of group 1 papers."""
        cuts, groups, gamma = self.unpack(q)
        return np.log(groups[1][2]) + (gamma[1] - gamma[0]) * groups[1][0]


def delta_se(f, q, cov, h=1e-5):
    grad = np.array([(f(q + e) - f(q - e)) / (2 * h) for e in np.eye(len(q)) * h])
    return float(np.sqrt(grad @ cov @ grad))


def predictive_flip(model, q, decided):
    """Flip probability of two fresh pairs of reviews for the decided papers with at least 4 scores,
    with the latent value drawn from its posterior given the paper's own scores (as in
    flip_analysis.model_flip), next to the split-half flip probability of the same papers."""
    d = summarise(decided)
    rule = fit_rule(d["mean"].to_numpy(), d["sd"].to_numpy(), d["group"].to_numpy(float),
                    d["accepted"].to_numpy(float))
    p = d[d["n"] >= 4].reset_index(drop=True)
    s = all_splits(p)
    paper = s[:, 0].astype(int)
    a, b = np.meshgrid(model.values, model.values, indexing="ij")
    out = {}
    for k in (0, 1):
        one = says_accept(s[:, 1], s[:, 2], rule, k)
        two = says_accept(s[:, 3], s[:, 4], rule, k)
        observed = np.bincount(paper, (one != two) * s[:, 5], len(p))
        sel = p["group"].to_numpy(int) == k
        counts = np.array([[(np.asarray(x) == v).sum() for v in model.values] for x in p.loc[sel, "scores"]], float)
        q_k, theta = model.probs(q, k)
        ll = counts @ np.log(q_k).T + np.log(WZ)
        post = np.exp(ll - ll.max(1, keepdims=True))
        post /= post.sum(1, keepdims=True)
        yes = says_accept((a + b) / 2, np.abs(a - b) / 2 ** .5, rule, k).astype(float)
        acc = np.einsum("ti,ij,tj->t", q_k, yes, q_k)
        out[k] = (observed[sel].mean(), (post @ (2 * acc * (1 - acc))).mean(), int(sel.sum()))
    return out


def unanimity(model, q, papers):
    """Share of papers whose scores are all equal, observed and expected from the model (latent value
    from the group distribution), by group, for papers with at least 4 scores."""
    p = summarise(papers)
    p = p[p["n"] >= 4]
    out = {}
    for k in (0, 1):
        x = p[p["group"] == k]
        q_k, _ = model.probs(q, k)
        expected = np.mean([WZ @ (q_k ** n).sum(1) for n in x["n"]])
        observed = x["scores"].map(lambda s: len(set(s)) == 1).mean()
        out[k] = (observed, expected)
    return out


def spread(known, decided):
    rows, checks = [], []
    for y in EARLY + MAIN:
        papers = known[known["year"] == y]
        fits = {}
        for form in ("constant", "common", "group"):
            m = Scores(papers, form)
            q, ll = m.fit(None if form == "constant" else np.concatenate([fits["constant"][1], np.zeros(m.extra)]))
            cov = m.hessian(q)
            fits[form] = (m, q, ll)
            row = dict(year=y, form=form, papers=len(papers), decided=int(papers["decided"].sum()), loglik=ll, log_ratio=m.log_ratio(q),
                       se=delta_se(m.log_ratio, q, cov))
            if form != "constant":
                row["lr_p"] = chi2.sf(2 * (ll - fits["constant"][2]), m.extra)
                row["gamma_0"], row["gamma_1"] = m.unpack(q)[2]
                row["gamma_0_se"] = float(np.sqrt(cov[-m.extra, -m.extra]))
            rows.append(row)
            if y in MAIN:
                f = predictive_flip(m, q, decided[decided["year"] == y])
                u = unanimity(m, q, papers)
                for k in (0, 1):
                    checks.append(dict(year=y, form=form, group=k, papers=f[k][2], split_half=f[k][0],
                                       model=f[k][1], all_equal_observed=u[k][0], all_equal_model=u[k][1]))
        print("spread", y, flush=True)
    rows, checks = pd.DataFrame(rows), pd.DataFrame(checks)
    pooled = []
    for name, years in (("H2 years", EARLY + MAIN), ("2017-2020", EARLY), ("2021-2025", MAIN)):
        for form, t in rows[rows["year"].isin(years)].groupby("form"):
            w = t["decided"].to_numpy(float)  # the weights of the registered pooling
            est = np.average(t["log_ratio"], weights=w)
            se = np.sqrt((w ** 2 * t["se"] ** 2).sum()) / w.sum()
            pooled.append(dict(year=name, form=form, papers=int(w.sum()), log_ratio=est, se=se,
                               low=est - 1.96 * se, high=est + 1.96 * se, p=2 * norm.sf(abs(est / se))))
    c = checks.assign(w=checks["papers"])
    total = c.groupby(["form", "group"]).apply(
        lambda t: pd.Series({k: np.average(t[k], weights=t["w"]) for k in
                             ["split_half", "model", "all_equal_observed", "all_equal_model"]}
                            | {"papers": t["papers"].sum()}), include_groups=False).reset_index().assign(year="2021-2025")
    return pd.concat([rows, pd.DataFrame(pooled)], ignore_index=True), pd.concat([checks, total], ignore_index=True)


# ---------- one-step bootstrap against full refits ----------

def newton(known, draws, seed=0):
    rng = np.random.default_rng(seed)
    rows, pooled = [], []
    years = EARLY + MAIN
    fitted = {}
    for y in years:
        p = summarise(known[known["year"] == y])
        _, x, influence, _ = fit_scores(p)
        m = Scores(p, "constant")
        tight, _ = m.fit(x, gtol=1e-6)
        index = [m.data[k][1].ravel() for k in (0, 1)]
        fitted[y] = (m, x, influence, tight, index)
    for i in range(draws):
        one = []
        for y in years:
            m, x, influence, tight, index = fitted[y]
            n = len(m.p)
            w = np.bincount(rng.integers(0, n, n), minlength=n).astype(float)
            step = (x + (w - 1) @ influence)[m.cats + 2]
            freq = [np.bincount(index[k], w[m.g == k], len(m.data[k][0])) for k in (0, 1)]
            full, _ = m.fit(tight, freq=freq, gtol=1e-6)
            one.append((step, full[m.cats + 2], w[~m.p["withdrawn"].to_numpy(bool)].sum()))
            rows.append(dict(draw=i, year=y, one_step=step, full=full[m.cats + 2], point=x[m.cats + 2],
                             point_tight=tight[m.cats + 2]))
        w = [t[2] for t in one]
        pooled.append(dict(draw=i, year="H2 years", one_step=np.average([t[0] for t in one], weights=w),
                           full=np.average([t[1] for t in one], weights=w)))
        print("newton draw", i, flush=True)
    t = pd.concat([pd.DataFrame(rows), pd.DataFrame(pooled)], ignore_index=True)
    summary = t.groupby("year", sort=False).apply(lambda s: pd.Series(dict(
        draws=len(s), sd_one_step=s["one_step"].std(), sd_full=s["full"].std(),
        mean_one_step=s["one_step"].mean(), mean_full=s["full"].mean(),
        mean_abs_difference=(s["one_step"] - s["full"]).abs().mean(),
        correlation=np.corrcoef(s["one_step"], s["full"])[0, 1],
        point=s["point"].iloc[0] if "point" in s and s["point"].notna().any() else np.nan,
        point_tight=s["point_tight"].iloc[0] if s["point_tight"].notna().any() else np.nan)),
        include_groups=False).reset_index()
    return t, summary


if __name__ == "__main__":
    test = "test" in sys.argv[1:]
    boot = next((int(x) for x in sys.argv[1:] if x.isdigit()), 2000)
    d = real_papers()
    known, decided = split(d)
    out = OUT / "test" if test else OUT
    out.mkdir(parents=True, exist_ok=True)
    jobs = sys.argv[1:] and [a for a in sys.argv[1:] if a in ("cluster", "benchmark", "spread", "newton")]
    jobs = jobs or ["cluster", "benchmark", "spread", "newton"]
    if "spread" in jobs:
        a, b = spread(known, decided)
        a.round(6).to_csv(out / "h2_varying_spread.csv", index=False)
        b.round(6).to_csv(out / "h2_predictive_check.csv", index=False)
    if "cluster" in jobs:
        cluster(known, decided, boot).round(6).to_csv(out / "cluster_bootstrap_h2_h3.csv", index=False)
    if "benchmark" in jobs:
        benchmark(known, decided, outer=max(boot // 40, 5)).round(6).to_csv(out / "h3_benchmark_uncertainty.csv", index=False)
    if "newton" in jobs:
        t, s = newton(known, max(boot // 20, 5))
        t.round(6).to_csv(out / "one_step_vs_refit_draws.csv", index=False)
        s.round(6).to_csv(out / "one_step_vs_refit.csv", index=False)
