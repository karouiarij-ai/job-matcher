"""Error analysis of the ranking experiments: the pure parts.

Three questions, each answered with numbers rather than examples alone:

1. Where does each system fail? NDCG@10 per sector (sector_table), from the
   per-CV results of run_experiments.

2. Is a field informative for a model, whatever its scale? For every CV,
   the field's similarities of the judged offers are compared between the
   relevant offers (label >= 2) and the non-relevant ones (label 0) with the
   AUC: the probability that a relevant offer scores higher than a
   non-relevant one. The AUC depends only on the order of the scores, so it
   compares models whose similarity scales differ (multilingual-e5-base
   gives about 0.8 to unrelated texts, MiniLM about 0.2).

3. Does the scale of a field decide its real influence? Late fusion adds
   w_k * cos_k. A field whose similarities barely vary from one offer to
   the next moves the ranking little, whatever its weight: what reorders
   offers is w_k times the spread of cos_k. The *effective weight* of a
   field is that product, normalized over the fields:

       eff_k = w_k * sd_k / sum_j w_j * sd_j

   where sd_k is the standard deviation of the field's similarity across the
   eligible offers of the CV. The same reasoning applies to the requirement
   penalties: they subtract S * alpha * (1 - fit) from the fused score S. The
   *penalty-to-spread ratio* compares the typical subtraction with the
   spread of S among the best offers; a ratio near or above 1 means the
   rules, not the content, decide the order at the top of the list.

The "compressed score scale" hypothesis predicts, for E5: AUCs comparable to
the other models (its fields are informative), a much smaller spread, hence
a penalty-to-spread ratio far above the other models and an effective weight
of coverage (a [0, 1] quantity, not compressed) that crushes the cosine
fields. If instead E5's AUCs are low, the model itself is the problem.
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict

import numpy as np

RELEVANT, NON_RELEVANT = 2, 0       # graded labels: relevant from 2, clearly non-relevant at 0
TOP_N = 50                          # "best offers" for the penalty-to-spread ratio


# ---------------------------------------------------------------- AUC
def auc(relevant: list[float], non_relevant: list[float]) -> float | None:
    """P(a relevant score > a non-relevant score), ties counting one half (Mann-Whitney)."""
    if not relevant or not non_relevant:
        return None
    from scipy.stats import rankdata

    values = np.asarray(list(relevant) + list(non_relevant), dtype=float)
    ranks = rankdata(values)
    n1, n0 = len(relevant), len(non_relevant)
    u = ranks[:n1].sum() - n1 * (n1 + 1) / 2
    return float(u / (n1 * n0))


def field_table(rows) -> dict[int, dict[str, float]]:
    """(offer_id, field, value) rows -> {offer_id: {field: value}}."""
    out: dict[int, dict[str, float]] = defaultdict(dict)
    for oid, field, value in rows:
        out[int(oid)][field] = float(value)
    return dict(out)


def judged_split(per_offer: dict[int, dict[str, float]], judgments: dict, field: str):
    """Values of one field for the relevant and the non-relevant judged offers."""
    rel, non = [], []
    for oid, label in judgments.items():
        value = per_offer.get(int(oid), {}).get(field)
        if value is None:
            continue
        if label >= RELEVANT:
            rel.append(value)
        elif label <= NON_RELEVANT:
            non.append(value)
    return rel, non


# ---------------------------------------------------------------- scale and influence
def spread(values: list[float]) -> dict[str, float]:
    a = np.asarray(values, dtype=float)
    p10, p50, p90 = np.quantile(a, [0.1, 0.5, 0.9])
    return {"mean": float(a.mean()), "sd": float(a.std()), "p10": float(p10), "median": float(p50),
            "p90": float(p90), "range_80": float(p90 - p10)}


def effective_weights(per_offer: dict[int, dict[str, float]], weights: dict[str, float]) -> dict[str, float]:
    """w_k * sd_k, normalized: the share of the ranking each field can actually move."""
    raw = {}
    for field, w in weights.items():
        values = [f[field] for f in per_offer.values() if field in f]
        raw[field] = w * float(np.std(values)) if len(values) > 1 else 0.0
    total = sum(raw.values())
    return {f: (v / total if total else 0.0) for f, v in raw.items()}


def fused_scores(per_offer: dict[int, dict[str, float]], weights: dict[str, float]) -> dict[int, float]:
    """Weighted sum with weights renormalized over the fields present (as ml.late_fusion.fuse)."""
    out = {}
    for oid, fields in per_offer.items():
        present = {f: v for f, v in fields.items() if weights.get(f, 0) > 0}
        total = sum(weights[f] for f in present)
        if total:
            out[oid] = sum(weights[f] * v for f, v in present.items()) / total
    return out


def penalty_ratio(scores: dict[int, float], factors: dict[int, float], top_n: int = TOP_N) -> dict | None:
    """Typical penalty among the top offers, relative to the spread of their scores.

    Top offers by the score before penalties. 'penalty' is the mean of
    S * (1 - factor) over those offers (0 for an offer without a penalty),
    'spread' the standard deviation of S over them.
    """
    if len(scores) < 2:
        return None
    top = sorted(scores, key=lambda o: -scores[o])[:top_n]
    s = np.array([scores[o] for o in top])
    drops = np.array([scores[o] * (1 - factors.get(o, 1.0)) for o in top])
    sd = float(s.std())
    return {"penalty": float(drops.mean()), "spread": sd,
            "ratio": float(drops.mean() / sd) if sd > 0 else None,
            "penalized_share": float((drops > 0).mean())}


def rank_changes(scores: dict[int, float], factors: dict[int, float], k: int = 10) -> int:
    """How many of the top k before the penalties are still in the top k after them."""
    before = sorted(scores, key=lambda o: (-scores[o], o))[:k]
    after_scores = {o: v * factors.get(o, 1.0) for o, v in scores.items()}
    after = sorted(after_scores, key=lambda o: (-after_scores[o], o))[:k]
    return len(set(before) & set(after))


def single_field_ranking(per_offer: dict[int, dict[str, float]], field: str, k: int = 10) -> list[int]:
    """Offers ranked by one field alone (offers without the field are left out)."""
    have = [(o, f[field]) for o, f in per_offer.items() if field in f]
    return [o for o, _ in sorted(have, key=lambda t: (-t[1], t[0]))[:k]]


# ---------------------------------------------------------------- aggregation
def mean_or_none(values) -> float | None:
    v = [x for x in values if x is not None and not (isinstance(x, float) and math.isnan(x))]
    return statistics.fmean(v) if v else None


# ---------------------------------------------------------------- per-sector table
SECTOR_SYSTEMS = (
    ("tfidf", "TF-IDF"),
    ("early:main", "Early"),
    ("late+rules:main", "Final"),
    ("late+rules:baseline", "English"),
    ("late:e5", "E5 late"),
)
SECTOR_SHORT = {
    "Finance, banking & insurance": "Finance, banking \\& insurance",
    "Engineering & industry": "Engineering \\& industry",
    "HR & administration": "HR \\& administration",
    "Sales & commerce": "Sales \\& commerce",
    "Marketing & communication": "Marketing \\& communication",
}


def sector_means(per_cv_rows: list[dict], systems=SECTOR_SYSTEMS, metric: str = "NDCG@10"):
    """{sector: {"n": CVs, system: mean metric}} from the rows of per_cv.csv."""
    wanted = {s for s, _ in systems}
    acc: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    cvs: dict[str, set] = defaultdict(set)
    for r in per_cv_rows:
        if r["system"] in wanted:
            acc[r["sector"]][r["system"]].append(float(r[metric]))
            cvs[r["sector"]].add(r["cv_key"])
    return {sector: {"n": len(cvs[sector]), **{s: statistics.fmean(v) for s, v in d.items()}}
            for sector, d in acc.items()}


def sector_table(means: dict, overall: dict[str, float], systems=SECTOR_SYSTEMS,
                 order: list[str] | None = None) -> str:
    """Booktabs table: NDCG@10 per sector, best system of each row in bold."""
    order = order or sorted(means, key=lambda s: (-means[s]["n"], s))
    keys = [s for s, _ in systems]

    def row(label, n, values):
        best = max(v for v in values.values() if v is not None)
        cells = [(rf"\textbf{{{values[k]:.3f}}}" if abs(values[k] - best) < 5e-4 else f"{values[k]:.3f}")
                 if values.get(k) is not None else "--" for k in keys]
        return f"    {label} & {n} & " + " & ".join(cells) + r" \\"

    lines = [r"\begin{table}[H]", r"  \centering", r"  \small",
             r"  \caption{NDCG@10 per sector (mean over the CVs of the sector; best system of each row in bold)}",
             r"  \label{tab:sectors}",
             r"  \begin{tabular}{@{}lr" + "c" * len(keys) + r"@{}}", r"    \toprule",
             r"    \textbf{Sector} & \textbf{CVs} & " + " & ".join(rf"\textbf{{{lab}}}" for _, lab in systems)
             + r" \\", r"    \midrule"]
    for sector in order:
        lines.append(row(SECTOR_SHORT.get(sector, sector.replace("&", r"\&")), means[sector]["n"],
                         {k: means[sector].get(k) for k in keys}))
    lines += [r"    \midrule", row(r"\textit{All CVs}", sum(m["n"] for m in means.values()), overall),
              r"    \bottomrule", r"  \end{tabular}",
              r"  \par\smallskip\raggedright\footnotesize Final: late fusion (cosine) + rules, multilingual "
              r"MiniLM-L12 (the configuration of the application). English: the same method with the English "
              r"MiniLM-L6. E5 late: late fusion (cosine) without rules, multilingual E5-base. Sectors with one "
              r"or two CVs are indicative only.",
              r"\end{table}"]
    return "\n".join(lines) + "\n"
