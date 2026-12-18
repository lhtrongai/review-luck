"""Checks added after the blind review of the results (18 December 2026). All exploratory or
descriptive; none changes a registered test. Listed in docs/changes-after-registration.md, item 3.

python src/review_checks.py local          descriptive tables, light (results/review_checks/)
python src/review_checks.py cloud [boot]   acceptance at the same scores and the score model on the
                                           split-half papers, with bootstraps (run in the cloud)
python src/review_checks.py test           the cloud part on random labels with few draws

Local part:
  describe       acceptance rate, mean score and distance to the acceptance line by year and group,
                 for decided, withdrawn and desk-rejected papers
  bands          flip probability by distance to each year's acceptance line, 2021-2025
  ceiling        mean flip = 2a(1-a) - 2Var(p) + remainder, a = acceptance chance of one pair
  scales         score values used in each year
  spread         reviewer SD at the same mean score, by year
  transitions    labels of the registered code against the corrected labels
  preprints      arXiv match by decision and group
  losses         every submission counted in exactly one column
  link_shares    authorships with a DBLP person through the routes the labels use, no title route
  ibrahim        their stated rules with other top-25 lists, and their gap at the same scores
Cloud part:
  noise_only     the noise-only reference when the decision step knows the scores plus k more reviews
  acceptance     H3 with a flexible score function, by preprint, with unknown prestige kept, and
                 without controls on the papers of the main H3 result
  model_check    the score model on the papers of the split-half estimate
"""
import sys
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import pandas as pd

from analysis_data import MAIN, random_labels, real_papers
from flip_analysis import (all_splits, committee_model, dummies, fit_rule, logistic, pool, says_accept,
                           summarise)
from matched_scores import score_models

OUT = Path("results/review_checks")
CONTROLS = ("prestige", "preprint", "primary_area")
GROUPS = {"first_time": 1, "experienced": 0}


def line_of(decided):
    """Mean score at which a logistic fit of the decision on the mean score gives one half."""
    x = np.column_stack([np.ones(len(decided)), decided["mean"].to_numpy()])
    b = logistic(x, decided["accepted"].to_numpy(float), ridge=1e-6)
    return -b[0] / b[1]


def with_distance(d):
    """Distance of each paper's mean score to its year's line, in SD of the paper means of that year
    (decided papers with at least one score)."""
    d = d.copy()
    d["distance"] = np.nan
    for y, p in d[d["decided"] & (d["n"] >= 1)].groupby("year"):
        i = d["year"] == y
        d.loc[i, "distance"] = (d.loc[i, "mean"] - line_of(p)) / p["mean"].std()
    return d


DIST = [-np.inf, -1.5, -1, -.5, 0, .5, 1, np.inf]
DIST_LABELS = ["below -1.5", "-1.5 to -1", "-1 to -0.5", "-0.5 to 0", "0 to 0.5", "0.5 to 1", "above 1"]


def describe(d):
    d = with_distance(d[d["label"].isin(GROUPS)])
    d["state"] = np.select([d["desk_rejected"], d["withdrawn"] & ~d["withdrawn_after_decision"], d["decided"]],
                           ["desk-rejected", "withdrawn before decision", "decided"], "other")
    d["band"] = pd.cut(d["distance"], DIST, labels=DIST_LABELS)
    rows, shares = [], []
    for (y, s, lab), p in d.groupby(["year", "state", "label"]):
        sc = p[p["n"] >= 1]
        rows.append(dict(year=y, state=s, label=lab, papers=len(p), with_scores=len(sc),
                         accepted=p["accepted"].mean() if s == "decided" else np.nan,
                         mean_score=sc["mean"].mean(), q25=sc["mean"].quantile(.25), median=sc["mean"].median(),
                         q75=sc["mean"].quantile(.75), distance=sc["distance"].mean()))
        b = sc["band"].value_counts(normalize=True).reindex(DIST_LABELS, fill_value=0)
        shares.append(dict(year=y, state=s, label=lab, **b.round(4).to_dict()))
    # the same for 2021-2025 together
    m = d[d["year"].isin(MAIN)]
    for (s, lab), p in m.groupby(["state", "label"]):
        sc = p[p["n"] >= 1]
        rows.append(dict(year="2021-2025", state=s, label=lab, papers=len(p), with_scores=len(sc),
                         accepted=p["accepted"].mean() if s == "decided" else np.nan,
                         mean_score=np.nan, q25=np.nan, median=np.nan, q75=np.nan, distance=sc["distance"].mean()))
        b = sc["band"].value_counts(normalize=True).reindex(DIST_LABELS, fill_value=0)
        shares.append(dict(year="2021-2025", state=s, label=lab, **b.round(4).to_dict()))
    return pd.DataFrame(rows).round(4), pd.DataFrame(shares)


