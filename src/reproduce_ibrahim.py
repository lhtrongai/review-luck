"""Reproduce the raw acceptance rates near the acceptance line by institution prestige of Ibrahim,
Rahwan and Zaki 2026 (arXiv 2607.26280), section 5.1: in 2021, 55.7% of borderline papers with a
top-25 author were accepted against 45.2% without; 2024: 49.5% against 40.2%; 2025: 48.3% against 44.9%.

Their rules (section 3): papers with at least two scores and an accept or reject decision, withdrawn
and desk-rejected papers left out; reviewer ratings normalized within year and averaged per paper;
the line is the mean score at which a fitted acceptance probability is one half; borderline means
within 0.5 within-year standard deviations of the line. A paper is top-25 if any author is at a
top-25 CSRankings institution; companies and unranked institutions count as not top-25; papers
with no known institution are left out.

Not stated by them and chosen here: the logistic model of the line, the standard deviation of single
ratings as the unit (variant: of the paper means), papers withdrawn after the decision left out
(variant: kept). Our top-25 list is CSRankings 2016-2026 read in December 2026; theirs is not given.
Writes results/reproduce_ibrahim.csv. Only prestige is used, not author experience.
"""
import numpy as np
import pandas as pd
from scipy.stats import beta

import dataset
from flip_analysis import logistic
from prestige import TOP25, paper_prestige

# The 25 highest ranked US institutions of CSRankings, all areas, 2016-2026, computed from the public
# CSRankings data files (github.com/emeryberger/CSrankings, generated-author-info.csv and
# institutions.csv, read 18 December 2026) with the CSRankings formula; the same computation without
# the US filter gives TOP25 exactly. Their top-25 list is not given, so both are tried.
US_TOP25 = {k: TOP25[k] for k in ["Carnegie Mellon", "UIUC", "UC San Diego", "Georgia Tech", "Washington", "MIT",
                                  "Maryland", "Cornell", "UC Berkeley", "Northeastern", "Michigan", "Stanford",
                                  "Purdue", "NYU"]} | {
    "Wisconsin": ["wisc.edu"], "UT Austin": ["utexas.edu"], "Princeton": ["princeton.edu"], "Penn": ["upenn.edu"],
    "UCLA": ["ucla.edu"], "Columbia": ["columbia.edu"], "USC": ["usc.edu"], "UC Irvine": ["uci.edu"],
    "UMass Amherst": ["umass.edu"], "Chicago": ["uchicago.edu"], "Stony Brook": ["stonybrook.edu", "sunysb.edu"]}
PUBLISHED = {2021: (.557, .452), 2024: (.495, .402), 2025: (.483, .449)}


def interval(k, n):
    """Clopper-Pearson 95% interval."""
    return (beta.ppf(.025, k, n - k + 1) if k else 0.0, beta.ppf(.975, k + 1, n - k) if k < n else 1.0)


def band(p, unit):
    z = p["z"]
    x = np.column_stack([np.ones(len(p)), z.to_numpy()])
    b = logistic(x, p["accepted"].to_numpy(float), ridge=1e-6)
    line = -b[0] / b[1]
    sd = 1.0 if unit == "ratings" else z.std()
    return p[(z - line).abs() <= .5 * sd]


def main():
    d = dataset.load()
    d = d[d["year"].between(2021, 2025) & (d["n"] >= 2) & d["decided"]]
    lists = {"world": paper_prestige(), "US": paper_prestige(US_TOP25)}
    rows = []
    for (ranking, keep_late) in [("world", False), ("world", True), ("US", False)]:
        d["prestige"] = d["paper_id"].map(lists[ranking])
        x = d if keep_late else d[~d["withdrawn_after_decision"]]
        for unit in ("ratings", "paper means"):
            for y, p in x.groupby("year"):
                r = np.concatenate(p["scores"].to_list())
                p = p.assign(z=p["scores"].map(lambda s: ((s - r.mean()) / r.std()).mean()))
                b = band(p, unit)
                b = b[b["prestige"] != "unknown"]
                row = dict(year=y, ranking=ranking, unit=unit, withdrawn_after_decision="kept" if keep_late else "left out",
                           borderline=len(b))
                for name, sel in (("top25", b["prestige"] == "top25"), ("not_top25", b["prestige"] != "top25")):
                    k, n = int(b.loc[sel, "accepted"].sum()), int(sel.sum())
                    lo, hi = interval(k, n)
                    row |= {f"{name}_papers": n, f"{name}_rate": k / n, f"{name}_low": lo, f"{name}_high": hi}
                pub = PUBLISHED.get(y, (np.nan, np.nan))
                row |= dict(published_top25=pub[0], published_not_top25=pub[1])
                rows.append(row)
    t = pd.DataFrame(rows)
    t.round(4).to_csv("results/reproduce_ibrahim.csv", index=False)
    print(t.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
