"""Main analysis, sections 5 and 6 of the registration. 2027 is added when its decisions are public.

python src/main_analysis.py [bootstrap samples]         labels are random; a test of the code
python src/main_analysis.py real [bootstrap samples]    real labels, only after registration
python src/main_analysis.py real first [...]            the first run on 2024-2025 (section 5.7)

Changes after registration (docs/changes-after-registration.md): the first run covers 2024-2025 only;
the noise-only gap comes from the score model of section 5.2 with the papers and controls of each H3
result; H3 is also shown for papers with at least 4 scores and with its one-sided p-value; the check of
the score model against split-half (section 5.2) is computed; the run for H2 keeps only the spread
ratio, since no other number is pooled across 2017-2020 and 2021-2025.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

from analysis_data import CLOUD, MAIN, losses, random_labels, real_papers
from flip_analysis import committee_model, split_half
from matched_scores import matched_gap, noise_only_gap, score_models
from sensitivity import flip_gap, levels

EARLY = [2017, 2018, 2019, 2020]
CONTROLS = ("prestige", "preprint", "primary_area")
FEATURES = ["score_band", "primary_area", "authors", "prestige", "preprint"]


def excludes_zero(t):
    return bool(t["low"] > 0 or t["high"] < 0)


def pooled_gap(t):
    return t[(t["year"] == "pooled") & (t["quantity"] == "gap")].iloc[0]


def analyse(d, main, early, boot, later=([2026],)):
    known = d[d["label"].isin(["first_time", "experienced"]) & ~d["desk_rejected"]]
    decided = known[known["decided"]]
    flips, accept, tests = [], [], {}
    periods = [(main, "main years")] + [(list(y), str(y[0])) for y in later]

    # 5.1 and 5.3: split-half, one rule per group (main) and one rule for both groups
    for years, name in periods:
        x = decided[decided["year"].isin(years)]
        own, shared = split_half(x, years, boot), flip_gap(x, years, with_group=False, boot=boot)
        flips += [own.assign(method="split-half", period=name),
                  shared.assign(method="split-half, one rule for both groups", period=name)]
        if years == main:
            a, b = pooled_gap(own), pooled_gap(shared)
            tests["H1 supported"] = excludes_zero(a) and excludes_zero(b) and a["estimate"] * b["estimate"] > 0
            tests["similar"] = all(t["low90"] > -.03 and t["high90"] < .03 for t in (a, b))
        print(name, "split-half done", flush=True)

    # 5.2 and 5.4: simulated pairs and reviewer spread
    for years, name in [(early, "2017-2020"), periods[0], (early + main, "H2 years"), *periods[1:]]:
        if years:
            t = committee_model(known[known["year"].isin(years)], years, boot).assign(
                method="simulated pairs", period=name)
            if name == "H2 years":
                t = t[(t["year"] == "pooled") & (t["quantity"] == "log_spread")]
            flips.append(t)
            print(name, "simulated pairs done", flush=True)
    flips = pd.concat(flips, ignore_index=True)

    # 5.2: score model against split-half in 2021-2025; more than 3 points apart makes the
    # simulated pairs of 2017-2020 and 2027 exploratory
    pooled = flips[(flips["period"] == "main years") & (flips["year"] == "pooled") & (flips["quantity"] == "gap")]
    model = pooled.loc[pooled["method"] == "simulated pairs", "estimate"].iloc[0]
    for method in ("split-half", "split-half, one rule for both groups"):
        tests[f"model minus {method}"] = model - pooled.loc[pooled["method"] == method, "estimate"].iloc[0]
    tests["simulated pairs exploratory"] = abs(tests["model minus split-half"]) > .03

    # 5.5: acceptance at the same scores, each with the noise-only gap of the same papers and controls
    for years, name in periods:
        x = decided[decided["year"].isin(years)]
        models = score_models(known[known["year"].isin(years)])
        versions = [(CONTROLS, x[x["prestige"] != "unknown"], "all decided papers"), ((), x, "all decided papers")]
        if name == "main years":
            versions.append((CONTROLS, x[(x["prestige"] != "unknown") & (x["n"] >= 4)], "at least 4 scores (added)"))
        for controls, y, sample in versions:
            est, low, high, se = matched_gap(y, controls, boot=boot)
            accept.append(dict(period=name, controls=", ".join(controls) or "none", papers=sample, estimate=est,
                               low=low, high=high, se=se, noise_only=noise_only_gap(y, models, controls),
                               first_time=int(y["group"].sum()), experienced=int((y["group"] == 0).sum())))
        print(name, "acceptance done", flush=True)
    accept = pd.DataFrame(accept)

    # 5.6: Holm over H2 and H3 (main years, with controls)
    spread = flips[(flips["period"] == "H2 years") & (flips["year"] == "pooled") & (flips["quantity"] == "log_spread")].iloc[0]
    h3 = accept.iloc[0]
    p = {"H2": 2 * norm.sf(abs(spread["estimate"] / spread["se"])), "H3": 2 * norm.sf(abs(h3["estimate"] / h3["se"]))}
    first, second = sorted(p, key=p.get)
    passed = {first: p[first] < .025, second: p[first] < .025 and p[second] < .05}
    tests |= {"p H2": p["H2"], "p H3": p["H3"], "p H3 one-sided": norm.cdf(h3["estimate"] / h3["se"]),
              "H2 supported": passed["H2"],
              "H3 supported": passed["H3"] and h3["estimate"] < 0 and h3["high"] < min(h3["noise_only"], 0)}

    # H4: features
    x = decided[decided["year"].isin(main)].copy()
    x["score_band"] = (np.floor(x["mean"] * 2) / 2).map("{:.1f}".format)
    return dict(flips=flips, acceptance=accept, features=levels(x, FEATURES, main, boot),
                tests=pd.Series(tests, name="result").rename_axis("test").reset_index())


if __name__ == "__main__":
    real, first = "real" in sys.argv[1:], "first" in sys.argv[1:]
    boot = next((int(x) for x in sys.argv[1:] if x.isdigit()), 2000)
    data = real_papers() if real else random_labels()
    out = analyse(data, [2024, 2025] if first else MAIN, [] if first else EARLY, boot, () if first else ([2026],))
    if real and not first:
        if not CLOUD.exists():
            out["losses"] = losses()
    if real:
        folder = Path("results/first_run" if first else "results/main")
        folder.mkdir(parents=True, exist_ok=True)
        for name, t in out.items():
            t.to_csv(folder / f"{name}.csv", index=False)
    for name, t in out.items():
        if name == "flips":
            t = t[(t["year"] == "pooled") & t["quantity"].isin(["gap", "position", "spread", "chair", "log_spread"])]
        print("\n" + name, t.round(4).to_string(index=False), sep="\n")