def paper_flips(decided):
    """Per paper with at least 4 scores, 2021-2025: flip probability and acceptance chance of one pair,
    with the registered rule (one per year, with group)."""
    out = []
    for y in MAIN:
        d = summarise(decided[decided["year"] == y])
        rule = fit_rule(d["mean"].to_numpy(), d["sd"].to_numpy(), d["group"].to_numpy(float),
                        d["accepted"].to_numpy(float))
        p = d[d["n"] >= 4].reset_index(drop=True)
        s = all_splits(p)
        paper = s[:, 0].astype(int)
        g = p["group"].to_numpy(int)[paper]
        one, two = says_accept(s[:, 1], s[:, 2], rule, g), says_accept(s[:, 3], s[:, 4], rule, g)
        p["flip"] = np.bincount(paper, (one != two) * s[:, 5], len(p))
        p["pair_accepts"] = np.bincount(paper, (one * .5 + two * .5) * s[:, 5], len(p))
        out.append(p)
    return pd.concat(out, ignore_index=True)


def interval(x, boot=1000, seed=0, stat=np.mean):
    rng = np.random.default_rng(seed)
    x = np.asarray(x)
    if not len(x):
        return np.nan, np.nan
    s = [stat(x[rng.integers(0, len(x), len(x))]) for _ in range(boot)]
    return np.percentile(s, 2.5), np.percentile(s, 97.5)


def bands(p, min_cell=20):
    """Flip probability by distance band, tails merged until both groups have min_cell papers. The
    interval is a bootstrap over papers with the rule held fixed."""
    cuts = [-np.inf, -2, -1.5, -1, -.75, -.5, -.25, 0, .25, .5, .75, 1, 1.5, np.inf]
    b = pd.cut(p["distance"], cuts)
    rows = []
    groups = list(b.cat.categories)
    merged, current = [], []
    for c in groups:
        current.append(c)
        sel = b.isin(current)
        if min((sel & (p["group"] == 1)).sum(), (sel & (p["group"] == 0)).sum()) >= min_cell:
            merged.append(current)
            current = []
    if current:
        merged[-1] += current
    for k, cs in enumerate(merged):
        sel = b.isin(cs)
        name = f"{cs[0].left:g} to {cs[-1].right:g}"
        for g in (1, 0):
            x = p.loc[sel & (p["group"] == g), "flip"]
            lo, hi = interval(x, seed=k)
            rows.append(dict(distance=name, group=g, papers=len(x), flip=x.mean(), low=lo, high=hi))
    return pd.DataFrame(rows).round(4)


def ceiling(p, boot=1000, seed=0):
    """Pooled 2021-2025: mean flip, 2a(1-a), 2Var(p) and the remainder (exactly zero for two
    independent pairs). Experienced papers reweighted to the distance bands of first-time papers."""
    rng = np.random.default_rng(seed)

    def parts(q):
        out = {}
        for g in (1, 0):
            x = q[q["group"] == g]
            a, v = x["pair_accepts"].mean(), x["pair_accepts"].var(ddof=0)
            out |= {f"flip_{g}": x["flip"].mean(), f"ceiling_{g}": 2 * a * (1 - a), f"var_term_{g}": 2 * v,
                    f"acceptance_one_pair_{g}": a}
            out[f"remainder_{g}"] = out[f"flip_{g}"] - out[f"ceiling_{g}"] + out[f"var_term_{g}"]
        band = pd.cut(q["distance"], DIST, labels=DIST_LABELS)
        mix = band[q["group"] == 1].value_counts(normalize=True)
        rate = q[q["group"] == 0].groupby(band[q["group"] == 0], observed=False)["flip"].mean()
        out["flip_0_with_mix_of_1"] = float((mix * rate.reindex(mix.index)).sum())
        for k in ("flip", "ceiling", "var_term"):
            out[f"{k}_gap"] = out[f"{k}_1"] - out[f"{k}_0"]
        return out

    point = parts(p)
    rows = [p.iloc[np.concatenate([rng.choice(np.flatnonzero(p["year"] == y), (p["year"] == y).sum())
                                   for y in MAIN])] for _ in range(boot)]
    draws = pd.DataFrame([parts(r) for r in rows])
    return pd.DataFrame([dict(quantity=k, estimate=v, low=draws[k].quantile(.025), high=draws[k].quantile(.975))
                         for k, v in point.items()]).round(4)


