"""Run the planned analysis on made-up papers whose true answer is known.

Score scales, cutpoints, numbers of reviews and decision rules come from all real papers of each
year together. The group label is random, with the real share of first-time papers of that year
(results/group_sizes.csv), and the differences between groups are invented here.
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

import dataset
from reviews import RESULTS
from matched_scores import matched_gap, noise_only_gap, score_models
from flip_analysis import committee_model, fit_rule, fit_scores, split_half, summarise, unpack

SEED = 20261216
WORKERS = int(os.environ.get("WORKERS", os.cpu_count() or 1))
MAIN, EARLY = [2021, 2022, 2023, 2024, 2025], [2017, 2018, 2019, 2020]
SCENARIOS = {  # shift of paper quality, ratio of reviewer spread, shift of the rule
    "no difference": (0, 1, 0),
    "lower scores only": (-.4, 1, 0),
    "wider spread only": (0, 1.2, 0),
    "stricter chair only": (0, 1, -.7),
    "all three": (-.4, 1.2, -.7),
}


def templates():
    d = dataset.load_shared()
    d = d[d["decided"]]
    share = pd.read_csv(RESULTS / "group_sizes.csv", index_col="year")["first_time_share"]
    out = {}
    rng = np.random.default_rng(SEED)
    for y in EARLY + MAIN:
        p = summarise(d[d["year"] == y])
        p["group"] = rng.integers(0, 2, len(p))  # random halves: both describe all papers
        values, x, _, _ = fit_scores(p)
        rule = fit_rule(p["mean"].to_numpy(), p["sd"].to_numpy(), np.zeros(len(p)),
                        p["accepted"].to_numpy(float))
        cuts, groups = unpack(x, len(values))
        out[y] = dict(values=values, cuts=cuts, sigma=groups[0][1], rule=rule, n=p["n"].to_numpy(), share=share[y])
    return out


def make(temp, years, scenario, rng, copies=1):
    shift, ratio, chair = SCENARIOS[scenario]
    frames = []
    for y in years:
        t = temp[y]
        n = np.tile(t["n"], copies)
        g = (rng.random(len(n)) < t["share"]).astype(int)
        theta = g * shift + t["sigma"] * rng.normal(size=len(n))
        latent = np.repeat(theta, n) + np.repeat(np.where(g, ratio, 1.0), n) * rng.normal(size=n.sum())
        scores = np.split(t["values"][np.searchsorted(t["cuts"], latent)], np.cumsum(n)[:-1])
        f = summarise(pd.DataFrame(dict(year=y, scores=scores, group=g, withdrawn=False)))
        z = t["rule"][0] + t["rule"][1] * f["mean"] + t["rule"][2] * f["sd"] + chair * g
        f["accepted"] = rng.random(len(f)) < 1 / (1 + np.exp(-z))
        frames.append(f)
    return pd.concat(frames, ignore_index=True)


def one(job):
    temp, method, scenario, rep, boot = job
    rng = np.random.default_rng([SEED, rep, list(SCENARIOS).index(scenario), method == "split"])
    if method == "split":
        t = split_half(make(temp, MAIN, scenario, rng), MAIN, boot, rep)
    else:
        t = committee_model(make(temp, EARLY, scenario, rng), EARLY, boot, rep)
    t = t[t["year"] == "pooled"]
    return t.assign(method=method, scenario=scenario, rep=rep)


def truth(job):
    temp, method, scenario = job
    rng = np.random.default_rng([SEED, 999, list(SCENARIOS).index(scenario)])
    if method == "split":
        t = split_half(make(temp, MAIN, scenario, rng, 20), MAIN, 2, 0)
    else:
        t = committee_model(make(temp, EARLY, scenario, rng, 40), EARLY, 2, 0)
    t = t[t["year"] == "pooled"]
    return t[["quantity", "estimate"]].rename(columns=dict(estimate="truth")).assign(
        method=method, scenario=scenario)


def matched(job):
    temp, scenario, rep, boot = job
    rng = np.random.default_rng([SEED, rep, 7, list(SCENARIOS).index(scenario)])
    d = make(temp, MAIN, scenario, rng)
    est, low, high, _ = matched_gap(d, boot=boot)
    return dict(scenario=scenario, estimate=est, detected=low > 0 or high < 0,
                noise_only=noise_only_gap(d, score_models(d), reps=2) if rep < 4 else np.nan)


def save_part(rows, name, part):
    folder = RESULTS / "parts"
    folder.mkdir(parents=True, exist_ok=True)
    rows.to_csv(folder / f"{name}_{part}.csv", index=False)
    print(rows.drop(columns="rep", errors="ignore").describe().round(4).to_string())


def join_parts(name):
    files = sorted((RESULTS / "parts").glob(f"{name}_*.csv"))
    r = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    assert not r.duplicated(["scenario", "rep"]).any()
    return r


def false_alarms(part, parts=4, reps=400, boot=2000):
    """How often the matched-score interval excludes zero when there is no difference. The datasets
    are shared out over several machines; part counts from 0."""
    temp = templates()
    todo = range(1000 + part, 1000 + reps, parts)
    with ProcessPoolExecutor(WORKERS) as ex:
        m = pd.DataFrame(ex.map(matched, [(temp, "no difference", r, boot) for r in todo]))
    save_part(m.assign(rep=list(todo)).drop(columns="noise_only"), "false_alarms", part)


def join():
    """Put the parts of false_alarms and common_rule_test together."""
    m = join_parts("false_alarms").groupby("scenario", sort=False).agg(
        reps=("estimate", "size"), estimate=("estimate", "mean"), sd=("estimate", "std"),
        detected=("detected", "mean")).reset_index()
    m.round(4).to_csv(RESULTS / "synthetic_check_false_alarms.csv", index=False)
    print(m.round(4).to_string(index=False))
    r = join_parts("common_rule")
    truth = r[r["rep"] < 0].set_index("scenario")["estimate"]
    r = r[r["rep"] >= 0].copy()
    r["truth"] = r["scenario"].map(truth)
    r["covered"] = (r["low"] <= r["truth"]) & (r["truth"] <= r["high"])
    r["detected"] = (r["low"] > 0) | (r["high"] < 0)
    m = r.groupby("scenario", sort=False).agg(reps=("rep", "size"), truth=("truth", "first"), estimate=("estimate", "mean"),
                                              sd=("estimate", "std"), covered=("covered", "mean"),
                                              detected=("detected", "mean")).reset_index()
    m.round(4).to_csv(RESULTS / "synthetic_check_common_rule.csv", index=False)
    print(m.round(4).to_string(index=False))


def with_prestige(job):
    """Matched-score gap with prestige as a control. Prestige is drawn with its real share in each
    group and year, and papers of the top 25 are accepted 1.6 points more often at the same scores,
    the largest published gap. shift is the group's own effect on the decision rule (log odds)."""
    temp, sizes, shift, rep, boot = job
    rng = np.random.default_rng([SEED, rep, 11, int(-shift * 100)])
    d = make(temp, MAIN, "no difference", rng)
    d["prestige"] = "other"
    for (y, g), i in d.groupby(["year", "group"]).groups.items():
        d.loc[i, "prestige"] = rng.choice(sizes.columns, len(i), p=sizes.loc[(y, g)])
    z = np.zeros(len(d))
    for y in MAIN:
        r = temp[y]["rule"]
        z += (d["year"] == y) * (r[0] + r[1] * d["mean"] + r[2] * d["sd"])
    z += shift * d["group"] + .22 * (d["prestige"] == "top25")
    d["accepted"] = rng.random(len(d)) < 1 / (1 + np.exp(-z))
    out = dict(shift=shift)
    for name, controls in (("without control", ()), ("with prestige", ("prestige",))):
        est, low, high, _ = matched_gap(d, controls, boot=boot)
        out |= {f"{name}, estimate": est, f"{name}, detected": low > 0 or high < 0}
    for k in sizes.columns:
        out[f"within {k}, estimate"] = matched_gap(d[d["prestige"] == k], boot=2)[0]
    return out


