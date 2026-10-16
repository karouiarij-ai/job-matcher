"""Pooling: which (CV, offer) pairs are judged by the annotators.

Judging all 906 offers for 34 CVs (about 30,000 pairs) is out of reach, so the
test collection is built by pooling, the method used by TREC: every system
under comparison ranks the catalogue for a CV, and the union of their top-d
offers is judged. An offer that no system places in its top d is assumed not
relevant. With d at least the cut-off of the metrics (k = 10), Precision@10
and NDCG@10 of every pooled system are computed on judged pairs only.

Three properties keep the judgments valid:

- Blind: a pair is shown without its score or the systems that retrieved it,
  and the pairs of a CV are shuffled, so the position on screen says nothing
  about a system's rank. The provenance (system -> rank) is kept in the pool
  file for the analysis, never in the labeling tool.
- Stable: the shuffle is seeded by the CV id, and a pool is only ever
  extended. When new systems are added (e.g. the larger embedding models),
  the pairs already judged keep their place and only the new pairs are
  appended, in a new round, so no judgment is lost or has to be redone.
- Reproducible: the pool records the systems, the depth and the catalogue it
  was drawn from (the highest offer id), so the evaluation can rank the same
  catalogue later, after the daily scraping has added and retired offers.
  Every later round, and the evaluation itself, ranks the first round's
  catalogue (Filters.catalog_max_id), never the current one: a system pooled
  in round 2 must compete on the offers the round-1 systems saw.
"""
from __future__ import annotations

import random
from collections.abc import Iterable, Mapping

DEFAULT_DEPTH = 10


def pair_id(cv_key: str, offer_id: int) -> str:
    """Identifier of a judgment, shared by the pool, the tool and the label files."""
    return f"{cv_key}:{offer_id}"


def union_runs(runs: Mapping[str, list[int]], depth: int = DEFAULT_DEPTH) -> dict[int, dict[str, int]]:
    """Union of the top-depth offers of every system, with each offer's provenance.

    runs maps a system name to its ranked offer ids (best first). Returns
    {offer_id: {system: rank}} (ranks start at 1), in order of first
    appearance, so the result does not depend on set ordering.
    """
    if depth < 1:
        raise ValueError(f"depth must be at least 1, got {depth}")
    pooled: dict[int, dict[str, int]] = {}
    for system, ranking in runs.items():
        for rank, offer_id in enumerate(ranking[:depth], 1):
            pooled.setdefault(int(offer_id), {})[system] = rank
    return pooled


def shuffled(items: list, seed: str) -> list:
    """A copy of items in a random order that depends only on the seed."""
    out = list(items)
    random.Random(seed).shuffle(out)
    return out


def extend_cv_pool(pairs: list[dict], pooled: Mapping[int, Mapping[str, int]],
                   cv_key: str, round_no: int) -> tuple[list[dict], int]:
    """Add newly pooled offers to the pairs of one CV, without reordering the old ones.

    pairs: the CV's current pairs, [{"offer_id", "round", "runs"}] in display
    order. Offers already in the pool get the new provenance merged into their
    runs; new offers are shuffled (seed: CV id and round) and appended with
    this round number. Returns the new list and the number of pairs added.
    """
    by_offer = {p["offer_id"]: p for p in pairs}
    out = [dict(p, runs=dict(p["runs"])) for p in pairs]
    index = {p["offer_id"]: p for p in out}
    new = []
    for offer_id, runs in pooled.items():
        if offer_id in by_offer:
            index[offer_id]["runs"].update(runs)
        else:
            new.append({"offer_id": offer_id, "round": round_no, "runs": dict(runs)})
    new.sort(key=lambda p: p["offer_id"])          # shuffle input independent of system order
    out.extend(shuffled(new, f"{cv_key}#{round_no}"))
    return out, len(new)