def scales(d):
    rows = []
    for y, p in d[d["n"] >= 1].groupby("year"):
        v = np.unique(np.concatenate(p["scores"].to_list()))
        rows.append(dict(year=y, values=" ".join(f"{x:g}" for x in v), count=len(v)))
    return pd.DataFrame(rows)


def ols(X, y):
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b
    bread = np.linalg.pinv(X.T @ X)
    cov = bread @ (X.T * e ** 2) @ X @ bread * len(y) / (len(y) - X.shape[1])
    return b, np.sqrt(np.diag(cov))


def spread(decided):
    """Reviewer SD of papers with at least 4 scores, first-time minus experienced, at the same mean
    score (half-point bands within year), only in bands where both groups have 20 papers."""
    rows = []
    d = decided[decided["n"] >= 4].copy()
    d["band"] = np.floor(d["mean"] * 2) / 2
    for y, p in [*d.groupby("year"), ("2021-2025", d[d["year"].isin(MAIN)])]:
        cell = p.groupby(["year", "band"])["group"].agg(["sum", "size"])
        ok = cell[(cell["sum"] >= 20) & (cell["size"] - cell["sum"] >= 20)].index
        q = p.set_index(["year", "band"]).loc[lambda t: t.index.isin(ok)].reset_index()
        if q["group"].nunique() < 2:
            continue
        cells = pd.get_dummies(q["year"].astype(str) + "_" + q["band"].astype(str)).to_numpy(float)
        b, se = ols(np.column_stack([q["group"].to_numpy(float), cells]), q["sd"].to_numpy())
        base = q.loc[q["group"] == 0, "sd"].mean()
        rows.append(dict(year=y, papers=len(q), first_time=int(q["group"].sum()), sd_experienced=base,
                         difference=b[0], low=b[0] - 1.96 * se[0], high=b[0] + 1.96 * se[0], relative=b[0] / base))
    return pd.DataFrame(rows).round(4)


def transitions(d):
    out = []
    for name, years, min_n in [("2017-2020", [2017, 2018, 2019, 2020], 1), ("2021-2025", MAIN, 4), ("2026", [2026], 4)]:
        x = d[d["year"].isin(years) & d["decided"] & ~d["desk_rejected"] & (d["n"] >= min_n)]
        t = pd.crosstab(x["label_registered"], x["label"]).rename_axis(index="registered code", columns="corrected")
        out.append(t.reset_index().assign(period=name, papers="decided, scores as in the analysis"))
    return pd.concat(out, ignore_index=True).fillna(0)


def preprints(d):
    a = pd.read_parquet("data/interim/paper_arxiv.parquet")
    d = d[d["year"].isin(MAIN) & d["label"].isin(GROUPS) & ~d["desk_rejected"]].copy()
    d["matched"] = d["paper_id"].isin(a.loc[a["arxiv_id"].notna(), "paper_id"])
    d["state"] = np.select([d["withdrawn"] & ~d["withdrawn_after_decision"], d["accepted"]],
                           ["withdrawn before decision", "accepted"], "rejected")
    d["before_review"] = d["preprint"] == "yes"
    return d.groupby(["state", "label"]).agg(papers=("paper_id", "size"), arxiv_match=("matched", "mean"),
                                             before_review=("before_review", "mean")).round(4).reset_index()