def prestige_test(reps=200, boot=200):
    temp = templates()
    t = pd.read_csv(RESULTS / "prestige_sizes.csv")
    t["group"] = (t["group"] == "first_time").astype(int)
    t = t.set_index(["year", "group"])[["industry", "other", "top25"]]
    sizes = t.div(t.sum(axis=1), axis=0)
    with ProcessPoolExecutor(WORKERS) as ex:
        m = pd.DataFrame(ex.map(with_prestige, [(temp, sizes, s, r, boot) for s in (0, -.15, -.3) for r in range(reps)]))
    m = m.groupby("shift").agg(["mean", "std"]).T.round(4)
    m.to_csv(RESULTS / "synthetic_check_prestige.csv")
    print(m.to_string())


def with_controls(job):
    """H3 with all controls. Each control is drawn with its real shares in every group and year.
    Papers of the top 25 and papers with a preprint are accepted more often at the same scores, and
    so are papers of some areas. shift is the group's own effect on the decision (log odds)."""
    temp, sizes, shift, rep, boot = job
    rng = np.random.default_rng([SEED, rep, 17, int(-shift * 100)])
    d = make(temp, MAIN, "no difference", rng)
    z = shift * d["group"].to_numpy(float)
    for y in MAIN:
        r = temp[y]["rule"]
        z += (d["year"] == y) * (r[0] + r[1] * d["mean"] + r[2] * d["sd"])
    for c, x in sizes.groupby("control"):
        d[c] = ""
        for (y, g), i in d.groupby(["year", "group"]).groups.items():
            t = x[(x["year"] == y) & (x["group"] == g)]
            d.loc[i, c] = rng.choice(t["level"].to_numpy(str), len(i), p=t["papers"] / t["papers"].sum())
    area = {a: e for a, e in zip(sorted(d["primary_area"].unique()), rng.normal(0, .3, d["primary_area"].nunique()))}
    area["none"] = 0
    z += .22 * (d["prestige"] == "top25") + .3 * (d["preprint"] == "yes") + d["primary_area"].map(area)
    d["accepted"] = rng.random(len(d)) < 1 / (1 + np.exp(-z))
    out = dict(scenario=f"shift {shift}", rep=rep)
    for name, controls in (("without controls", ()), ("with controls", ("prestige", "preprint", "primary_area"))):
        est, low, high, se = matched_gap(d, controls, boot=boot)
        out |= {f"{name}, estimate": est, f"{name}, se": se, f"{name}, detected": float(low > 0 or high < 0)}
    return out


