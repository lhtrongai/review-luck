"""Score the hand audit of 50 papers drawn by revision_labels.py audit.

Usage: python src/label_audit.py <filled audit sheet>

The sheet has one row per author with the checker's yes/no answer to whether
the author had a main-track ICLR, NeurIPS or ICML paper before the edition.
A paper is experienced when any author has such a paper. The outputs carry no
names or titles.
"""
import sys
from pathlib import Path

import pandas as pd
from scipy.stats import beta

OUT = Path("results/revision")
ANSWER = "checked: earlier main-track ICLR/NeurIPS/ICML paper before this year? (yes/no)"


def clopper_pearson(k, n, level=0.95):
    a = (1 - level) / 2
    low = 0.0 if k == 0 else beta.ppf(a, k, n - k + 1)
    high = 1.0 if k == n else beta.ppf(1 - a, k + 1, n - k)
    return low, high


def main(path):
    sheet = pd.read_csv(path)
    sheet["yes"] = sheet[ANSWER].str.strip().str.lower().eq("yes")
    papers = (sheet.groupby(["year", "openreview", "stratum", "decision"], sort=False)
              .agg(authors=("yes", "size"), authors_with_earlier=("yes", "sum"))
              .reset_index())
    papers["label"] = papers["stratum"].str.startswith("experienced").map({True: "E", False: "F"})
    papers["checked"] = (papers["authors_with_earlier"] > 0).map({True: "E", False: "F"})
    papers["agrees"] = papers["label"] == papers["checked"]
    papers.insert(0, "paper", range(1, len(papers) + 1))

    rows = []
    for name, part in [("all papers", papers)] + \
            [(f"stratum: {s}", g) for s, g in papers.groupby("stratum", sort=False)] + \
            [(f"decision: {d}", g) for d, g in papers.groupby("decision", sort=False)] + \
            [(f"label: {l}", g) for l, g in papers.groupby("label", sort=False)]:
        k, n = int(part["agrees"].sum()), len(part)
        low, high = clopper_pearson(k, n)
        rows.append({"subset": name, "papers": n, "agree": k, "share": k / n, "low": low, "high": high})

    authors = (pd.crosstab(sheet["author status in the label"], sheet["yes"].map({True: "yes", False: "no"}))
               .reset_index().rename_axis(None, axis=1))

    OUT.mkdir(parents=True, exist_ok=True)
    papers.drop(columns="openreview").to_csv(OUT / "label_audit_papers.csv", index=False)
    pd.DataFrame(rows).round(4).to_csv(OUT / "label_audit_summary.csv", index=False)
    authors.to_csv(OUT / "label_audit_authors.csv", index=False)
    print(pd.DataFrame(rows).round(4).to_string(index=False))
    print(authors.to_string(index=False))


if __name__ == "__main__":
    main(sys.argv[1])
