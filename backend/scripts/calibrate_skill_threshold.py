"""Choose the skill-matching threshold of each model from hand-written pairs.

Every pair of ml/skill_pairs.py is embedded and its cosine similarity
computed. The threshold is the value that best separates EQUIVALENT pairs
(should match) from DIFFERENT pairs (should not): it maximizes balanced
accuracy, the mean of the share of equivalent pairs above it and the share
of different pairs below it. When several values tie, the middle of the
best interval is kept, which leaves the largest margin on both sides.

The misclassified pairs are listed, for the error discussion of the report.
No database is needed.

Usage (from the backend folder):
    python -m scripts.calibrate_skill_threshold
    python -m scripts.calibrate_skill_threshold --models main baseline
"""
import argparse
import sys

import numpy as np

from ml.embeddings import embed_texts, prefix_for, resolve_model
from ml.skill_pairs import DIFFERENT, EQUIVALENT


def best_threshold(pos: np.ndarray, neg: np.ndarray) -> tuple[float, float]:
    """(threshold, balanced accuracy) separating pos (>= t) from neg (< t).

    Balanced accuracy only changes at observed similarities: with sorted
    distinct values v_0 < v_1 < ..., every t in (v_{i-1}, v_i] gives the same
    result as t = v_i. The best values v_lo..v_hi (first contiguous run)
    therefore define a best interval (v_{lo-1}, v_hi], and its midpoint is
    returned: the threshold farthest from both kinds of error.
    """
    values = np.unique(np.concatenate([pos, neg]))
    accs = np.array([((pos >= t).mean() + (neg < t).mean()) / 2 for t in values])
    best_acc = accs.max()
    lo = int(np.flatnonzero(np.isclose(accs, best_acc))[0])
    hi = lo
    while hi + 1 < len(values) and np.isclose(accs[hi + 1], best_acc):
        hi += 1
    lower = values[lo - 1] if lo > 0 else values[lo] - 0.05
    return float((lower + values[hi]) / 2), float(best_acc)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", nargs="+", default=["main", "baseline"])
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from sentence_transformers import SentenceTransformer

    print(f"{len(EQUIVALENT)} equivalent pairs, {len(DIFFERENT)} different pairs\n")
    for alias in args.models:
        name = resolve_model(alias)
        model = SentenceTransformer(name, device="cpu")
        sims = {}
        prefix = prefix_for(name, "symmetric")
        for label, pairs in (("equivalent", EQUIVALENT), ("different", DIFFERENT)):
            a, _ = embed_texts(model, [p[0] for p in pairs], prefix=prefix)
            b, _ = embed_texts(model, [p[1] for p in pairs], prefix=prefix)
            sims[label] = (a * b).sum(axis=1)
        pos, neg = sims["equivalent"], sims["different"]
        t, acc = best_threshold(pos, neg)
        print(f"[{alias}] {name}")
        print(f"  equivalent: median {np.median(pos):.3f}  min {pos.min():.3f}  max {pos.max():.3f}")
        print(f"  different:  median {np.median(neg):.3f}  min {neg.min():.3f}  max {neg.max():.3f}")
        print(f"  threshold {t:.3f}  balanced accuracy {acc:.3f}  "
              f"(equivalent kept {(pos >= t).mean():.0%}, different rejected {(neg < t).mean():.0%})")
        for label, pairs, values, wrong in (("equivalent below", EQUIVALENT, pos, pos < t),
                                            ("different above", DIFFERENT, neg, neg >= t)):
            for (x, y), v in sorted(zip(np.array(pairs, dtype=object)[wrong], values[wrong]),
                                    key=lambda p: p[1]):
                print(f"    {label}: {v:.3f}  {x} / {y}")
        print()


if __name__ == "__main__":
    main()
