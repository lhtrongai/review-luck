"""Write cloud/papers.parquet: the analysis papers with real labels, without paper IDs or author names,
so the long runs can go to the cloud. Paper IDs become row numbers in random order, the last author a number."""
import numpy as np
import pandas as pd

from analysis_data import CLOUD, real_papers
from sensitivity import confident_scores

d = real_papers(cloud=False)
c = confident_scores(d)[["paper_id", "scores"]].set_index("paper_id")["scores"]
d["confident_scores"] = d["paper_id"].map(c).map(lambda x: x if isinstance(x, np.ndarray) else np.array([]))
rng = np.random.default_rng()
d = d.iloc[rng.permutation(len(d))].reset_index(drop=True)
d["paper_id"] = "p" + d.index.astype(str)
d["last_author"] = "a" + pd.Series(pd.factorize(d["last_author"])[0]).astype(str)
for col in ("scores", "confident_scores"):
    d[col] = d[col].map(lambda x: np.asarray(x, float).tolist())
CLOUD.parent.mkdir(exist_ok=True)
d.to_parquet(CLOUD, index=False)
print(len(d), "papers,", sorted(d.columns))