def controls_test(part, parts=4, reps=200, boot=200):
    sizes = pd.read_csv(RESULTS / "control_sizes.csv", keep_default_na=False)
    sizes = sizes[~sizes["level"].eq("unknown")].assign(group=lambda t: (t["group"] == "first_time").astype(int))
    temp = templates()
    jobs = [(temp, sizes, s, r, boot) for s in (0, -.3) for r in range(part, reps, parts)]
    with ProcessPoolExecutor(WORKERS) as ex:
        save_part(pd.DataFrame(ex.map(with_controls, jobs)), "controls", part)


def join_controls():
    r = join_parts("controls")
    m = r.drop(columns="rep").groupby("scenario", sort=False).agg(["mean", "std"]).T
    m.loc[("datasets", ""), :] = r.groupby("scenario").size()
    m.round(4).to_csv(RESULTS / "synthetic_check_controls.csv")
    print(m.round(4).to_string())


def common_rule(job):
    """Headline gap when both groups share one rule per year, next to its true value."""
    from sensitivity import flip_gap
    temp, scenario, rep, boot = job
    copies = 20 if rep < 0 else 1
    d = make(temp, MAIN, scenario, np.random.default_rng([SEED, abs(rep), 13, copies, list(SCENARIOS).index(scenario)]),
             copies).assign(decided=True)
    t = flip_gap(d, with_group=False, boot=2 if rep < 0 else boot)
    t = t[(t["year"] == "pooled") & (t["quantity"] == "gap")].iloc[0]
    return dict(scenario=scenario, rep=rep, estimate=t["estimate"], low=t["low"], high=t["high"])