def losses():
    import dataset
    p = pd.read_parquet(dataset.PAPERS, columns=["paper_id", "year", "status", "decision_raw"])
    g = pd.read_parquet("data/processed/paper_groups.parquet")[["paper_id", "group"]]
    d = dataset.load()[["paper_id", "n", "decided"]]
    p = p[p["year"] <= 2026].merge(g, on="paper_id").merge(d, on="paper_id", how="left")
    p["decided"] = p["decided"].eq(True)
    p["n"] = p["n"].fillna(0)
    late = p["status"].eq("withdrawn") & p["decision_raw"].fillna("").str.startswith(("Accept", "Reject"))
    desk = p["status"].eq("desk_rejected")
    before = p["status"].eq("withdrawn") & ~late
    p["column"] = np.select(
        [desk, before, p["decided"] & (p["n"] >= 4), p["decided"] & (p["n"] >= 1), p["decided"]],
        ["desk_rejected", "withdrawn_before_decision", "decided_at_least_4_scores", "decided_1_to_3_scores",
         "decided_no_scores"], "no_decision_other")
    t = p.groupby(["year", "group", "column"]).size().unstack(fill_value=0)
    t["submitted"] = t.sum(1)
    t["desk_rejected_with_scores"] = p[desk & (p["n"] >= 1)].groupby(["year", "group"]).size().reindex(t.index, fill_value=0)
    t["withdrawn_after_decision"] = p[late].groupby(["year", "group"]).size().reindex(t.index, fill_value=0)
    return t.reset_index()


def link_shares():
    """Authorships for which the routes of the labels find at least one DBLP person: the name or a
    profile name, or the DBLP page on the profile. Every authorship goes through these routes, so
    nothing is missed because another route linked it first."""
    from link_authors_dblp import norm_person_name
    from paper_groups import persons_by_name
    links = pd.read_parquet("data/interim/author_links.parquet")
    profiles = pd.read_parquet("data/interim/profiles.parquet", columns=["profile_id", "name_variants"])
    variants = {p: {norm_person_name(n) for n in (v if v is not None else [])} - {""}
                for p, v in zip(profiles["profile_id"], profiles["name_variants"])}
    links["name"] = links["author_name"].map(norm_person_name)
    people, _ = persons_by_name(set(links["name"]) | set().union(*variants.values()))
    first_year = pd.read_parquet("data/interim/dblp_first_year.parquet").set_index("dblp_pid")["first_year"].to_dict()
    found, before = [], []
    for r in links.itertuples(index=False):
        pids = set().union(*(people.get(n, ()) for n in {r.name} | variants.get(r.canonical_profile_id, set())))
        if r.link_method == "a_profile_dblp_url":
            pids.add(r.dblp_pid)
        found.append(bool(pids))
        before.append(any(first_year.get(p, 9999) < r.year for p in pids))
    links["dblp_person"], links["dblp_record_before"] = found, before
    links["profile"] = links["canonical_profile_id"].notna()
    t = links.groupby("year")[["dblp_person", "dblp_record_before", "profile"]].mean()
    t.loc["all"] = links[["dblp_person", "dblp_record_before", "profile"]].mean()
    return t.round(4).reset_index()


# ---------- Ibrahim, Rahwan and Zaki: other top-25 lists and the gap at the same scores ----------