def select_subset(sectors: Mapping[str, str], n: int, seed: str = "second-annotator",
                  exclude: Iterable[str] = ()) -> list[str]:
    """Pick n CVs covering as many sectors as possible, for the second annotator.

    Round-robin over sectors, largest first (ties by name): one CV from each
    sector, then a second one from each, and so on, so a small subset spans
    the sectors instead of following the IT-heavy distribution. Within a
    sector, the CV is drawn at random with a fixed seed. Returns CV ids in
    selection order.
    """
    excluded = set(exclude)
    groups: dict[str, list[str]] = {}
    for cv_key in sorted(sectors):
        if cv_key not in excluded:
            groups.setdefault(sectors[cv_key] or "Unassigned", []).append(cv_key)
    queues = {s: shuffled(cvs, f"{seed}#{s}") for s, cvs in groups.items()}
    order = sorted(queues, key=lambda s: (-len(queues[s]), s))
    picked: list[str] = []
    while len(picked) < n and any(queues.values()):
        for sector in order:
            if queues[sector] and len(picked) < n:
                picked.append(queues[sector].pop(0))
    return picked


def labeling_order(cv_keys: Iterable[str], subsets: Mapping[str, Mapping]) -> list[str]:
    """Order in which the main annotator labels the CVs: shared CVs first.

    The warm-up CVs of the other annotators come first (both annotators label
    them and compare, which calibrates the guide before any counted label),
    then the CVs shared with another annotator (so agreement can be measured
    as soon as they finish), then the rest. Each group keeps the input order.
    """
    keys = list(cv_keys)
    warmups = [s.get("warmup") for s in subsets.values()]
    shared = [k for s in subsets.values() for k in s.get("cvs", [])]
    order = []
    for k in warmups + shared + keys:
        if k in keys and k not in order:
            order.append(k)
    return order


def catalog_snapshot(pool: dict, current: dict) -> dict:
    """The catalogue every round ranks: the first round's, or the current one for a new pool.

    current: {"max_offer_id", "eligible_offers"} measured now. The snapshot
    has the same keys.
    """
    rounds = pool.get("rounds") or []
    return dict(rounds[0]["catalog"]) if rounds else dict(current)


def check_snapshot(snapshot: dict, offers_in_snapshot_now: int) -> None:
    """Refuse to rank a snapshot whose offers changed since it was recorded.

    offers_in_snapshot_now: the non-duplicate offers with an id up to the
    snapshot's highest id, counted now. Offers scraped later have higher ids
    and do not count; a difference therefore means offers of the snapshot
    were deleted, re-flagged as duplicates, or were inactive when it was
    taken, and the pooled rankings can no longer be reproduced.
    """
    expected = snapshot["eligible_offers"]
    if offers_in_snapshot_now != expected:
        raise ValueError(
            f"the catalogue of the pool changed: {offers_in_snapshot_now} non-duplicate offers "
            f"with id <= {snapshot['max_offer_id']} now, {expected} when the pool was drawn")


def round_pairs(pool: dict, round_no: int) -> set[str]:
    """Pair ids added by one round of pooling (the pairs a new round's kit must judge)."""
    known = {r["round"] for r in pool.get("rounds", [])}
    if round_no not in known:
        raise ValueError(f"round {round_no} is not in the pool (rounds: {sorted(known)})")
    return {pair_id(cv, p["offer_id"]) for cv, e in pool["cvs"].items()
            for p in e["pairs"] if p["round"] == round_no}


def pool_size(pool: dict) -> int:
    """Number of pairs in a pool."""
    return sum(len(cv["pairs"]) for cv in pool["cvs"].values())


def pool_stats(pool: dict) -> dict:
    """Pairs per CV (min, median, max) and per round, and how many pairs each system contributed."""
    sizes = sorted(len(cv["pairs"]) for cv in pool["cvs"].values())
    per_round: dict[int, int] = {}
    per_system: dict[str, int] = {}
    unique: dict[str, int] = {}
    for cv in pool["cvs"].values():
        for p in cv["pairs"]:
            per_round[p["round"]] = per_round.get(p["round"], 0) + 1
            for system in p["runs"]:
                per_system[system] = per_system.get(system, 0) + 1
            if len(p["runs"]) == 1:
                only = next(iter(p["runs"]))
                unique[only] = unique.get(only, 0) + 1
    return {
        "cvs": len(sizes),
        "pairs": sum(sizes),
        "per_cv": (sizes[0], sizes[len(sizes) // 2], sizes[-1]) if sizes else (0, 0, 0),
        "per_round": dict(sorted(per_round.items())),
        "per_system": dict(sorted(per_system.items())),
        "unique_to_system": dict(sorted(unique.items())),
    }
