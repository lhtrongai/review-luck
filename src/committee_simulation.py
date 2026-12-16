"""Share of score variance that belongs to the paper, and simulated disagreement between
two committees of k reviewers, next to Tables 1 and 2 of arXiv 2610.06591v2.

Scores follow an ordered probit: latent = theta_i + e, e ~ N(0, 1), theta_i ~ N(0, sigma^2),
with cutpoints for each year. The published fit samples this model by MCMC. Here theta is
integrated out on a grid, the remaining parameters are fitted by maximum likelihood, and their
uncertainty is the normal approximation at the maximum. All papers with scores enter the score
model; only papers with a decision enter the simulation.
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import norm

from reviews import RESULTS, YEARS, accept, fit_rule, load

SEED = 20261216
DRAWS = 1000
NODES = np.linspace(-5, 5, 161)
WEIGHTS = norm.pdf(NODES) / norm.pdf(NODES).sum()
RHO = {2017: (.583, .535, .629), 2018: (.427, .388, .469), 2019: (.481, .449, .510),
       2020: (.439, .413, .463), 2021: (.376, .356, .396), 2022: (.474, .456, .493),
       2023: (.434, .417, .451), 2024: (.410, .397, .423), 2025: (.427, .417, .438)}
DISAGREE = {
    2: {2017: (.230, .192, .270), 2018: (.293, .262, .324), 2019: (.270, .244, .295),
        2020: (.273, .253, .294), 2021: (.281, .246, .316), 2022: (.282, .265, .300),
        2023: (.292, .278, .307), 2024: (.299, .288, .311), 2025: (.303, .293, .313)},
    3: {2017: (.197, .164, .233), 2018: (.251, .224, .280), 2019: (.228, .202, .253),
        2020: (.228, .210, .245), 2021: (.240, .219, .263), 2022: (.249, .233, .264),
        2023: (.257, .244, .272), 2024: (.264, .252, .274), 2025: (.267, .258, .277)},
    4: {2017: (.177, .143, .211), 2018: (.222, .195, .250), 2019: (.200, .175, .223),
        2020: (.196, .180, .211), 2021: (.216, .199, .235), 2022: (.224, .209, .240),
        2023: (.233, .219, .247), 2024: (.238, .228, .250), 2025: (.242, .233, .251)},
}
FLIP_ACCEPTED = {2017: (.307, .244, .381), 2018: (.369, .319, .427), 2019: (.369, .307, .439),
                 2020: (.447, .381, .512), 2021: (.479, .427, .538), 2022: (.352, .325, .380),
                 2023: (.376, .351, .400), 2024: (.405, .383, .426), 2025: (.384, .368, .401)}


def unpack(p):
    sigma = np.exp(p[0])
    cuts = p[1] + np.concatenate([[0], np.cumsum(np.exp(p[2:]))])
    return sigma, cuts


def category_probs(p):
    """Probability of each score category at each grid node."""
    sigma, cuts = unpack(p)
    cdf = norm.cdf(cuts[None, :] - sigma * NODES[:, None])
    cdf = np.column_stack([np.zeros(len(NODES)), cdf, np.ones(len(NODES))])
    return np.clip(np.diff(cdf, axis=1), 1e-300, None)


def fit_scores(counts, freq):
    """counts: score patterns x categories; freq: papers with that pattern."""
    def loss(p):
        ll = counts @ np.log(category_probs(p)).T + np.log(WEIGHTS)
        top = ll.max(1)
        return -(freq * (top + np.log(np.exp(ll - top[:, None]).sum(1)))).sum()

    share = (freq @ counts) / (freq @ counts).sum()
    cuts = norm.ppf(np.cumsum(share)[:-1]) * 1.3
    start = np.concatenate([[np.log(0.85), cuts[0]], np.log(np.diff(cuts))])
    r = minimize(loss, start, method="BFGS", options=dict(gtol=1e-2, maxiter=500))
    h, m = 1e-3, len(start)
    E = np.eye(m) * h
    H = np.array([[(loss(r.x + E[i] + E[j]) - loss(r.x + E[i] - E[j])
                    - loss(r.x - E[i] + E[j]) + loss(r.x - E[i] - E[j])) / (4 * h * h)
                   for j in range(m)] for i in range(m)])
    return r.x, np.linalg.inv((H + H.T) / 2)


def main():
    rng = np.random.default_rng(SEED)
    d = load()
    decided = d[~d["withdrawn"]].reset_index(drop=True)
    rules = [fit_rule(decided.iloc[rng.integers(0, len(decided), len(decided))]) for _ in range(DRAWS)]
    rows_rho, rows_dis = [], []
    for year in YEARS:
        g = d[d["year"] == year].reset_index(drop=True)
        values = np.unique(np.concatenate(g["scores"].to_list()))
        paper_counts = np.array([[(s == v).sum() for v in values] for s in g["scores"]], float)
        patterns, index, freq = np.unique(paper_counts, axis=0, return_inverse=True, return_counts=True)
        best, cov = fit_scores(patterns, freq)
        params = rng.multivariate_normal(best, cov, DRAWS)
        s2 = np.exp(2 * params[:, 0])
        rho = s2 / (1 + s2)
        pub = RHO[year]
        rows_rho.append(dict(year=year, papers=len(g), rho=rho.mean(), low=np.percentile(rho, 2.5),
                             high=np.percentile(rho, 97.5), published=pub[0], published_low=pub[1],
                             published_high=pub[2], difference=rho.mean() - pub[0],
                             inside=pub[1] <= rho.mean() <= pub[2]))
        idx = index.ravel()[~g["withdrawn"].to_numpy()]
        dis = {k: np.empty(DRAWS) for k in DISAGREE}
        flip = {k: np.empty(DRAWS) for k in DISAGREE}
        for b in range(DRAWS):
            probs = category_probs(params[b])
            ll = patterns @ np.log(probs).T + np.log(WEIGHTS)
            post = np.exp(ll - ll.max(1, keepdims=True)).cumsum(1)
            post /= post[:, -1:]
            node = (post[idx] < rng.random((len(idx), 1))).sum(1)
            cdf = probs.cumsum(1)[node]
            for k in DISAGREE:
                u = rng.random((len(idx), 2 * k, 1))
                cat = np.minimum((cdf[:, None, :] < u).sum(-1), len(values) - 1)
                s = values[cat].reshape(len(idx), 2, k)
                yes = accept(s.mean(-1), s.std(-1, ddof=1), rules[b], year)
                diff = yes[:, 0] != yes[:, 1]
                dis[k][b] = diff.mean()
                flip[k][b] = diff[yes[:, 0]].mean()
        for k in DISAGREE:
            pub = DISAGREE[k][year]
            row = dict(year=year, k=k, papers=len(idx), disagreement=dis[k].mean(),
                       low=np.percentile(dis[k], 2.5), high=np.percentile(dis[k], 97.5),
                       published=pub[0], published_low=pub[1], published_high=pub[2],
                       difference=dis[k].mean() - pub[0], inside=pub[1] <= dis[k].mean() <= pub[2],
                       flip_accepted=flip[k].mean())
            if k == 2:
                row["flip_accepted_published"] = FLIP_ACCEPTED[year][0]
            rows_dis.append(row)
        print(year, "done", flush=True)
    r, t = pd.DataFrame(rows_rho), pd.DataFrame(rows_dis)
    RESULTS.mkdir(exist_ok=True)
    r.round(4).to_csv(RESULTS / "paper_share_vs_published.csv", index=False)
    t.round(4).to_csv(RESULTS / "simulated_disagreement_vs_published.csv", index=False)
    print(r.round(3).to_string(index=False))
    print(t.sort_values(["k", "year"]).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
