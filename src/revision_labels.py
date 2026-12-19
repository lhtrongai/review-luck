"""Checks of the group label asked for by the blind review of the manuscript (19 December 2026). All
exploratory; none changes a registered test. Listed in docs/changes-after-registration.md, item 4.
Needs the original data (data/interim, data/processed). Outputs in results/revision/.

python src/revision_labels.py [boot]

Labels compared (each built as in paper_groups.py, only the named change):
  main                       the labels of the analysis (checked against paper_groups.parquet)
  no candidate is unknown    an author with no DBLP person under any of their names before the
                             edition is "unknown" instead of "new"
  without NeurIPS D&B        papers of the NeurIPS Datasets and Benchmarks track (2022 on, found by
                             the address of the proceedings page) do not count as main-track papers
  both changes

For each: papers per label and year, papers whose label differs from the main label, the split-half
gap of 2021-2025 with its three parts, and the acceptance gap at the same scores without controls.
"""
import sys
from bisect import bisect_left
from pathlib import Path

import numpy as np
import pandas as pd

import dataset
from analysis_data import MAIN
from flip_analysis import split_half
from link_authors_dblp import norm_person_name
from matched_scores import matched_gap
from paper_groups import INTERIM, author_status, paper_label, paper_years, persons_by_name

OUT = Path("results/revision")


def labels():
    links = pd.read_parquet(INTERIM + "author_links.parquet")
    pubs = pd.read_parquet(INTERIM + "dblp_pubs.parquet", columns=["year", "venue", "author_pids", "ee", "dblp_key"])
    papers = pd.read_parquet(INTERIM + "papers.parquet", columns=["paper_id", "year", "status"])
    profiles = pd.read_parquet(INTERIM + "profiles.parquet", columns=["profile_id", "name_variants"])
    db = pubs["venue"].eq("NeurIPS") & pubs["ee"].fillna("").str.contains("Datasets_and_Benchmarks", case=False)
    counts = pubs[db].groupby("year").size().rename("neurips_db_records")
    history = {False: paper_years(pubs), True: paper_years(pubs[~db])}
    variants = {p: {norm_person_name(n) for n in (v if v is not None else [])} - {""}
                for p, v in zip(profiles["profile_id"], profiles["name_variants"])}
    links["name"] = links["author_name"].map(norm_person_name)
    people, single = persons_by_name(set(links["name"]) | set().union(*variants.values()))
    accepted = papers.loc[papers["status"].str.startswith("accepted"), "paper_id"]
    iclr = links[links["paper_id"].isin(accepted)].groupby("canonical_profile_id")["year"].agg(sorted).to_dict()
    first_year = pd.read_parquet(INTERIM + "dblp_first_year.parquet").set_index("dblp_pid")["first_year"].to_dict()

    def count(pids, own, h, year):
        n = [bisect_left(h.get(p, []), year) for p in pids] or [0]
        return [max(own, min(n)), max(own, max(n))]

    rows, empty, db_only = [], [], []
    for r in links.itertuples(index=False):
        own = bisect_left(iclr.get(r.canonical_profile_id, []), r.year)
        by_name = set().union(*(people.get(n, ()) for n in {r.name} | variants.get(r.canonical_profile_id, set())))
        profile = {r.dblp_pid} if r.link_method == "a_profile_dblp_url" else set()
        exact = r.link_method == "a_profile_dblp_url" and r.link_confidence == "high" and r.dblp_pid in single
        before = {p for p in by_name | profile if first_year.get(p, 9999) < r.year}
        pids = {r.dblp_pid} if exact and r.dblp_pid in before else before
        for no_db in (False, True):
            rows += count(pids, own, history[no_db], r.year)
        empty.append(not pids and own == 0)
    n = np.array(rows).reshape(len(links), 4)
    empty = np.array(empty)
    paper = links["paper_id"].to_numpy()
    out = {}
    for name, cols, unknown_if_empty in (("main", (0, 1), False), ("no candidate is unknown", (0, 1), True),
                                         ("without NeurIPS D&B", (2, 3), False), ("both changes", (2, 3), True)):
        status = author_status(n[:, cols[0]], n[:, cols[1]])
        if unknown_if_empty:
            status = np.where(empty, "unknown", status)
        out[name] = paper_label(status, paper)
    detail = links[["paper_id", "year", "author_position", "author_name", "profile_id"]].assign(
        status=author_status(n[:, 0], n[:, 1]), no_candidate=empty, fewest_earlier=n[:, 0], most_earlier=n[:, 1])
    authors = pd.DataFrame(dict(year=links["year"], no_candidate=empty,
                                changed_by_db=author_status(n[:, 0], n[:, 1]) != author_status(n[:, 2], n[:, 3])))
    authors = authors.groupby("year").agg(authorships=("no_candidate", "size"), no_candidate=("no_candidate", "sum"),
                                          status_changed_without_db=("changed_by_db", "sum"))
    return pd.DataFrame(out), authors.join(counts, how="left").fillna(0).astype(int), detail


def load():
    """dataset.load(), written so that it also runs with older pandas."""
    p = pd.read_parquet(dataset.PAPERS, columns=["paper_id", "year", "status", "decision_raw"])
    r = pd.read_parquet(dataset.REVIEWS, columns=["paper_id", "rating"]).dropna(subset=["rating"])
    scores = {k: v.to_numpy(float) for k, v in r.groupby("paper_id")["rating"]}
    p["scores"] = p["paper_id"].map(scores)
    p = p[p["scores"].notna()].reset_index(drop=True)
    p["n"] = p["scores"].map(len)
    text = p["decision_raw"].fillna("")
    late = p["status"].eq("withdrawn") & text.str.startswith(("Accept", "Reject"))
    p["accepted"] = p["status"].str.startswith("accepted") | (late & text.str.startswith("Accept"))
    p["decided"] = p["accepted"] | p["status"].eq("rejected") | late
    p["withdrawn_after_decision"] = late
    p["withdrawn"] = p["status"].eq("withdrawn") & ~late
    return dataset.add_moments(p)


