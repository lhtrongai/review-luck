"""Split-half disagreement per year, next to Table 3 of arXiv 2610.06591v2.

Papers with a decision and at least four scores. Two disjoint pairs of reviewers
are compared under the same decision rule. Two versions are reported:
  random: 200 random splits, as published;
  exact:  average over every possible pair of disjoint pairs.
"""
from itertools import combinations

import numpy as np
import pandas as pd

from reviews import RESULTS, YEARS, accept, fit_rule, load

SEED = 20261216
REPS = 200
BOOT = 2000
PUBLISHED = {  # year: (papers, estimate, low, high)
    2017: (44, 0.284, 0.167, 0.394), 2018: (18, 0.296, 0.147, 0.467),
    2019: (76, 0.319, 0.241, 0.405), 2020: (158, 0.297, 0.236, 0.359),
    2021: (2074, 0.264, 0.249, 0.281), 2022: (2076, 0.288, 0.272, 0.303),
    2023: (2632, 0.290, 0.277, 0.305), 2024: (4335, 0.300, 0.288, 0.312),
    2025: (7327, 0.307, 0.298, 0.316), "pooled": (18740, 0.296, 0.291, 0.301),
}


def pair_decision(a, b, rule, year):
    return accept((a + b) / 2, np.abs(a - b) / np.sqrt(2), rule, year)


def disjoint_pairs(n):
    out = []
    for four in combinations(range(n), 4):
        w, x, y, z = four
        out += [(w, x, y, z), (w, y, x, z), (w, z, x, y)]
    return np.array(out)


def flips(papers, rule, rng):
    exact = np.empty(len(papers))
    random = np.empty(len(papers))
    for (year, n), g in papers.groupby(["year", "n"]):
        s = np.stack(g["scores"].to_list())
        q = disjoint_pairs(n)
        exact[g.index] = (pair_decision(s[:, q[:, 0]], s[:, q[:, 1]], rule, year)
                          != pair_decision(s[:, q[:, 2]], s[:, q[:, 3]], rule, year)).mean(1)
        order = rng.random((len(s), REPS, n)).argsort(-1)[:, :, :4]
        t = np.take_along_axis(s[:, None, :], order, -1)
        random[g.index] = (pair_decision(t[..., 0], t[..., 1], rule, year)
                           != pair_decision(t[..., 2], t[..., 3], rule, year)).mean(1)
    return random, exact


def interval(x, rng):
    m = np.array([x[rng.integers(0, len(x), len(x))].mean() for _ in range(BOOT)])
    return np.percentile(m, [2.5, 97.5])


def main():
    rng = np.random.default_rng(SEED)
    d = load()
    decided = d[~d["withdrawn"]]
    rule = fit_rule(decided)
    print(f"decided papers {len(decided)}, slope of mean {rule[0]:.4f}, slope of sd {rule[1]:.4f}")
    p = decided[decided["n"] >= 4].reset_index(drop=True)
    p["random"], p["exact"] = flips(p, rule, rng)
    rows = []
    for key in YEARS + ["pooled"]:
        g = p if key == "pooled" else p[p["year"] == key]
        n_pub, est, lo, hi = PUBLISHED[key]
        a, b = interval(g["random"].to_numpy(), rng)
        rows.append(dict(year=key, papers=len(g), papers_published=n_pub,
                         random=g["random"].mean(), low=a, high=b, exact=g["exact"].mean(),
                         published=est, published_low=lo, published_high=hi,
                         difference=g["random"].mean() - est,
                         inside=lo <= g["random"].mean() <= hi))
    t = pd.DataFrame(rows)
    RESULTS.mkdir(exist_ok=True)
    t.round(4).to_csv(RESULTS / "split_half_vs_published.csv", index=False)
    print(t.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
