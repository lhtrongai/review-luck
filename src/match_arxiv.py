"""Match every ICLR 2017-2027 submission to its earliest matching arXiv preprint.

Matching rules (applied identically to every paper; status, decisions, and ratings
are NEVER read or used):
  1. Exact normalized title (lowercased, punctuation and accents removed):
     - Visible authors: accept if author_overlap >= 0.5 OR (first and last author match).
       Marked `title_exact`.
     - Hidden authors (n_authors == 0): accept exact normalized title only.
       Marked `title_only`.
  2. Fuzzy normalized title (rapidfuzz.fuzz.ratio >= 90.0), for papers with visible
     authors and no exact title match:
     - Accept if author_overlap >= 0.5 OR (first and last author match).
       Marked `title_fuzzy`.
  3. Abstract fallback, for papers with visible authors and no title match:
     - Same normalized first AND last author AND rapidfuzz.fuzz.ratio(abstract) >= 90.0.
       Marked `abstract`.
  4. Resolve the exact v1 first-version creation date (`YYYY-MM-DD`) for every
     candidate arXiv ID via the official arXiv Atom API (`<published>`, verified
     equivalent to `arXivRaw` v1 date; single connection, <=1 req / 3s, cached),
     because arXiv's OAI-PMH `arXiv` format `<created>` field reports the latest
     version's date on multi-version papers.
  5. If multiple arXiv records match within the winning tier, keep the earliest
     v1 `created` date.

Writes:
  - data/interim/paper_arxiv.parquet:
      paper_id, arxiv_id, created, match_method, title_similarity, author_overlap
  - data/interim/paper_arxiv_summary.json (per-year counts by match_method only)
"""

from __future__ import annotations

import email.utils
import gzip
import json
import os
import re
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from lxml import etree
from rapidfuzz import fuzz

PAPERS_PATH = Path("data/interim/papers.parquet")
ARXIV_PATH = Path("data/interim/arxiv.parquet")
OUT_PARQUET = Path("data/interim/paper_arxiv.parquet")
OUT_SUMMARY = Path("data/interim/paper_arxiv_summary.json")
V1_RAW_DIR = Path("data/raw/arxiv/v1_dates")
V1_CACHE_PATH = V1_RAW_DIR / "v1_dates_cache.json"

BATCH_SIZE = 50_000
TITLE_FUZZY_THRESHOLD = 90.0
ABSTRACT_FUZZY_THRESHOLD = 90.0
MIN_ABSTRACT_NORM_LEN = 20

ARXIV_API_URL = "https://export.arxiv.org/api/query"
OAI_BASE_URL = "https://oaipmh.arxiv.org/oai"
API_BATCH_IDS = 500
MIN_API_INTERVAL_SEC = 3.1
USER_AGENT = "review-luck-research/1.0 (academic peer-review metadata lookup)"

ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}
OAI_RAW_NS = {
    "oai": "http://www.openarchives.org/OAI/2.0/",
    "raw": "http://arxiv.org/OAI/arXivRaw/",
}
ABS_ID_RE = re.compile(r"^https?://arxiv\.org/abs/(.+?)(?:v\d+)?$", re.IGNORECASE)

# Common LaTeX accent escapes seen in arXiv OAI-PMH author names and titles
TEX_ACCENT_BRACED_RE = re.compile(r"""\\['"`^~=.uvHcbtk]\{([A-Za-z])\}""")
TEX_ACCENT_PLAIN_RE = re.compile(r"""\\['"`^~=]([A-Za-z])""")
TEX_SPECIAL_MAP = {
    r"\ss": "ss",
    r"\o": "o",
    r"\O": "O",
    r"\l": "l",
    r"\L": "L",
    r"\ae": "ae",
    r"\AE": "AE",
    r"\oe": "oe",
    r"\OE": "OE",
    r"\aa": "a",
    r"\AA": "A",
    r"\i": "i",
    r"\j": "j",
}
TEX_SPECIAL_RE = re.compile(r"\\(?:ss|ae|AE|oe|OE|aa|AA|o|O|l|L|i|j)(?![A-Za-z])")
NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

OUT_SCHEMA = pa.schema(
    [
        ("paper_id", pa.string()),
        ("arxiv_id", pa.string()),
        ("created", pa.string()),
        ("match_method", pa.string()),
        ("title_similarity", pa.float64()),
        ("author_overlap", pa.float64()),
    ]
)


