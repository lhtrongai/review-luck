"""Label every paper by the earlier ICLR, NeurIPS and ICML papers of its authors.

The label must not depend on the decision on the paper itself. The link table uses the title of an
accepted paper to find its authors in DBLP, which is only possible for accepted papers, so that
route is not used here. It serves as an independent check instead.

An author counts as
  experienced: the DBLP person named on the profile (if that page names one person, otherwise every
               DBLP person with the author's name), or
               an earlier accepted ICLR paper of the same profile shows a main-track paper at
               ICLR, NeurIPS or ICML with a year before the year of the ICLR edition;
  new:         no DBLP person the author could be has such a paper (or the name is not in DBLP);
  unknown:     several DBLP persons share the name and only some of them have such a paper.
A paper is "experienced" if any author is, "first_time" if all authors are new, otherwise "unknown".

Only DBLP persons with a record dated before the year of the ICLR edition are used (change after
registration, see docs/changes-after-registration.md). An accepted paper creates a DBLP page for an
author who had none and a rejected paper does not, so without this the label of a new author with a
common name would depend on the decision on the paper itself. The labels of the registered code are
kept in the column group_registered, and labels that ignore the DBLP pages named on profiles in the
column group_names_only.

The same file holds the other definitions of experience, one column each, with the values
  first_author, without_last_neurips:     experienced, first_time, unknown
  earlier_papers:                         0, 1-2, 3-9, 10+, unknown (most experienced author)
  all_students, no_earlier_submission:    yes, no, unknown

Only counts of papers are printed. No score or decision is split by group.
"""
from bisect import bisect_left
from collections import defaultdict

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

import dataset
from link_authors_dblp import norm_person_name

INTERIM = "data/interim/"
OUT = "data/processed/paper_groups.parquet"


def paper_years(pubs, neurips_delay=0):
    """DBLP person -> sorted years of their main-track papers. With neurips_delay=1 a NeurIPS paper
    counts from the year after, so that the edition just before the ICLR edition is left out."""
    out = defaultdict(list)
    for year, venue, pids in zip(pubs["year"], pubs["venue"], pubs["author_pids"]):
        for p in pids:
            out[p].append(year + (neurips_delay if venue == "NeurIPS" else 0))
    return {p: sorted(y) for p, y in out.items()}


def persons_by_name(needed):
    """Normalized name -> every DBLP person with that name, and the pages that name one person. DBLP
    splits a shared name into pages ending in -1, -2 and so on; the page without a number then holds
    papers of nobody in particular, and an older profile link can still point to it."""
    out, pages = defaultdict(set), set()
    for batch in pq.ParquetFile(INTERIM + "dblp_persons.parquet").iter_batches(
            100_000, columns=["dblp_pid", "all_names"]):
        for pid, names in zip(batch.column(0).to_pylist(), batch.column(1).to_pylist()):
            pages.add(pid)
            for n in {norm_person_name(n) for n in names} & needed:
                out[n].add(pid)
    return out, pages - {p.rsplit("-", 1)[0] for p in pages if "-" in p}


def author_status(few, many):
    return np.select([few >= 1, many == 0], ["experienced", "new"], "unknown")


def paper_label(status, paper_id):
    g = pd.Series(status).groupby(paper_id)
    some, all_new = g.agg(lambda s: (s == "experienced").any()), g.agg(lambda s: (s == "new").all())
    return pd.Series(np.select([some, all_new], ["experienced", "first_time"], "unknown"), index=some.index)


def three_way(yes, no, paper_id):
    """Whether all authors meet a condition: "no" if one is known not to, "yes" if all are known to."""
    g = pd.DataFrame({"yes": yes, "no": no}).groupby(paper_id)
    any_no, all_yes = g["no"].any(), g["yes"].all()
    return pd.Series(np.select([any_no, all_yes], ["no", "yes"], "unknown"), index=any_no.index)


