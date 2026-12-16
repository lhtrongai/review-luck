"""Institution prestige of every paper, in three groups, 2021 on.

top25:    an author at one of the 25 highest ranked institutions of CSRankings (all areas, world,
          2016-2026, read from csrankings.org on 17 December 2026);
industry: no such author, but one at a company in COMPANIES;
other:    neither, and at least one author with a known institution.
The institution is the one on the author's OpenReview profile for the year of submission, matched
by its web domain. AI_TOP25 is the same ranking limited to the AI areas, used as a check.

COMPANIES holds the companies with the most authorships at ICLR 2021-2026 in the dataset. Public and
non-profit research institutes are not companies and count as other.
Only counts of papers are printed.
"""
import numpy as np
import pandas as pd

TOP25 = {
    "Carnegie Mellon": ["cmu.edu"], "Tsinghua": ["tsinghua.edu.cn"], "UIUC": ["illinois.edu", "uiuc.edu"],
    "Shanghai Jiao Tong": ["sjtu.edu.cn"], "UC San Diego": ["ucsd.edu"], "Georgia Tech": ["gatech.edu"],
    "Peking": ["pku.edu.cn"], "Washington": ["washington.edu", "uw.edu"], "MIT": ["mit.edu"],
    "ETH Zurich": ["ethz.ch"], "Maryland": ["umd.edu"], "Zhejiang": ["zju.edu.cn"], "Cornell": ["cornell.edu"],
    "UC Berkeley": ["berkeley.edu"], "Nanyang": ["ntu.edu.sg"], "Michigan": ["umich.edu"], "HKUST": ["ust.hk"],
    "Northeastern": ["northeastern.edu"], "Stanford": ["stanford.edu"], "KAIST": ["kaist.ac.kr", "kaist.edu"],
    "NUS": ["nus.edu.sg", "nus.edu"], "Purdue": ["purdue.edu"], "Toronto": ["utoronto.ca", "toronto.edu"],
    "Nanjing": ["nju.edu.cn"], "NYU": ["nyu.edu"],
}
AI_TOP25 = {
    **{k: TOP25[k] for k in ["Tsinghua", "Peking", "Zhejiang", "Shanghai Jiao Tong", "Nanyang", "Carnegie Mellon",
                             "Nanjing", "UIUC", "KAIST", "NUS", "HKUST", "Cornell", "Maryland", "UC San Diego",
                             "Stanford"]},
    "Chinese Academy of Sciences": ["ia.ac.cn", "ict.ac.cn", "ucas.ac.cn", "ucas.edu.cn", "iie.ac.cn", "iscas.ac.cn",
                                    "amss.ac.cn", "siat.ac.cn", "cas.cn", "ios.ac.cn", "sia.cn"],
    "USTC": ["ustc.edu.cn"], "Harbin": ["hit.edu.cn"], "Fudan": ["fudan.edu.cn"], "Renmin": ["ruc.edu.cn"],
    "Seoul National": ["snu.ac.kr"], "MBZUAI": ["mbzuai.ac.ae"], "CUHK": ["cuhk.edu.hk"], "Wuhan": ["whu.edu.cn"],
    "Beihang": ["buaa.edu.cn"],
}
COMPANIES = """google.com deepmind.com waymo.com microsoft.com alibaba-inc.com antgroup.com huawei.com amazon.com
meta.com fb.com facebook.com bytedance.com tencent.com nvidia.com apple.com ibm.com adobe.com salesforce.com
kuaishou.com samsung.com baidu.com meituan.com sensetime.com lgresearch.ai navercorp.com naverlabs.com qualcomm.com
sony.com openai.com intel.com servicenow.com xiaomi.com gene.com vivo.com jd.com sea.com xiaohongshu.com oppo.com
bosch.com snapchat.com snap.com amd.com anthropic.com lixiang.com cohere.com""".split()


def matcher(domains):
    def hit(d):
        return any(d == x or d.endswith("." + x) for x in domains)
    return hit


def paper_prestige(top=TOP25):
    h = pd.read_parquet("data/processed/author_history.parquet",
                        columns=["paper_id", "year", "institution_domain_at_submission"])
    h = h[h["year"] >= 2021]
    d = h["institution_domain_at_submission"].str.lower().str.strip()
    names = pd.Series(d.dropna().unique())
    is_top = matcher([x for v in top.values() for x in v])
    is_company = matcher(COMPANIES)
    rank = dict(zip(names, np.where(names.map(is_top), 3, np.where(names.map(is_company), 2, 1))))
    best = d.map(rank).fillna(0).groupby(h["paper_id"]).max()
    return best.map({3: "top25", 2: "industry", 1: "other", 0: "unknown"}).rename("prestige")


if __name__ == "__main__":
    import dataset
    p = dataset.load()
    p = p[p["decided"] & (p["year"] >= 2021) & (p["n"] >= 4)]
    g = pd.read_parquet("data/processed/paper_groups.parquet")[["paper_id", "group"]]
    p = p.merge(g, on="paper_id").join(paper_prestige(), on="paper_id").join(
        paper_prestige(AI_TOP25).rename("prestige_ai"), on="paper_id")
    p = p[p["group"].isin(["first_time", "experienced"])]
    for c in ["prestige", "prestige_ai"]:
        t = p[p["year"] <= 2025].groupby(["group", c]).size().unstack(fill_value=0)
        print(t.to_string(), "\n")
    t = p.groupby(["year", "group", "prestige"]).size().unstack(fill_value=0)
    t.to_csv("results/prestige_sizes.csv")
    print(t.to_string())