def strip_tex_accents(s: str) -> str:
    if "\\" not in s:
        return s
    s = TEX_ACCENT_BRACED_RE.sub(r"\1", s)
    s = TEX_ACCENT_PLAIN_RE.sub(r"\1", s)
    s = TEX_SPECIAL_RE.sub(lambda m: TEX_SPECIAL_MAP.get(m.group(0), m.group(0)), s)
    return s


def norm_text(s: Any) -> str:
    """Remove TeX accents, Unicode diacritics, punctuation; lowercase and collapse spaces."""
    if not isinstance(s, str) or not s:
        return ""
    s = strip_tex_accents(s)
    decomposed = unicodedata.normalize("NFKD", s)
    ascii_ish = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return NON_ALNUM_RE.sub(" ", ascii_ish.lower()).strip()


def norm_authors(authors: Any) -> list[str]:
    if authors is None or isinstance(authors, float):
        return []
    out: list[str] = []
    for a in authors:
        na = norm_text(a) if isinstance(a, str) else ""
        if na:
            out.append(na)
    return out


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def fetch_v1_dates(arxiv_ids: list[str]) -> dict[str, str]:
    """Fetch exact v1 creation date (YYYY-MM-DD) for all candidate arXiv IDs.

    Uses the official arXiv Atom API in batches of 500 IDs (single connection,
    >=3.1s between requests, resumable cache) and falls back to OAI-PMH arXivRaw
    GetRecord for any ID not returned by the Atom API.
    """
    V1_RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache: dict[str, str] = {}
    if V1_CACHE_PATH.exists():
        cache = json.loads(V1_CACHE_PATH.read_text(encoding="utf-8"))

    missing = sorted(set(arxiv_ids) - set(cache.keys()))
    if not missing:
        print(f"All {len(arxiv_ids):,} unique candidate arXiv IDs already cached in {V1_CACHE_PATH}.", flush=True)
        return cache

    print(
        f"Fetching exact v1 <published> dates for {len(missing):,} arXiv IDs "
        f"({len(cache):,} already cached) via {ARXIV_API_URL}...",
        flush=True,
    )
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    last_req = 0.0

    def pace() -> None:
        nonlocal last_req
        wait = MIN_API_INTERVAL_SEC - (time.monotonic() - last_req)
        if wait > 0:
            time.sleep(wait)
        last_req = time.monotonic()

    n_batches = (len(missing) + API_BATCH_IDS - 1) // API_BATCH_IDS
    t0 = time.monotonic()

    for b_idx in range(n_batches):
        chunk = missing[b_idx * API_BATCH_IDS : (b_idx + 1) * API_BATCH_IDS]
        raw_bytes: bytes | None = None
        for attempt in range(8):
            pace()
            try:
                resp = session.post(
                    ARXIV_API_URL,
                    data={"id_list": ",".join(chunk), "max_results": str(len(chunk))},
                    timeout=90,
                )
            except requests.RequestException as exc:
                wait = min(120.0, 5.0 * (2 ** min(attempt, 4)))
                print(f"  [v1 batch {b_idx + 1}/{n_batches} retry {attempt + 1}] {exc}; sleep {wait:.1f}s", flush=True)
                time.sleep(wait)
                continue

            if resp.status_code == 200:
                try:
                    root = etree.fromstring(resp.content)
                    raw_bytes = resp.content
                    break
                except etree.XMLSyntaxError as exc:
                    wait = min(60.0, 5.0 * (2 ** min(attempt, 3)))
                    print(f"  [v1 batch {b_idx + 1}/{n_batches} XML err] {exc}; sleep {wait:.1f}s", flush=True)
                    time.sleep(wait)
                    continue

            if resp.status_code in (429, 500, 502, 503, 504):
                ra = resp.headers.get("Retry-After")
                wait = max(float(ra), 5.0) if (ra and ra.strip().isdigit()) else min(180.0, 10.0 * (2 ** min(attempt, 4)))
                print(f"  [v1 batch {b_idx + 1}/{n_batches} HTTP {resp.status_code}] sleep {wait:.1f}s", flush=True)
                time.sleep(wait)
                continue

            raise RuntimeError(f"Unexpected HTTP {resp.status_code} from arXiv Atom API: {resp.text[:300]}")

        if raw_bytes is None:
            raise RuntimeError(f"Failed arXiv Atom API batch {b_idx + 1}/{n_batches}")

        atomic_write_bytes(V1_RAW_DIR / f"batch_{b_idx + 1:04d}.xml.gz", gzip.compress(raw_bytes, compresslevel=5))
        entries = root.xpath("//a:entry", namespaces=ATOM_NS)
        found_in_batch = 0
        for ent in entries:
            id_txt = (ent.findtext("a:id", namespaces=ATOM_NS) or "").strip()
            pub_txt = (ent.findtext("a:published", namespaces=ATOM_NS) or "").strip()
            m = ABS_ID_RE.match(id_txt)
            if m and len(pub_txt) >= 10:
                base_id = m.group(1)
                cache[base_id] = pub_txt[:10]
                found_in_batch += 1

        if (b_idx + 1) % 10 == 0 or (b_idx + 1) == n_batches:
            atomic_write_bytes(V1_CACHE_PATH, json.dumps(cache, sort_keys=True).encode("utf-8"))
            print(
                f"  [v1 batch {b_idx + 1:03d}/{n_batches:03d}] +{found_in_batch}/{len(chunk)} | "
                f"cached={len(cache):,} | elapsed={time.monotonic() - t0:.1f}s",
                flush=True,
            )

    # Fallback via OAI-PMH arXivRaw for any ID missed by Atom API
    still_missing = sorted(set(arxiv_ids) - set(cache.keys()))
    if still_missing:
        print(f"Resolving {len(still_missing)} remaining IDs via OAI-PMH arXivRaw GetRecord...", flush=True)
        for aid in still_missing:
            for attempt in range(5):
                pace()
                try:
                    resp = session.get(
                        OAI_BASE_URL,
                        params={
                            "verb": "GetRecord",
                            "identifier": f"oai:arXiv.org:{aid}",
                            "metadataPrefix": "arXivRaw",
                        },
                        timeout=60,
                    )
                    if resp.status_code == 200:
                        root = etree.fromstring(resp.content)
                        v1_dates = root.xpath(
                            "//raw:version[@version='v1']/raw:date/text()",
                            namespaces=OAI_RAW_NS,
                        )
                        if v1_dates:
                            dt_parsed = email.utils.parsedate_to_datetime(v1_dates[0].strip())
                            cache[aid] = dt_parsed.strftime("%Y-%m-%d")
                        break
                except Exception as exc:
                    print(f"  [arXivRaw {aid} retry {attempt + 1}] {exc}", flush=True)
                    time.sleep(5.0 * (attempt + 1))

        atomic_write_bytes(V1_CACHE_PATH, json.dumps(cache, sort_keys=True).encode("utf-8"))

    resolved = sum(1 for aid in set(arxiv_ids) if aid in cache)
    print(f"Resolved v1 dates for {resolved:,}/{len(set(arxiv_ids)):,} unique candidate arXiv IDs.", flush=True)
    return cache