CSR = Path(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[1] == "local" else None
AREAS = {'ai': 'aaai ijcai', 'vision': 'cvpr eccv iccv', 'mlmining': 'icml kdd nips iclr', 'nlp': 'acl emnlp naacl',
         'inforet': 'sigir www', 'arch': 'asplos isca micro hpca', 'comm': 'sigcomm nsdi',
         'sec': 'ccs oakland usenixsec ndss pets', 'mod': 'sigmod vldb icde pods', 'da': 'dac iccad',
         'bed': 'emsoft rtas rtss', 'hpc': 'hpdc ics sc', 'mobile': 'mobicom mobisys sensys',
         'metrics': 'imc sigmetrics', 'ops': 'osdi sosp eurosys fast usenixatc', 'plan': 'popl pldi icfp oopsla',
         'soft': 'fse icse ase issta', 'act': 'focs soda stoc', 'crypt': 'crypto eurocrypt', 'log': 'cav lics',
         'graph': 'siggraph siggraph-asia eurographics', 'chi': 'chiconf ubicomp uist', 'robotics': 'icra iros rss',
         'bio': 'ismb recomb', 'visualization': 'vis vr', 'ecom': 'ec wine', 'csed': 'sigcse'}
AI_AREAS = ["ai", "vision", "mlmining", "nlp", "inforet"]


def registrable(url):
    h = (urlparse(url if "://" in str(url) else "http://" + str(url)).hostname or "").lower()
    parts = h.split(".")
    if len(parts) >= 3 and (parts[-2] in ("edu", "ac", "co", "com", "org", "gov") or len(parts[-2]) <= 2):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def csrankings_top25(authors, inst, first, last, areas, country=None):
    """The CSRankings formula: geometric mean over areas of (adjusted count + 1)."""
    m = {c: k for k, v in AREAS.items() for c in v.split()}
    a = authors[authors["year"].between(first, last)].assign(parent=lambda t: t["area"].map(m))
    if country:
        a = a[a["dept"].map(inst["countryabbrv"]).eq(country)]
    c = a.groupby(["dept", "parent"])["adjustedcount"].sum().unstack(fill_value=0).reindex(columns=areas, fill_value=0)
    top = np.exp(np.log(c + 1).mean(axis=1)).sort_values(ascending=False).index[:25]
    return {t: [registrable(inst.loc[t, "homepage"])] for t in top if t in inst.index}


def ibrahim(d, csr):
    from prestige import TOP25, paper_prestige
    from reproduce_ibrahim import interval as cp
    authors = pd.read_csv(csr / "generated-author-info.csv")
    inst = pd.read_csv(csr / "institutions.csv").drop_duplicates("institution").set_index("institution")
    lists = {"registered list (all areas, world, 2016-2026)": TOP25}
    for first, last in [(2011, 2020), (2014, 2023), (2016, 2025), (2017, 2026)]:
        lists[f"all areas, world, {first}-{last}"] = csrankings_top25(authors, inst, first, last, list(AREAS))
    for first, last in [(2011, 2020), (2016, 2026)]:
        lists[f"AI areas, world, {first}-{last}"] = csrankings_top25(authors, inst, first, last, AI_AREAS)
        lists[f"all areas, US, {first}-{last}"] = csrankings_top25(authors, inst, first, last, list(AREAS), "us")
    x = d[d["year"].between(2021, 2025) & (d["n"] >= 2) & d["decided"] & ~d["withdrawn_after_decision"]].copy()
    x["z"] = np.nan
    for y, p in x.groupby("year"):
        r = np.concatenate(p["scores"].to_list())
        x.loc[p.index, "z"] = p["scores"].map(lambda s: ((s - r.mean()) / r.std()).mean())
    x["in_band"] = False
    for y, p in x.groupby("year"):
        b = logistic(np.column_stack([np.ones(len(p)), p["z"]]), p["accepted"].to_numpy(float), ridge=1e-6)
        x.loc[p.index, "in_band"] = (p["z"] + b[0] / b[1]).abs() <= .5
    band = x[x["in_band"]].copy()
    rows, gaps = [], []
    published = {2021: (.557, .452), 2024: (.495, .402), 2025: (.483, .449)}
    for name, top in lists.items():
        band["prestige_i"] = band["paper_id"].map(paper_prestige(top)).fillna("unknown")
        b = band[band["prestige_i"] != "unknown"]
        top_ = b["prestige_i"] == "top25"
        for y, p in b.groupby("year"):
            t = p["prestige_i"] == "top25"
            k1, n1, k0, n0 = int(p.loc[t, "accepted"].sum()), int(t.sum()), int(p.loc[~t, "accepted"].sum()), int((~t).sum())
            rows.append(dict(list=name, year=y, top25_papers=n1, top25_rate=k1 / n1, top25_low=cp(k1, n1)[0],
                             top25_high=cp(k1, n1)[1], other_papers=n0, other_rate=k0 / n0, other_low=cp(k0, n0)[0],
                             other_high=cp(k0, n0)[1], published_top25=published.get(y, (np.nan,))[0],
                             published_other=published.get(y, (np.nan, np.nan))[1]))
        # gap at the same scores in the band, pooled 2021-2025: logistic on not-top-25, a cubic in the
        # score per year, year and primary area; average marginal effect in points (their beta_AC is
        # for G = 1, no top-25 author; they also control log paper length, not available here)
        q = b.reset_index(drop=True)
        g = (~top_.to_numpy()).astype(float)
        cols = [g]
        for y in sorted(q["year"].unique()):
            i = (q["year"] == y).to_numpy(float)
            cols += [i, i * q["z"], i * q["z"] ** 2, i * q["z"] ** 3]
        cols += list(dummies(q, ["primary_area"]).T)
        X, acc = np.column_stack(cols), q["accepted"].to_numpy(float)
        rng = np.random.default_rng(0)

        def ame(w):
            c = logistic(X, acc, w, ridge=1e-3)
            on = X[g == 1]
            f = lambda z: 1 / (1 + np.exp(-z))
            return np.average(f(on @ c) - f(on @ c - c[0]), weights=w[g == 1])

        years = [np.flatnonzero(q["year"] == y) for y in sorted(q["year"].unique())]
        sims = []
        for _ in range(500):
            w = np.zeros(len(q))
            for r in years:
                w[r] = np.bincount(rng.integers(0, len(r), len(r)), minlength=len(r))
            sims.append(ame(w))
        gaps.append(dict(list=name, papers=len(q), not_top25=int(g.sum()), gap_same_scores=ame(np.ones(len(q))),
                         low=np.percentile(sims, 2.5), high=np.percentile(sims, 97.5),
                         raw_gap=acc[g == 1].mean() - acc[g == 0].mean()))
    members = pd.DataFrame([dict(list=k, institutions=" | ".join(v)) for k, v in lists.items()])
    return pd.DataFrame(rows).round(4), pd.DataFrame(gaps).round(4), members


# ---------- cloud part ----------

def acceptance_gap(decided, controls=(), flexible=False, boot=500, seed=0):
    """As matched_gap; flexible=True replaces the quadratic in the mean score by half-point bands of
    the mean within year (bands with fewer than 30 papers merged into the next)."""
    d = summarise(decided)
    cols = [d["group"].to_numpy(float)]
    for y in sorted(d["year"].unique()):
        i = (d["year"] == y).to_numpy(float)
        m = d["mean"].to_numpy() - d.loc[d["year"] == y, "mean"].mean()
        if flexible:
            half = np.floor(d["mean"].to_numpy() * 2)
            levels, counts = np.unique(half[i == 1], return_counts=True)
            label, run, lab = {}, 0, 0
            for h, c in zip(levels, counts):
                label[h], run = lab, run + c
                if run >= 30:
                    lab, run = lab + 1, 0
            top = max(label.values())
            band = np.array([min(label.get(h, 0), top) for h in half])
            cols += [i * (band == k) for k in range(top + 1)] + [i * d["sd"].to_numpy()]
        else:
            cols += [i, i * m, i * m ** 2, i * d["sd"].to_numpy()]
    if controls:
        cols += list(dummies(d, controls).T)
    X, y, g = np.column_stack(cols), d["accepted"].to_numpy(float), d["group"].to_numpy(bool)
    first = logistic(X, y, ridge=1e-3)

    def effect(w, b=None):
        b = logistic(X, y, w, ridge=1e-3, start=first) if b is None else b
        on = X[g] @ b
        p = lambda z: 1 / (1 + np.exp(-np.clip(z, -35, 35)))
        return np.average(p(on) - p(on - b[0]), weights=w[g])

    rng = np.random.default_rng(seed)
    rows = [np.flatnonzero(d["year"].to_numpy() == y) for y in sorted(d["year"].unique())]
    sims = []
    for _ in range(boot):
        w = np.zeros(len(d))
        for r in rows:
            w[r] = np.bincount(rng.integers(0, len(r), len(r)), minlength=len(r))
        sims.append(effect(w))
    est = effect(np.ones(len(d)))
    return (est, *np.percentile(sims, [2.5, 97.5])) if boot else (est, np.nan, np.nan)


def noise_only(papers, models, controls, extra_reviews, reps=200, seed=0):
    """As matched_scores.noise_only_gap, but the decision step ranks papers by the mean of the latent
    values of their own reviewers plus `extra_reviews` more (np.inf: true quality), ignoring the
    group. Returns the mean and the 2.5 and 97.5 percentiles over the redraws (simulation only)."""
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
            noise = np.repeat(tau, n) * rng.normal(size=n.sum())
            latent = np.repeat(theta, n) + noise
            scores = np.split(values[np.searchsorted(cuts, latent)], np.cumsum(n)[:-1])
            if np.isinf(extra_reviews):
                index = theta
            else:
                own = np.add.reduceat(latent, np.r_[0, np.cumsum(n)[:-1]])
                more = theta * extra_reviews + tau * np.sqrt(extra_reviews) * rng.normal(size=len(p))
                index = (own + more) / (n + extra_reviews)
            accepted = index >= np.quantile(index, 1 - p["accepted"].mean())
            frames.append(p[list(controls)].assign(year=y, scores=scores, group=g, accepted=accepted))
        out.append(acceptance_gap(pd.concat(frames, ignore_index=True), controls, boot=0)[0])
    return float(np.mean(out)), *np.percentile(out, [2.5, 97.5])


def cloud(d, boot):
    OUT.mkdir(parents=True, exist_ok=True)
    known = d[d["label"].isin(GROUPS) & ~d["desk_rejected"]]
    decided = known[known["decided"] & known["year"].isin(MAIN)]
    main = decided[decided["prestige"] != "unknown"]
    four = main[main["n"] >= 4]
    models = score_models(known[known["year"].isin(MAIN)])
    rows = []
    for name, x in [("all decided papers", main), ("at least 4 scores", four)]:
        for k in [0, 1, 2, 4, np.inf]:
            m, lo, hi = noise_only(x, models, CONTROLS, k, reps=max(20, boot // 10))
            rows.append(dict(papers=name, extra_reviews="true quality" if np.isinf(k) else k,
                             noise_only=m, low=lo, high=hi))
        print(name, "noise-only done", flush=True)
    pd.DataFrame(rows).round(4).to_csv(OUT / "noise_only_by_knowledge.csv", index=False)

    rows = []
    versions = [
        ("registered regression (check)", main, CONTROLS, False),
        ("flexible score function", main, CONTROLS, False),
        ("flexible score function, at least 4 scores", four, CONTROLS, True),
        ("unknown prestige kept as a level", decided, CONTROLS, False),
        ("no controls, same papers as the main result", main, (), False),
        ("preprint before review: yes", main[main["preprint"] == "yes"], ("prestige", "primary_area"), False),
        ("preprint before review: no", main[main["preprint"] == "no"], ("prestige", "primary_area"), False),
    ]
    for i, (name, x, controls, _) in enumerate(versions):
        flexible = name.startswith("flexible")
        est, lo, hi = acceptance_gap(x, controls, flexible=flexible, boot=boot, seed=i)
        rows.append(dict(version=name, estimate=est, low=lo, high=hi, first_time=int(x["group"].sum()),
                         experienced=int((x["group"] == 0).sum())))
        print(name, "done", flush=True)
    pd.DataFrame(rows).round(4).to_csv(OUT / "acceptance_versions.csv", index=False)

    x = decided[decided["n"] >= 4]
    t = committee_model(x, MAIN, boot).assign(method="simulated pairs, split-half papers only")
    t.to_csv(OUT / "model_check_same_papers.csv", index=False)
    print(t[(t["year"] == "pooled") & t["quantity"].isin(["gap", "position", "spread", "chair"])].round(4).to_string())


def local(d, csr):
    OUT.mkdir(parents=True, exist_ok=True)
    desc, shares = describe(d)
    desc.to_csv(OUT / "describe.csv", index=False)
    shares.to_csv(OUT / "distance_shares.csv", index=False)
    known = d[d["label"].isin(GROUPS) & ~d["desk_rejected"]]
    decided = known[known["decided"]]
    p = paper_flips(decided[decided["year"].isin(MAIN)])
    p = p.merge(with_distance(d)[["paper_id", "distance"]], on="paper_id", how="left")
    bands(p).to_csv(OUT / "flip_by_distance.csv", index=False)
    ceiling(p).to_csv(OUT / "ceiling.csv", index=False)
    scales(d).to_csv(OUT / "scales.csv", index=False)
    spread(decided).to_csv(OUT / "spread_same_scores.csv", index=False)
    transitions(d).to_csv(OUT / "label_transitions.csv", index=False)
    preprints(d).to_csv(OUT / "preprints_by_decision.csv", index=False)
    losses().to_csv(OUT / "losses_reconciled.csv", index=False)
    print("descriptive tables done", flush=True)
    if csr:
        rates, gaps, members = ibrahim(d, csr)
        rates.to_csv(OUT / "ibrahim_lists.csv", index=False)
        gaps.to_csv(OUT / "ibrahim_same_scores.csv", index=False)
        members.to_csv(OUT / "ibrahim_list_members.csv", index=False)
        print("ibrahim done", flush=True)
    link_shares().to_csv(OUT / "link_shares_label_routes.csv", index=False)
    print("link shares done", flush=True)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "local":
        local(real_papers(cloud=False), CSR)
    elif mode == "cloud":
        cloud(real_papers(), int(sys.argv[2]) if len(sys.argv) > 2 else 2000)
    elif mode == "test":
        OUT = Path("results/review_checks_test")
        cloud(random_labels(), 4)
