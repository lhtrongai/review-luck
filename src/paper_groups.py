"""Label every paper by the earlier ICLR, NeurIPS and ICML papers of its authors.

The label must not depend on the decision on the paper itself. The link table uses the title of an
accepted paper to find its authors in DBLP, which is only possible for accepted papers, so that
route is not used here. It serves as an independent check instead.

An author counts as
  experienced: the DBLP person named on the profile, every DBLP person with the author's name, or
               an earlier accepted ICLR paper of the same profile shows a main-track paper at
               ICLR, NeurIPS or ICML with a year before the year of the ICLR edition;
  new:         no DBLP person the author could be has such a paper (or the name is not in DBLP);
  unknown:     several DBLP persons share the name and only some of them have such a paper.
A paper is "experienced" if any author is, "first_time" if all authors are new, otherwise "unknown".

Only counts of papers are printed. No score or decision is split by group.
"""
from collections import defaultdict

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

import dataset
from link_authors_dblp import norm_person_name

INTERIM = "data/interim/"
OUT = "data/processed/paper_groups.parquet"


def first_years(pubs):
    out = {}
    for year, pids in zip(pubs["year"], pubs["author_pids"]):
        for p in pids:
            out[p] = min(out.get(p, 9999), year)
    return out


def names_to_first_years(needed, first):
    """Normalized name -> first main-track year of every DBLP person with that name."""
    out = defaultdict(dict)
    for batch in pq.ParquetFile(INTERIM + "dblp_persons.parquet").iter_batches(
            100_000, columns=["dblp_pid", "all_names"]):
        for pid, names in zip(batch.column(0).to_pylist(), batch.column(1).to_pylist()):
            for n in {norm_person_name(n) for n in names} & needed:
                out[n][pid] = first.get(pid, 9999)
    return out


def main():
    links = pd.read_parquet(INTERIM + "author_links.parquet")
    papers = pd.read_parquet(INTERIM + "papers.parquet", columns=["paper_id", "year", "status", "n_authors"])
    pubs = pd.read_parquet(INTERIM + "dblp_pubs.parquet", columns=["year", "author_pids"])
    profiles = pd.read_parquet(INTERIM + "profiles.parquet", columns=["profile_id", "name_variants"])
    first = first_years(pubs)
    variants = {p: {norm_person_name(n) for n in (v if v is not None else [])} - {""}
                for p, v in zip(profiles["profile_id"], profiles["name_variants"])}
    links["name"] = links["author_name"].map(norm_person_name)
    people = names_to_first_years(set(links["name"]) | set().union(*variants.values()), first)

    accepted = papers.loc[papers["status"].str.startswith("accepted"), "paper_id"]
    iclr = links[links["paper_id"].isin(accepted)].groupby("canonical_profile_id")["year"].min().to_dict()

    status = []
    for r in links.itertuples(index=False):
        if iclr.get(r.canonical_profile_id, 9999) < r.year:
            status.append("experienced")
            continue
        if r.link_method == "a_profile_dblp_url" and r.link_confidence == "high":
            years = [first.get(r.dblp_pid, 9999)]
        else:
            found = {}
            for n in {r.name} | variants.get(r.canonical_profile_id, set()):
                found.update(people.get(n, {}))
            years = list(found.values()) or [9999]
        before = [y < r.year for y in years]
        status.append("experienced" if all(before) else "unknown" if any(before) else "new")
    links["status"] = status

    g = links.groupby("paper_id")["status"]
    label = pd.DataFrame({"any_old": g.agg(lambda s: (s == "experienced").any()),
                          "all_new": g.agg(lambda s: (s == "new").all())})
    papers = papers.merge(label, left_on="paper_id", right_index=True, how="left")
    papers["group"] = np.select([papers["any_old"].eq(True), papers["all_new"].eq(True)],
                                ["experienced", "first_time"], "unknown")
    papers.loc[papers["any_old"].isna(), "group"] = "authors_hidden"
    papers[["paper_id", "year", "group"]].to_parquet(OUT, index=False)

    # Sizes of the sets used in the analysis: decided papers, from 2021 with at least 4 scores
    d = dataset.load()
    d = d[d["decided"] & (d["n"] >= np.where(d["year"] >= 2021, 4, 1))]
    t = d.merge(papers[["paper_id", "group"]], on="paper_id").groupby(["year", "group"]).size().unstack(fill_value=0)
    t["total"] = t.sum(axis=1)
    t["first_time_share"] = (t["first_time"] / (t["first_time"] + t["experienced"])).round(4)
    t["unknown_share"] = (t["unknown"] / t["total"]).round(4)
    t.to_csv("results/group_sizes.csv")
    print(t.to_string())

    # Check against authors identified through the title of the accepted paper
    true = links[links["link_method"].eq("b_accepted_iclr_title") & links["link_confidence"].eq("high")].copy()
    true["truth"] = np.where(true["dblp_pid"].map(first) < true["year"], "experienced", "new")
    c = pd.crosstab([true["year"].ge(2021).map({False: "2017-2020", True: "2021-2026"}), true["truth"]],
                    true["status"], normalize="index").round(4)
    assert true.groupby([true["year"].ge(2021), "truth"]).size().min() >= 300
    c.to_csv("results/group_label_check.csv")
    print("\nAuthors with a known DBLP identity: share given each label", c.to_string(), sep="\n")


if __name__ == "__main__":
    main()