def pick_earliest_candidate(
    cands: list[tuple[str, str | None, float, float | None, float]],
    v1_dates: dict[str, str],
) -> tuple[str, str | None, float | None, float]:
    """Select the candidate with the earliest true v1 created date."""
    best = None
    best_key = None
    for aid, oai_created, tie_score, overlap, tsim in cands:
        created = v1_dates.get(aid) or oai_created
        key = (
            created or "9999-99-99",
            -tie_score,
            -(overlap if overlap is not None else -1.0),
            aid,
        )
        if best_key is None or key < best_key:
            best_key = key
            best = (aid, created, overlap, tsim)
    assert best is not None
    return best


def main() -> None:
    t0 = time.monotonic()
    print("Loading ICLR papers (excluding status, decisions, and ratings)...", flush=True)
    papers = pd.read_parquet(
        PAPERS_PATH,
        columns=["paper_id", "year", "title", "abstract", "authors", "n_authors"],
    )
    n_papers = len(papers)
    paper_ids = papers["paper_id"].tolist()
    years = papers["year"].tolist()
    raw_titles = papers["title"].tolist()
    raw_abstracts = papers["abstract"].tolist()
    raw_authors = papers["authors"].tolist()

    or_titles_norm: list[str] = [norm_text(t) for t in raw_titles]
    or_authors_norm: list[list[str]] = [norm_authors(a) for a in raw_authors]
    or_author_sets: list[set[str]] = [set(a) for a in or_authors_norm]
    or_first_last: list[tuple[str, str] | None] = [
        (a[0], a[-1]) if a else None for a in or_authors_norm
    ]

    exact_title_index: dict[str, list[int]] = defaultdict(list)
    for idx, t_norm in enumerate(or_titles_norm):
        if t_norm:
            exact_title_index[t_norm].append(idx)

    n_hidden = sum(1 for a in or_authors_norm if not a)
    print(
        f"Prepared {n_papers:,} ICLR papers ({n_hidden:,} with hidden authors, "
        f"{len(exact_title_index):,} unique normalized titles).",
        flush=True,
    )

    # Candidate lists per paper: (arxiv_id, oai_created, tie_score, author_overlap, title_similarity)
    exact_cands: dict[int, list[tuple[str, str | None, float, float | None, float]]] = defaultdict(list)
    exact_methods: dict[int, str] = {}

    # ---------------- PASS 1: Exact normalized title ----------------
    t1 = time.monotonic()
    print("Pass 1: streaming arxiv.parquet for exact normalized title matches...", flush=True)
    pf = pq.ParquetFile(ARXIV_PATH)
    total_ax = pf.metadata.num_rows
    seen_ax = 0

    for batch in pf.iter_batches(batch_size=BATCH_SIZE, columns=["arxiv_id", "title", "authors", "created"]):
        aids = batch.column("arxiv_id").to_pylist()
        titles = batch.column("title").to_pylist()
        authors_col = batch.column("authors").to_pylist()
        created_col = batch.column("created").to_pylist()

        for aid, ax_title, ax_authors_raw, ax_created in zip(aids, titles, authors_col, created_col):
            t_norm = norm_text(ax_title)
            cand_idxs = exact_title_index.get(t_norm)
            if not cand_idxs:
                continue

            ax_a_norm = norm_authors(ax_authors_raw)
            ax_a_set = set(ax_a_norm)
            ax_fl = (ax_a_norm[0], ax_a_norm[-1]) if ax_a_norm else None

            for idx in cand_idxs:
                if not or_authors_norm[idx]:
                    exact_cands[idx].append((aid, ax_created, 100.0, None, 100.0))
                    exact_methods[idx] = "title_only"
                else:
                    if not ax_a_set:
                        continue
                    inter = len(or_author_sets[idx] & ax_a_set)
                    denom = max(len(or_author_sets[idx]), len(ax_a_set))
                    overlap = inter / denom if denom > 0 else 0.0
                    fl_match = ax_fl is not None and or_first_last[idx] == ax_fl
                    if overlap >= 0.5 or fl_match:
                        exact_cands[idx].append((aid, ax_created, 100.0, overlap, 100.0))
                        exact_methods[idx] = "title_exact"

        seen_ax += len(aids)
        if seen_ax % 500_000 < BATCH_SIZE or seen_ax == total_ax:
            print(
                f"  [Pass 1] scanned {seen_ax:,}/{total_ax:,} arXiv rows | exact matched papers={len(exact_cands):,}",
                flush=True,
            )

    n_exact_vis = sum(1 for m in exact_methods.values() if m == "title_exact")
    n_exact_hid = sum(1 for m in exact_methods.values() if m == "title_only")
    print(
        f"Pass 1 done in {time.monotonic() - t1:.1f}s: "
        f"title_exact={n_exact_vis:,}, title_only={n_exact_hid:,}.",
        flush=True,
    )

    # ---------------- PASS 2: Fuzzy title (>=90) & Abstract fallback (>=90) ----------------
    t2 = time.monotonic()
    unmatched_vis = [
        idx for idx in range(n_papers) if idx not in exact_cands and len(or_authors_norm[idx]) > 0
    ]
    print(
        f"Pass 2: building author & first/last inverted indexes for {len(unmatched_vis):,} unmatched visible-author papers...",
        flush=True,
    )

    author_to_pids: dict[str, list[int]] = defaultdict(list)
    firstlast_to_pids: dict[tuple[str, str], list[int]] = defaultdict(list)
    or_abs_norm: dict[int, str] = {}

    for idx in unmatched_vis:
        for a in or_author_sets[idx]:
            author_to_pids[a].append(idx)
        fl = or_first_last[idx]
        if fl is not None:
            firstlast_to_pids[fl].append(idx)
        ab_n = norm_text(raw_abstracts[idx])
        if len(ab_n) >= MIN_ABSTRACT_NORM_LEN:
            or_abs_norm[idx] = ab_n

    fuzzy_cands: dict[int, list[tuple[str, str | None, float, float | None, float]]] = defaultdict(list)
    abstract_cands: dict[int, list[tuple[str, str | None, float, float | None, float]]] = defaultdict(list)

    print(
        f"Pass 2: streaming arxiv.parquet ({len(author_to_pids):,} unique unmatched authors, "
        f"{len(firstlast_to_pids):,} unique first+last pairs)...",
        flush=True,
    )
    seen_ax = 0
    title_checks = 0
    abs_checks = 0

    for batch in pf.iter_batches(
        batch_size=BATCH_SIZE,
        columns=["arxiv_id", "title", "authors", "created", "abstract"],
    ):
        aids = batch.column("arxiv_id").to_pylist()
        titles = batch.column("title").to_pylist()
        authors_col = batch.column("authors").to_pylist()
        created_col = batch.column("created").to_pylist()
        abstracts_col = batch.column("abstract").to_pylist()

        for aid, ax_title, ax_authors_raw, ax_created, ax_abs in zip(
            aids, titles, authors_col, created_col, abstracts_col
        ):
            ax_a_norm = norm_authors(ax_authors_raw)
            if not ax_a_norm:
                continue
            ax_a_set = set(ax_a_norm)
            n_ax_a = len(ax_a_set)
            ax_fl = (ax_a_norm[0], ax_a_norm[-1])

            hit_counts: dict[int, int] = {}
            for a in ax_a_set:
                plist = author_to_pids.get(a)
                if plist:
                    for idx in plist:
                        hit_counts[idx] = hit_counts.get(idx, 0) + 1

            fl_pids = firstlast_to_pids.get(ax_fl)
            if not hit_counts and not fl_pids:
                continue

            ax_title_norm: str | None = None

            if hit_counts:
                fl_set = set(fl_pids) if fl_pids else None
                for idx, inter in hit_counts.items():
                    denom = max(len(or_author_sets[idx]), n_ax_a)
                    overlap = inter / denom
                    fl_ok = fl_set is not None and idx in fl_set
                    if overlap >= 0.5 or fl_ok:
                        if ax_title_norm is None:
                            ax_title_norm = norm_text(ax_title)
                        t_or = or_titles_norm[idx]
                        if not t_or or not ax_title_norm:
                            continue
                        title_checks += 1
                        sim = fuzz.ratio(t_or, ax_title_norm, score_cutoff=TITLE_FUZZY_THRESHOLD)
                        if sim >= TITLE_FUZZY_THRESHOLD:
                            fuzzy_cands[idx].append((aid, ax_created, sim, overlap, sim))

            if fl_pids:
                ax_abs_norm: str | None = None
                for idx in fl_pids:
                    t_ab_or = or_abs_norm.get(idx)
                    if not t_ab_or:
                        continue
                    if ax_abs_norm is None:
                        ax_abs_norm = norm_text(ax_abs)
                    if len(ax_abs_norm) < MIN_ABSTRACT_NORM_LEN:
                        break
                    abs_checks += 1
                    ab_sim = fuzz.ratio(t_ab_or, ax_abs_norm, score_cutoff=ABSTRACT_FUZZY_THRESHOLD)
                    if ab_sim >= ABSTRACT_FUZZY_THRESHOLD:
                        if ax_title_norm is None:
                            ax_title_norm = norm_text(ax_title)
                        t_sim = (
                            fuzz.ratio(or_titles_norm[idx], ax_title_norm)
                            if (or_titles_norm[idx] and ax_title_norm)
                            else 0.0
                        )
                        inter = len(or_author_sets[idx] & ax_a_set)
                        overlap = inter / max(len(or_author_sets[idx]), n_ax_a)
                        abstract_cands[idx].append((aid, ax_created, ab_sim, overlap, t_sim))

        seen_ax += len(aids)
        if seen_ax % 500_000 < BATCH_SIZE or seen_ax == total_ax:
            print(
                f"  [Pass 2] scanned {seen_ax:,}/{total_ax:,} arXiv rows | "
                f"title_checks={title_checks:,} fuzzy_papers={len(fuzzy_cands):,} | "
                f"abs_checks={abs_checks:,} abs_papers={len(abstract_cands):,}",
                flush=True,
            )

    print(
        f"Pass 2 done in {time.monotonic() - t2:.1f}s: "
        f"fuzzy_papers={len(fuzzy_cands):,}, abstract_papers={len(abstract_cands):,}.",
        flush=True,
    )

    # ---------------- PASS 3: Resolve true v1 created dates ----------------
    all_cand_aids: set[str] = set()
    winning_tier: dict[int, tuple[str, list[tuple[str, str | None, float, float | None, float]]]] = {}
    multi_cand_papers = 0

    for idx in range(n_papers):
        if idx in exact_cands:
            cands = exact_cands[idx]
            meth = exact_methods[idx]
        elif idx in fuzzy_cands:
            cands = fuzzy_cands[idx]
            meth = "title_fuzzy"
        elif idx in abstract_cands:
            cands = abstract_cands[idx]
            meth = "abstract"
        else:
            continue
        winning_tier[idx] = (meth, cands)
        if len(cands) > 1:
            multi_cand_papers += 1
        for c in cands:
            all_cand_aids.add(c[0])

    print(
        f"Pass 3: resolving exact v1 dates for {len(all_cand_aids):,} unique candidate arXiv IDs "
        f"across {len(winning_tier):,} matched papers ({multi_cand_papers:,} with >1 candidate)...",
        flush=True,
    )
    v1_dates = fetch_v1_dates(sorted(all_cand_aids))

    # ---------------- Combine and pick earliest v1 created date ----------------
    out_arxiv_id: list[str | None] = []
    out_created: list[str | None] = []
    out_method: list[str | None] = []
    out_title_sim: list[float | None] = []
    out_overlap: list[float | None] = []

    method_counts: Counter[str] = Counter()
    per_year_counts: dict[int, Counter[str]] = defaultdict(Counter)
    v1_corrected_count = 0
    ym_mismatch_after = 0

    for idx in range(n_papers):
        yr = int(years[idx])
        wt = winning_tier.get(idx)
        if wt is None:
            aid, cr, meth, tsim, ov = None, None, None, None, None
        else:
            meth, cands = wt
            aid, cr, ov, tsim = pick_earliest_candidate(cands, v1_dates)
            # Check how often v1 date differed from OAI <created>
            for c in cands:
                if c[0] == aid:
                    if c[1] and cr and cr != c[1]:
                        v1_corrected_count += 1
                    break
            if aid and cr and len(aid) >= 4 and aid[:4].isdigit() and len(cr) >= 7:
                if aid[:4] != (cr[2:4] + cr[5:7]):
                    ym_mismatch_after += 1

        out_arxiv_id.append(aid)
        out_created.append(cr)
        out_method.append(meth)
        out_title_sim.append(round(tsim, 2) if tsim is not None else None)
        out_overlap.append(round(ov, 4) if ov is not None else None)

        label = meth if meth is not None else "no_match"
        method_counts[label] += 1
        per_year_counts[yr][label] += 1

    table = pa.table(
        {
            "paper_id": pa.array(paper_ids, type=pa.string()),
            "arxiv_id": pa.array(out_arxiv_id, type=pa.string()),
            "created": pa.array(out_created, type=pa.string()),
            "match_method": pa.array(out_method, type=pa.string()),
            "title_similarity": pa.array(out_title_sim, type=pa.float64()),
            "author_overlap": pa.array(out_overlap, type=pa.float64()),
        },
        schema=OUT_SCHEMA,
    )

    OUT_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = OUT_PARQUET.with_suffix(".parquet.tmp")
    pq.write_table(table, tmp_path, compression="snappy")
    os.replace(tmp_path, OUT_PARQUET)

    matched_total = n_papers - method_counts["no_match"]
    summary = {
        "total_papers": n_papers,
        "total_arxiv_records_scanned": total_ax,
        "matched_papers": matched_total,
        "unique_candidate_arxiv_ids": len(all_cand_aids),
        "multi_candidate_papers": multi_cand_papers,
        "v1_dates_corrected_vs_oai_created": v1_corrected_count,
        "yymm_diff_after_v1_resolution": ym_mismatch_after,
        "method_counts": dict(method_counts),
        "per_year": {str(y): dict(c) for y, c in sorted(per_year_counts.items())},
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    OUT_SUMMARY.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"Wrote {OUT_PARQUET} ({n_papers:,} rows; matched={matched_total:,} / {matched_total / n_papers * 100:.1f}%; "
        f"v1_corrected={v1_corrected_count:,}; yymm_diff_after={ym_mismatch_after:,}; "
        f"counts={dict(method_counts)}) in {time.monotonic() - t0:.1f}s.",
        flush=True,
    )


if __name__ == "__main__":
    main()