def main():
    links = pd.read_parquet(INTERIM + "author_links.parquet")
    papers = pd.read_parquet(INTERIM + "papers.parquet", columns=["paper_id", "year", "status", "n_authors"])
    pubs = pd.read_parquet(INTERIM + "dblp_pubs.parquet", columns=["year", "venue", "author_pids"])
    profiles = pd.read_parquet(INTERIM + "profiles.parquet", columns=["profile_id", "name_variants"])
    years, delayed = paper_years(pubs), paper_years(pubs, neurips_delay=1)
    variants = {p: {norm_person_name(n) for n in (v if v is not None else [])} - {""}
                for p, v in zip(profiles["profile_id"], profiles["name_variants"])}
    links["name"] = links["author_name"].map(norm_person_name)
    people, single = persons_by_name(set(links["name"]) | set().union(*variants.values()))

    # Accepted ICLR papers of the same profile in earlier years
    accepted = papers.loc[papers["status"].str.startswith("accepted"), "paper_id"]
    iclr = links[links["paper_id"].isin(accepted)].groupby("canonical_profile_id")["year"].agg(sorted).to_dict()

    # Fewest and most earlier papers over the DBLP persons the author could be
    first_year = pd.read_parquet(INTERIM + "dblp_first_year.parquet").set_index("dblp_pid")["first_year"].to_dict()
    rows, registered, names_only = [], [], []

    def count(pids, own, history, year):
        n = [bisect_left(history.get(p, []), year) for p in pids] or [0]
        return [max(own, min(n)), max(own, max(n))]

    for r in links.itertuples(index=False):
        own = bisect_left(iclr.get(r.canonical_profile_id, []), r.year)
        by_name = set().union(*(people.get(n, ()) for n in {r.name} | variants.get(r.canonical_profile_id, set())))
        profile = {r.dblp_pid} if r.link_method == "a_profile_dblp_url" else set()
        exact = r.link_method == "a_profile_dblp_url" and r.link_confidence == "high" and r.dblp_pid in single
        registered += count({r.dblp_pid} if exact else profile | by_name, own, years, r.year)
        before = {p for p in by_name | profile if first_year.get(p, 9999) < r.year}
        pids = {r.dblp_pid} if exact and r.dblp_pid in before else before
        for history in (years, delayed):
            rows += count(pids, own, history, r.year)
        names_only += count(by_name & before, own, years, r.year)
    n = np.array(rows).reshape(len(links), 4)
    links["status"] = author_status(n[:, 0], n[:, 1])
    links["few"], links["many"] = n[:, 0], n[:, 1]
    reg, nam = np.array(registered).reshape(-1, 2), np.array(names_only).reshape(-1, 2)

    paper = links["paper_id"].to_numpy()
    label = pd.DataFrame({"group": paper_label(links["status"].to_numpy(), paper),
                          "group_registered": paper_label(author_status(reg[:, 0], reg[:, 1]), paper),
                          "group_names_only": paper_label(author_status(nam[:, 0], nam[:, 1]), paper),
                          "without_last_neurips": paper_label(author_status(n[:, 2], n[:, 3]), paper)})
    first = links.sort_values("author_position").drop_duplicates("paper_id").set_index("paper_id")["status"]
    label["first_author"] = first.replace("new", "first_time")
    most = links.groupby("paper_id")[["few", "many"]].max()
    low, high = (pd.cut(most[c], [-1, 0, 2, 9, 10**6], labels=["0", "1-2", "3-9", "10+"]).astype(str)
                 for c in ("few", "many"))
    label["earlier_papers"] = low.where(low == high, "unknown")
    h = pd.read_parquet("data/processed/author_history.parquet",
                        columns=["paper_id", "career_stage_at_submission", "n_earlier_iclr_submissions"])
    stage, sent = h["career_stage_at_submission"], h["n_earlier_iclr_submissions"]
    label["all_students"] = three_way(stage.eq("student"), ~stage.isin(["student", "unknown"]), h["paper_id"])
    label["no_earlier_submission"] = three_way(sent.eq(0), sent.gt(0), h["paper_id"])

    papers = papers.merge(label, left_on="paper_id", right_index=True, how="left")
    papers[label.columns] = papers[label.columns].fillna("authors_hidden")
    papers[["paper_id", "year", *label.columns]].to_parquet(OUT, index=False)

    # Sizes of the sets used in the analysis: decided papers, from 2021 with at least 4 scores
    d = dataset.load()
    d = d[d["decided"] & (d["n"] >= np.where(d["year"] >= 2021, 4, 1))]
    t = d.merge(papers[["paper_id", "group"]], on="paper_id").groupby(["year", "group"]).size().unstack(fill_value=0)
    t["total"] = t.sum(axis=1)
    t["first_time_share"] = (t["first_time"] / (t["first_time"] + t["experienced"])).round(4)
    t["unknown_share"] = (t["unknown"] / t["total"]).round(4)
    t.to_csv("results/group_sizes.csv")
    print(t.to_string())
    d = d[d["year"].between(2021, 2026)].merge(papers[["paper_id", *label.columns]], on="paper_id")
    t = pd.concat([pd.crosstab(d[c], d["year"]).rename_axis("value").assign(definition=c) for c in label.columns])
    t.reset_index().set_index("definition").to_csv("results/other_definition_sizes.csv")
    print(t.to_string())

    # Check against authors identified through the title of the accepted paper
    true = links[links["link_method"].eq("b_accepted_iclr_title") & links["link_confidence"].eq("high")].copy()
    true["truth"] = np.where(
        [bisect_left(years.get(p, []), y) for p, y in zip(true["dblp_pid"], true["year"])], "experienced", "new")
    c = pd.crosstab([true["year"].ge(2021).map({False: "2017-2020", True: "2021-2026"}), true["truth"]],
                    true["status"], normalize="index").round(4)
    assert true.groupby([true["year"].ge(2021), "truth"]).size().min() >= 300
    c.to_csv("results/group_label_check.csv")
    print("\nAuthors with a known DBLP identity: share given each label", c.to_string(), sep="\n")


if __name__ == "__main__":
    main()