def compare(lab, boot):
    check = pd.read_parquet("data/processed/paper_groups.parquet").set_index("paper_id")["group"]
    agree = (lab["main"] == check.reindex(lab.index)).mean()
    d = load()
    d = d[d["year"].isin(MAIN)].merge(lab, left_on="paper_id", right_index=True)
    sizes, gaps = [], []
    for name in lab.columns:
        x = d[d["decided"]]
        sizes.append(pd.crosstab(x["year"], x[name]).assign(label=name,
                                                            changed=x.groupby("year").apply(lambda t: (t[name] != t["main"]).sum(), include_groups=False)))
        x = x[x[name].isin(["first_time", "experienced"])].assign(group=lambda t: (t[name] == "first_time").astype(int))
        t = split_half(x, MAIN, boot)
        t = t[(t["year"] == "pooled") & t["quantity"].isin(["gap", "position", "spread", "chair", "flip_0", "flip_1"])]
        enough = x[x["n"] >= 4]
        gaps.append(t.assign(label=name, first_time=int(enough["group"].sum()), experienced=int((enough["group"] == 0).sum())))
        est, low, high, se = matched_gap(x, (), boot=boot)
        gaps.append(pd.DataFrame([dict(year="pooled", quantity="acceptance at the same scores, no controls",
                                       estimate=est, low=low, high=high, se=se, label=name,
                                       first_time=int(x["group"].sum()), experienced=int((x["group"] == 0).sum()))]))
        print(name, flush=True)
    return pd.concat(sizes).reset_index(), pd.concat(gaps, ignore_index=True), agree


def audit_sample(lab, detail, path, seed=20261219):
    """Papers for a check by hand of the label, 2021-2025, decided: per year 4 first-time papers that
    were rejected, 2 first-time papers that were accepted, 2 experienced papers that were rejected,
    and 2 papers labelled first-time only because an author has no DBLP person. One row per author,
    with names, so the file stays out of the repository."""
    p = pd.read_parquet(INTERIM + "papers.parquet", columns=["paper_id", "year", "title", "status"])
    p = p[p["year"].isin(MAIN) & p["status"].isin(["rejected", "accepted_poster", "accepted_spotlight", "accepted_oral"])]
    p = p.join(lab, on="paper_id")
    p["decision"] = np.where(p["status"].eq("rejected"), "rejected", "accepted")
    p["stratum"] = p["main"] + ", " + p["decision"]
    only_empty = (p["main"] == "first_time") & (p["no candidate is unknown"] != "first_time")
    rng = np.random.default_rng(seed)
    picks = []
    for y, t in p.groupby("year"):
        for name, sel, k in (("first-time, rejected", (t["stratum"] == "first_time, rejected") & ~only_empty.loc[t.index], 4),
                             ("first-time, accepted", (t["stratum"] == "first_time, accepted") & ~only_empty.loc[t.index], 2),
                             ("experienced, rejected", t["stratum"] == "experienced, rejected", 2),
                             ("first-time only because an author is not in DBLP", only_empty.loc[t.index], 2)):
            c = t[sel]
            picks.append(c.iloc[rng.choice(len(c), min(k, len(c)), replace=False)].assign(stratum=name))
    s = pd.concat(picks)
    s["openreview"] = "https://openreview.net/forum?id=" + s["paper_id"]
    a = detail.merge(s[["paper_id", "stratum", "decision", "title", "openreview"]], on="paper_id")
    a["profile"] = "https://openreview.net/profile?id=" + a["profile_id"].fillna("")
    a = a.sort_values(["year", "stratum", "paper_id", "author_position"])
    a["author status in the label"] = a["status"].where(~a["no_candidate"], "new (no DBLP person)")
    a["checked: earlier main-track ICLR/NeurIPS/ICML paper before this year? (yes/no)"] = ""
    a["note"] = ""
    a[["year", "stratum", "decision", "title", "openreview", "author_position", "author_name", "profile",
       "author status in the label", "fewest_earlier", "most_earlier",
       "checked: earlier main-track ICLR/NeurIPS/ICML paper before this year? (yes/no)", "note"]].to_csv(path, index=False)
    print(len(s), "papers,", len(a), "authors ->", path)


if __name__ == "__main__":
    boot = next((int(x) for x in sys.argv[1:] if x.isdigit()), 500)
    cache = Path("/tmp/revision_labels.pkl")  # the labels take a few minutes
    if cache.exists():
        lab, authors, detail = pd.read_pickle(cache)
    else:
        lab, authors, detail = labels()
        pd.to_pickle((lab, authors, detail), cache)
    if "audit" in sys.argv[1:]:
        audit_sample(lab, detail, Path(sys.argv[-1]))
        raise SystemExit
    sizes, gaps, agree = compare(lab, boot)
    print("main label equals paper_groups.parquet for", round(agree, 6), "of papers")
    OUT.mkdir(parents=True, exist_ok=True)
    authors.to_csv(OUT / "labels_authorships.csv")
    sizes.to_csv(OUT / "labels_sizes.csv", index=False)
    gaps.assign(main_label_check=agree).round(6).to_csv(OUT / "labels_gap.csv", index=False)
