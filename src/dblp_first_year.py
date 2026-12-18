"""Year of the first DBLP record of every DBLP person who can be a candidate for an ICLR author.

An accepted paper creates a DBLP page for an author who had none, and a rejected paper does not. So
that a group label cannot depend on the decision on the paper itself, paper_groups.py only uses DBLP
persons with a record dated before the year of the ICLR edition. This file gives that year.

Reads data/raw/dblp/dblp.xml.gz (the dump of 15 December 2026) line by line; any record with a year
counts (articles, papers, books, theses, edited volumes, CoRR preprints), person pages do not.
Writes data/interim/dblp_first_year.parquet with columns dblp_pid, first_year.
"""
import gzip
import html
import re
import time

import pandas as pd
import pyarrow.parquet as pq

from link_authors_dblp import norm_person_name

RAW = "data/raw/dblp/dblp.xml.gz"
INTERIM = "data/interim/"
OUT = INTERIM + "dblp_first_year.parquet"

RECORD = "article|inproceedings|proceedings|book|incollection|phdthesis|mastersthesis|www|data"
OPEN = re.compile(rf"<({RECORD})[ >]")
CLOSE = re.compile(rf"</({RECORD})>")
NAME = re.compile(r"<(?:author|editor)[^>]*>(.*?)</(?:author|editor)>")
YEAR = re.compile(r"<year>(\d{4})</year>")


def candidate_names():
    """Raw DBLP names of every person whose normalized name is the name of an ICLR author or of one
    of the name variants on their profiles, and of every person named on a profile."""
    links = pd.read_parquet(INTERIM + "author_links.parquet", columns=["canonical_profile_id", "author_name", "dblp_pid"])
    profiles = pd.read_parquet(INTERIM + "profiles.parquet", columns=["name_variants"])
    needed = {norm_person_name(n) for n in links["author_name"]}
    for v in profiles["name_variants"]:
        needed |= {norm_person_name(n) for n in (v if v is not None else [])}
    needed.discard("")
    linked = set(links["dblp_pid"].dropna())
    out = {}
    for batch in pq.ParquetFile(INTERIM + "dblp_persons.parquet").iter_batches(
            100_000, columns=["dblp_pid", "all_names"]):
        for pid, names in zip(batch.column(0).to_pylist(), batch.column(1).to_pylist()):
            if pid in linked or any(norm_person_name(n) in needed for n in names):
                for n in names:
                    out[n] = pid
    return out


def main():
    t0 = time.time()
    owner = candidate_names()
    print(f"{len(set(owner.values())):,} candidate persons, {len(owner):,} names", flush=True)
    first, names, year, kind = {}, [], None, None
    with gzip.open(RAW, "rt", encoding="latin-1") as f:
        for i, line in enumerate(f):
            if "</" in line and (m := CLOSE.search(line)):
                if kind != "www" and year:
                    for n in names:
                        pid = owner.get(n)
                        if pid is not None and year < first.get(pid, 9999):
                            first[pid] = year
                names, year, kind = [], None, None
            if (m := OPEN.search(line)):
                kind = m.group(1)
            if line.startswith(("<author", "<editor")):
                names += [html.unescape(n) for n in NAME.findall(line)]
            elif line.startswith("<year>") and (m := YEAR.search(line)):
                year = int(m.group(1))
            if i % 20_000_000 == 0:
                print(f"{i / 1e6:.0f}M lines, {len(first):,} persons, {time.time() - t0:.0f}s", flush=True)
    t = pd.DataFrame(sorted(first.items()), columns=["dblp_pid", "first_year"])
    t.to_parquet(OUT, index=False)
    missing = len(set(owner.values())) - len(t)
    print(f"{len(t):,} persons with a dated record, {missing:,} without; {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