def common_rule_test(part, reps=200, boot=200):
    """part: position of the scenario in SCENARIOS."""
    temp, scenario = templates(), list(SCENARIOS)[part]
    with ProcessPoolExecutor(WORKERS) as ex:
        r = pd.DataFrame(ex.map(common_rule, [(temp, scenario, i, boot) for i in (-1, *range(reps))]))
    save_part(r, "common_rule", part)


def main_test(reps=400, boot=500):
    """How often the 95% interval of the headline gap (2021-2025) excludes zero with equal groups,
    and how often the 90% interval lies inside -3 to +3 points."""
    temp = templates()
    with ProcessPoolExecutor(WORKERS) as ex:
        r = pd.concat(ex.map(one, [(temp, "split", "no difference", 2000 + i, boot) for i in range(reps)]))
    r = r[r["quantity"] == "gap"]
    m = pd.DataFrame([dict(reps=len(r), estimate=r["estimate"].mean(), sd=r["estimate"].std(), mean_se=r["se"].mean(),
                           detected=((r["low"] > 0) | (r["high"] < 0)).mean(),
                           within3=((r["low90"] > -.03) & (r["high90"] < .03)).mean())])
    m.round(4).to_csv(RESULTS / "synthetic_check_main_test.csv", index=False)
    print(m.round(4).to_string(index=False))


def main(reps=60, boot=120):
    temp = templates()
    with ProcessPoolExecutor(WORKERS) as ex:
        m = pd.DataFrame(ex.map(matched, [(temp, s, r, 200) for s in SCENARIOS for r in range(reps)]))
    m = m.groupby("scenario", sort=False).agg(
        estimate=("estimate", "mean"), sd=("estimate", "std"), detected=("detected", "mean"),
        noise_only=("noise_only", "mean")).reset_index()
    RESULTS.mkdir(exist_ok=True)
    m.round(4).to_csv(RESULTS / "synthetic_check_matched_scores.csv", index=False)
    print(m.round(4).to_string(index=False), flush=True)
    pairs = [(m, s) for m in ("split", "model") for s in SCENARIOS]
    with ProcessPoolExecutor(WORKERS) as ex:
        true = pd.concat(ex.map(truth, [(temp, m, s) for m, s in pairs]))
        print("truth done", flush=True)
        runs = pd.concat(ex.map(one, [(temp, m, s, r, boot) for m, s in pairs for r in range(reps)]))
    r = runs.merge(true, on=["method", "scenario", "quantity"])
    r["covered"] = (r["low"] <= r["truth"]) & (r["truth"] <= r["high"])
    r["detected"] = (r["low"] > 0) | (r["high"] < 0)
    r["within3"] = (r["low90"] > -.03) & (r["high90"] < .03)
    out = r.groupby(["method", "scenario", "quantity"], sort=False).agg(
        truth=("truth", "first"), mean_estimate=("estimate", "mean"), sd_estimate=("estimate", "std"),
        mean_se=("se", "mean"), covered=("covered", "mean"), detected=("detected", "mean"),
        within3=("within3", "mean")).reset_index()
    out = out[~out["quantity"].str.startswith("flip_")]
    RESULTS.mkdir(exist_ok=True)
    out.round(4).to_csv(RESULTS / "synthetic_check.csv", index=False)
    print(out.round(4).to_string(index=False))


if __name__ == "__main__":
    if sys.argv[1:2] == ["false_alarms"]:
        false_alarms(*map(int, sys.argv[2:]))
    elif sys.argv[1:2] == ["prestige_test"]:
        prestige_test(*map(int, sys.argv[2:]))
    elif sys.argv[1:2] == ["common_rule_test"]:
        common_rule_test(*map(int, sys.argv[2:]))
    elif sys.argv[1:2] == ["controls_test"]:
        controls_test(*map(int, sys.argv[2:]))
    elif sys.argv[1:2] == ["join_controls"]:
        join_controls()
    elif sys.argv[1:2] == ["join"]:
        join()
    elif sys.argv[1:2] == ["main_test"]:
        main_test(*map(int, sys.argv[2:]))
    else:
        main(*map(int, sys.argv[1:]))
