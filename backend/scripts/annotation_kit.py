"""Build the relevance pool, generate the labeling tools, and collect the labels.

Usage (from the backend folder):
    python -m scripts.annotation_kit pool                 # pool the top-10 of every system
    python -m scripts.annotation_kit pool --depth 10 --systems tfidf early:main
    python -m scripts.annotation_kit pool --models mpnet e5   # the 5 methods of these models
    python -m scripts.annotation_kit pool --from-runs --iteration2   # round 3, from the run files
    python -m scripts.annotation_kit kit --annotator arij --all --round 2
    python -m scripts.annotation_kit kit --annotator arij --all
    python -m scripts.annotation_kit kit --annotator a2 --subset 8
    python -m scripts.annotation_kit import path/to/labels_arij_202610142130.json
    python -m scripts.annotation_kit review --source arij
    python -m scripts.annotation_kit status

pool    Ranks the catalogue for every test-set CV with each system and adds the
        union of their top-d offers to data/annotation/pool.json. Running it
        again with new systems (e.g. new embedding models) only appends the
        offers not pooled yet, as a new round; judged pairs keep their place.
        Every round ranks the catalogue of the first round (offers up to its
        highest id), after checking that none of them has changed.
        --from-runs pools from the run files of run_experiments instead of
        ranking again (data/evaluation/runs), which also covers systems built
        from other runs (rank fusion, leave-one-CV-out choices); the runs must
        have been ranked for this pool and its catalogue. --iteration2 pools
        every system of iteration 2 (normalized, RRF and hybrid systems).
kit     Writes data/annotation/kit_<annotator>.html: the self-contained tool,
        with the anonymized profiles, the offers and the guide. --all gives
        every CV; --subset N picks N CVs spread over the sectors plus one
        warm-up CV, saved in subsets.json so later kits keep the same CVs.
        --round N keeps only the pairs added by round N (new systems), in
        a separate file; labels are kept under the same annotator.
import  Merges a labels file exported by the tool into
        data/annotation/labels/<annotator>.json (latest judgment wins).
adjudicate  Writes data/annotation/kit_<reference>-adjudicated.html with the
        pairs where two annotators differ by 2+ points, both labels shown,
        to settle together once both have finished.
freeze  Writes data/annotation/qrels.json: the final label of every pooled
        pair (first pass < review < adjudication), the ground truth of the
        experiments. Fails if a pooled pair has no label. Once the pool has
        pairs of iteration 2 (round 3 and later), it writes
        data/annotation/qrels_it2.json instead, and qrels.json stays the
        frozen ground truth of iteration 1 (v1.0 stays reproducible).
review  Writes data/annotation/kit_<source>-review.html with the pairs labeled
        too fast (2s and 3s under 4 s, 1s under 3 s, CVs labeled 0 throughout),
        to judge again without seeing the first label. Pairs already reviewed
        are not proposed again, so it can be run after each round.
status  Progress, label distribution and labeling time per annotator, and the
        number of pairs labeled by both.

Systems: tfidf, and for each embedding model alias (main, baseline, mpnet, e5) or full
model name: early, late (cosine skills), coverage (late fusion with skill
coverage), each late variant with or without the experience and education
penalties (+rules). Hard filters are those of the application's default:
the languages the candidate can read.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from evaluation.kit import (build_kit, cv_sections_for_display, disagreements, final_labels,
                            mask_name, merge_labels, offer_for_display, profile_for_display,
                            pending_review, read_export, render_tool, select_review_pairs)
from evaluation.pooling import (DEFAULT_DEPTH, catalog_snapshot, check_snapshot, extend_cv_pool,
                                labeling_order, pair_id, pool_stats, round_pairs, select_subset,
                                union_runs)

ROOT = Path(__file__).resolve().parents[2]
ANNOTATION_DIR = ROOT / "data" / "annotation"
POOL_FILE = ANNOTATION_DIR / "pool.json"
SUBSETS_FILE = ANNOTATION_DIR / "subsets.json"
LABELS_DIR = ANNOTATION_DIR / "labels"
GUIDE_FILE = ROOT / "docs" / "annotation_guide.md"
CVS_DIR = ROOT / "data" / "cvs"
SECTORS_CSV = CVS_DIR / "sectors.csv"

METHODS = ("early", "late", "late+rules", "coverage", "coverage+rules")
# Iteration 2: the late-fusion methods ranked on per-CV normalized scores
# (ml/late_fusion.py); kept apart so the pooled iteration 1 systems are unchanged.
ITERATION2_METHODS = ("late+norm", "late+rules+norm", "coverage+norm", "coverage+rules+norm",
                      "hybrid10", "hybrid20", "hybrid30", "hybrid40", "hybrid50")
DEFAULT_MODELS = ("main", "baseline")
DEFAULT_SYSTEMS = ["tfidf"] + [f"{m}:{a}" for a in DEFAULT_MODELS for m in METHODS]


# ---------------------------------------------------------------- files
def read_json(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)          # never leave a half-written pool or labels file


def load_pool() -> dict:
    pool = read_json(POOL_FILE)
    if pool is None:
        raise SystemExit("No pool yet: run `python -m scripts.annotation_kit pool` first.")
    return pool


def all_pair_ids(pool: dict) -> set[str]:
    return {pair_id(cv, p["offer_id"]) for cv, e in pool["cvs"].items() for p in e["pairs"]}


# ---------------------------------------------------------------- systems
def parse_system(name: str) -> tuple[str, str | None]:
    method, _, alias = name.partition(":")
    if method == "tfidf" and not alias:
        return method, None
    if method not in METHODS + ITERATION2_METHODS or not alias:
        raise SystemExit(f"Unknown system {name!r}: expected tfidf or <method>:<model> with "
                         f"method in {', '.join(METHODS + ITERATION2_METHODS)}")
    return method, alias


def run_system(conn, name: str, candidate_id: int, depth: int, filters, tfidf_index) -> list[int]:
    from ml.embeddings import resolve_model
    from ml.late_fusion import RULE_PENALTIES, recommend_late
    from ml.recommend import recommend_early
    from ml.tfidf import recommend_tfidf

    method, alias = parse_system(name)
    if method.startswith("hybrid"):
        from ml.hybrid import recommend_hybrid
        recs = recommend_hybrid(conn, tfidf_index, candidate_id, resolve_model(alias),
                                int(method[len("hybrid"):]) / 100, depth, filters)
    elif method == "tfidf":
        recs = recommend_tfidf(conn, tfidf_index, candidate_id, depth, filters)
    elif method == "early":
        recs = recommend_early(conn, candidate_id, resolve_model(alias), depth, filters)
    else:
        base, *options = method.split("+")
        recs = recommend_late(conn, candidate_id, resolve_model(alias), depth, filters,
                              skills="coverage" if base == "coverage" else "cosine",
                              penalties=RULE_PENALTIES if "rules" in options else None,
                              normalize="norm" in options)
    return [r.offer_id for r in recs]


def needs_tfidf(systems) -> bool:
    """Whether a list of systems needs the TF-IDF index (TF-IDF itself or a hybrid)."""
    return any(s == "tfidf" or s.startswith("hybrid") for s in systems)


def pool_from_run_files(pool: dict, systems: list[str], depth: int, round_no: int) -> tuple[int, list[str]]:
    """Add the top-depth offers of existing run files to the pool, as round `round_no`.

    Returns (pairs added, systems without a run file). Runs ranked for another
    pool or another catalogue are refused: their offers could not be judged
    against the same ground truth.
    """
    from scripts.run_experiments import run_file

    snapshot = pool["rounds"][0]["catalog"]
    runs, missing = {}, []
    for name in systems:
        path = run_file(name)
        if not path.exists():
            missing.append(name)
            continue
        data = read_json(path)
        if data.get("kit_id") != pool["kit_id"] or data.get("catalog") != snapshot:
            raise SystemExit(f"{path.name} was ranked for another pool or catalogue; rank it again")
        runs[name] = data["runs"]
    added_total = 0
    for cv_key in sorted(pool["cvs"]):
        entry = pool["cvs"][cv_key]
        cv_runs = {name: r[cv_key] for name, r in runs.items() if cv_key in r}
        entry["pairs"], added = extend_cv_pool(entry["pairs"], union_runs(cv_runs, depth),
                                               cv_key, round_no)
        added_total += added
    return added_total, missing


def systems_from_args(args) -> list[str]:
    """--systems as given, or the five methods of each --models alias, or the defaults."""
    if args.systems and args.models:
        raise SystemExit("give --systems or --models, not both")
    if args.models:
        return [f"{m}:{a}" for a in args.models for m in METHODS]
    return args.systems or DEFAULT_SYSTEMS


def check_catalog(conn, snapshot: dict) -> None:
    """Stop if the offers of the pool's catalogue changed (see pooling.check_snapshot)."""
    n = conn.execute("SELECT count(*) FROM offers WHERE NOT is_duplicate AND id <= %s",
                     (snapshot["max_offer_id"],)).fetchone()[0]
    try:
        check_snapshot(snapshot, n)
    except ValueError as e:
        raise SystemExit(f"{e}. The pooled rankings cannot be reproduced on this catalogue: "
                         "find which offers changed before pooling or evaluating again.")


def embedded_models(conn, candidate_id: int) -> set[str]:
    rows = conn.execute("SELECT DISTINCT model FROM candidate_embeddings WHERE candidate_id = %s",
                        (candidate_id,))
    return {r[0] for r in rows}


# ---------------------------------------------------------------- commands
def cmd_pool(args) -> None:
    import psycopg

    from app.config import settings
    from ml.embeddings import resolve_model
    from ml.recommend import Filters, candidate_languages
    from ml.tfidf import build_tfidf_index

    now = datetime.now()
    if args.from_runs:
        cmd_pool_from_runs(args, now)
        return
    systems = systems_from_args(args)
    for name in systems:
        parse_system(name)
    pool = read_json(POOL_FILE) or {
        "format": "jobmatcher-pool/1",
        "kit_id": "pool-" + now.strftime("%Y%m%d%H%M"),
        "created_at": now.isoformat(timespec="seconds"),
        "rounds": [], "cvs": {},
    }
    round_no = len(pool["rounds"]) + 1
    t_start = time.perf_counter()
    with psycopg.connect(settings.database_url) as conn:
        cands = conn.execute("SELECT id, cv_key FROM candidates WHERE source = 'test_set' "
                             "AND status = 'ready' ORDER BY cv_key").fetchall()
        if not cands:
            raise SystemExit("No test-set candidate in the database.")
        max_offer_id, eligible = conn.execute(
            "SELECT max(id), count(*) FILTER (WHERE is_active AND NOT is_duplicate) FROM offers"
        ).fetchone()
        snapshot = catalog_snapshot(pool, {"max_offer_id": max_offer_id, "eligible_offers": eligible})
        check_catalog(conn, snapshot)
        if snapshot["max_offer_id"] != max_offer_id:
            print(f"Ranking the pool's catalogue: offers up to id {snapshot['max_offer_id']} "
                  f"({snapshot['eligible_offers']} offers); {max_offer_id - snapshot['max_offer_id']} "
                  "newer ids are left out")
        cap = snapshot["max_offer_id"]
        index = build_tfidf_index(conn, cap) if needs_tfidf(systems) else None
        added_total, skipped = 0, Counter()
        for cid, cv_key in cands:
            filters = Filters(languages=candidate_languages(conn, cid) or None, catalog_max_id=cap)
            have = embedded_models(conn, cid)
            runs = {}
            for name in systems:
                _, alias = parse_system(name)
                if alias and resolve_model(alias) not in have:
                    skipped[name] += 1
                    continue
                runs[name] = run_system(conn, name, cid, args.depth, filters, index)
            entry = pool["cvs"].setdefault(cv_key, {"candidate_id": cid, "pairs": []})
            entry["pairs"], added = extend_cv_pool(entry["pairs"], union_runs(runs, args.depth),
                                                   cv_key, round_no)
            added_total += added
            print(f"  {cv_key}: {len(entry['pairs'])} pairs (+{added})")
    if added_total == 0:
        print("\nNo new pair: the pool already contains the top offers of these systems.")
    pool["rounds"].append({
        "round": round_no, "at": now.isoformat(timespec="seconds"), "depth": args.depth,
        "systems": systems, "added": added_total,
        "catalog": snapshot,
    })
    write_json(POOL_FILE, pool)
    for name, n in skipped.items():
        print(f"WARNING {name}: skipped for {n} CVs without embeddings for this model")
    stats = pool_stats(pool)
    lo, med, hi = stats["per_cv"]
    print(f"\nRound {round_no}: +{added_total} pairs in {time.perf_counter() - t_start:.0f} s. "
          f"Pool: {stats['pairs']} pairs for {stats['cvs']} CVs (per CV: min {lo}, median {med}, max {hi})")
    print("Offers found by only one system (what each system adds to the pool):")
    for name in systems:
        print(f"  {name:<24} {stats['unique_to_system'].get(name, 0)}")
    print(f"Written to {POOL_FILE.relative_to(ROOT)}")


def cmd_pool_from_runs(args, now) -> None:
    from evaluation.experiments import HYBRID_LOCO, RRF_SYSTEMS, hybrid_systems, iteration2_systems

    pool = read_json(POOL_FILE)
    if not pool:
        raise SystemExit("No pool yet: --from-runs extends an existing pool.")
    if args.iteration2:
        # The leave-one-CV-out run only re-uses rankings of the hybrid systems,
        # so pooling these covers it.
        systems = iteration2_systems() + list(RRF_SYSTEMS) + hybrid_systems()
    elif args.systems:
        systems = args.systems
    else:
        raise SystemExit("--from-runs needs --systems or --iteration2")
    round_no = len(pool["rounds"]) + 1
    added, missing = pool_from_run_files(pool, systems, args.depth, round_no)
    if missing:
        raise SystemExit(f"No run file for {len(missing)} systems: {', '.join(missing)}. "
                         "Rank (or fuse) them first; nothing was pooled.")
    if added == 0:
        print("No new pair: every top offer of these systems is already judged.")
        return
    pool["rounds"].append({
        "round": round_no, "at": now.isoformat(timespec="seconds"), "depth": args.depth,
        "systems": systems, "added": added, "from_runs": True,
        "catalog": pool["rounds"][0]["catalog"],
    })
    write_json(POOL_FILE, pool)
    stats = pool_stats(pool)
    lo, med, hi = stats["per_cv"]
    new_per_cv = sorted(sum(p["round"] == round_no for p in cv["pairs"]) for cv in pool["cvs"].values())
    print(f"Round {round_no}: +{added} pairs from {len(systems)} run files "
          f"(per CV: min {new_per_cv[0]}, median {new_per_cv[len(new_per_cv) // 2]}, max {new_per_cv[-1]}). "
          f"Pool: {stats['pairs']} pairs for {stats['cvs']} CVs (per CV: min {lo}, median {med}, max {hi})")
    print(f"Written to {POOL_FILE.relative_to(ROOT)}")
    print(f"Next: python -m scripts.annotation_kit kit --annotator arij --all --round {round_no}")


def load_display_data(pool: dict, cv_keys: list[str]) -> tuple[dict, dict]:
    import psycopg

    from app.config import settings

    offer_ids = sorted({p["offer_id"] for k in cv_keys for p in pool["cvs"][k]["pairs"]})
    with psycopg.connect(settings.database_url) as conn:
        profiles = {k: profile_for_display(p) for k, p in conn.execute(
            "SELECT cv_key, profile FROM candidates WHERE cv_key = ANY(%s)", (cv_keys,))}
        offers = {row[0]: offer_for_display(*row) for row in conn.execute(
            "SELECT id, title, company, contract_type, description, raw FROM offers "
            "WHERE id = ANY(%s)", (offer_ids,))}
    return profiles, offers


def load_cv_texts(cv_keys: list[str]) -> dict[str, list[dict]]:
    """Redacted CV sections, read again from the source files.

    The parser's local index (data/cvs/parsed/index.json, never committed)
    maps each anonymous id to its file name. The text goes through the same
    extraction and redaction as for parsing, so names and contact details are
    removed exactly as they were for the systems.
    """
    from processing.cv_sections import redact_contact, split_sections
    from processing.cv_text import extract_cv_text

    index = read_json(CVS_DIR / "parsed" / "index.json", {})
    files = {p.name: p for p in CVS_DIR.rglob("*")
             if p.suffix.lower() in {".pdf", ".docx"} and "excluded" not in p.parts[-2]}
    texts, missing, no_name = {}, [], []
    for cv_key in cv_keys:
        path = files.get(index.get(cv_key, ""))
        if path is None:
            missing.append(cv_key)
            continue
        text, contact = redact_contact(extract_cv_text(str(path)).text)
        if not contact.name:
            no_name.append(cv_key)
        texts[cv_key] = mask_name(cv_sections_for_display(split_sections(text)), contact.name)
    if missing:
        print(f"WARNING CV file not found for {len(missing)} CVs, shown by their parsed "
              f"profile instead: {', '.join(missing)}")
    if no_name:
        print(f"CHECK no name detected in {len(no_name)} CVs: open them in the tool and make "
              f"sure no name is visible before sending a kit: {', '.join(no_name)}")
    return texts


def cmd_kit(args) -> None:
    from scripts.cv_stats import load_sectors

    pool = load_pool()
    pooled = sorted(pool["cvs"])
    warmup = None
    only = None
    if args.round:
        try:
            only = round_pairs(pool, args.round)
        except ValueError as e:
            raise SystemExit(str(e))
        print(f"Round {args.round}: {len(only)} new pairs")
    if args.all:
        # Warm-ups and CVs shared with other annotators first (see labeling_order)
        others = {k: v for k, v in read_json(SUBSETS_FILE, {}).items() if k != args.annotator}
        if not others:
            print("WARNING no other annotator's subset yet: generate their kit first "
                  "so that shared CVs come first in this one")
        cv_keys = labeling_order(pooled, others)
        shared = {k for s in others.values() for k in s.get("cvs", []) + [s.get("warmup")]}
        n_shared = sum(1 for k in cv_keys if k in shared)
        if n_shared:
            print(f"First {n_shared} CVs are shared with: {', '.join(others)} "
                  f"(warm-up first: {', '.join(s['warmup'] for s in others.values() if s.get('warmup'))})")
    else:
        subsets = read_json(SUBSETS_FILE, {})
        chosen = subsets.get(args.annotator)
        if chosen is None or args.reselect:
            sectors = {k: v for k, v in load_sectors(SECTORS_CSV).items() if k in pool["cvs"]}
            if len(sectors) < len(pooled):
                print(f"WARNING {len(pooled) - len(sectors)} pooled CVs have no sector in "
                      f"{SECTORS_CSV.name}: they are left out of the selection")
            picked = select_subset(sectors, args.subset)
            warm = select_subset(sectors, 1, seed="warm-up", exclude=picked)
            chosen = {"cvs": picked, "warmup": warm[0] if warm else None,
                      "sectors": {k: sectors[k] for k in picked + warm}}
            subsets[args.annotator] = chosen
            write_json(SUBSETS_FILE, subsets)
        if chosen.get("pairs"):
            if args.round:
                raise SystemExit("--round applies to labeling kits, not to review or adjudication kits")
            write_kit(pool, args.annotator, chosen["cvs"], None, set(chosen["pairs"]),
                      chosen.get("shown"))
            return
        cv_keys, warmup = chosen["cvs"], chosen["warmup"]
        print("CVs: " + ", ".join(f"{k} ({chosen['sectors'].get(k, '?')})" for k in cv_keys))
        if warmup:
            print(f"Warm-up: {warmup} ({chosen['sectors'].get(warmup, '?')})")
    if args.round:
        # the warm-up served its purpose in round 1: its new pairs are judged like any other
        cv_keys = ([warmup] if warmup and warmup not in cv_keys else []) + cv_keys
        write_kit(pool, args.annotator, cv_keys, None, only, suffix=f"-round{args.round}")
        return
    write_kit(pool, args.annotator, cv_keys, warmup)


def write_kit(pool: dict, annotator: str, cv_keys: list[str], warmup: str | None,
              only_pairs: set[str] | None = None,
              shown_labels: dict[str, dict[str, int]] | None = None, suffix: str = "") -> None:
    keys = ([warmup] if warmup else []) + cv_keys
    profiles, offers = load_display_data(pool, keys)
    kit = build_kit(pool, annotator, cv_keys, profiles, offers, warmup,
                    cv_texts=load_cv_texts(keys), only_pairs=only_pairs,
                    shown_labels=shown_labels)
    out = ANNOTATION_DIR / f"kit_{annotator}{suffix}.html"
    out.write_text(render_tool(kit, GUIDE_FILE.read_text(encoding="utf-8")), encoding="utf-8")
    n = sum(len(c["pairs"]) for c in kit["cvs"])
    print(f"{out.relative_to(ROOT)}: {len(kit['cvs'])} CVs, {n} pairs, "
          f"{out.stat().st_size / 1e6:.1f} MB (about {n * 15 / 3600:.1f} h at 15 s per pair)")


def cmd_review(args) -> None:
    """Re-judge, blind, the labels given too fast: a separate kit and labels file.

    The review is stored under its own annotator id (<source>-review), so the
    tool starts empty and the earlier label is not shown: anchoring on it
    would defeat the purpose. The pairs labeled in both passes then measure
    the annotator's own consistency (test-retest), and the evaluation uses
    the review label where there is one.
    """
    pool = load_pool()
    source = read_json(LABELS_DIR / f"{args.source}.json")
    if source is None:
        raise SystemExit(f"No labels imported for {args.source}")
    name = f"{args.source}-review"
    reviewed = (read_json(LABELS_DIR / f"{name}.json") or {}).get("labels", {})
    reasons = pending_review(
        select_review_pairs(source["labels"], args.positive_seconds, args.one_seconds), reviewed)
    pairs = sorted({p for ps in reasons.values() for p in ps})
    if reviewed:
        print(f"  ({len(reviewed)} pairs already reviewed are not proposed again)")
    for reason, ps in reasons.items():
        print(f"  {reason:<14} {len(ps)} pairs")
    if not pairs:
        print("Nothing to review.")
        return
    cvs = [k for k in sorted(pool["cvs"]) if any(p.startswith(k + ":") for p in pairs)]
    subsets = read_json(SUBSETS_FILE, {})
    previous = subsets.get(name, {})
    batches = previous.get("batches", [])
    if previous and not batches:          # the first review, recorded before batches existed
        batches = [{k: previous[k] for k in ("pairs", "rule", "reasons") if k in previous}]
    batches.append({"pairs": pairs, "rule": {"positive_seconds": args.positive_seconds,
                                             "one_seconds": args.one_seconds},
                    "reasons": reasons})
    all_pairs = sorted({p for b in batches for p in b["pairs"]})
    all_cvs = [k for k in sorted(pool["cvs"]) if any(p.startswith(k + ":") for p in all_pairs)]
    subsets[name] = {"cvs": all_cvs, "warmup": None, "pairs": all_pairs, "source": args.source,
                     "batches": batches}
    write_json(SUBSETS_FILE, subsets)
    write_kit(pool, name, cvs, None, set(pairs))


def layered_labels(name: str) -> dict[str, int]:
    """An annotator's final labels: first pass, then -review, then -adjudicated."""
    layers = [(read_json(LABELS_DIR / f"{name}{suffix}.json") or {}).get("labels", {})
              for suffix in ("", "-review", "-adjudicated")]
    return final_labels(*layers)


def cmd_adjudicate(args) -> None:
    """Pairs where two annotators differ by min_diff points or more, to settle together.

    Unlike labeling and review, adjudication is not blind: both annotators
    have finished, they look at each pair with both earlier labels shown,
    discuss, and the reference annotator enters the agreed label (stored
    under <reference>-adjudicated, which then overrides the earlier ones).
    The agreement measure is computed on the raw labels, before adjudication.
    """
    pool = load_pool()
    ref, other = layered_labels(args.reference), layered_labels(args.other)
    pairs = disagreements(ref, other, args.min_diff)
    if not pairs:
        print("No disagreement of that size.")
        return
    name = f"{args.reference}-adjudicated"
    shown = {p: {args.reference: ref[p], args.other: other[p]} for p in pairs}
    cvs = [k for k in sorted(pool["cvs"]) if any(p.startswith(k + ":") for p in pairs)]
    print(f"{len(pairs)} pairs differ by {args.min_diff}+ points, in {len(cvs)} CVs")
    subsets = read_json(SUBSETS_FILE, {})
    subsets[name] = {"cvs": cvs, "warmup": None, "pairs": pairs, "shown": shown,
                     "source": [args.reference, args.other], "min_diff": args.min_diff}
    write_json(SUBSETS_FILE, subsets)
    write_kit(pool, name, cvs, None, set(pairs), shown)


def report_agreement(pool: dict, subsets: dict, reference: str, other: str) -> None:
    """Weighted kappa: reference after review, before adjudication, vs the other's raw labels."""
    from evaluation.agreement import kappa_ci, weighted_kappa

    ref = final_labels(*[(read_json(LABELS_DIR / f"{reference}{s}.json") or {}).get("labels", {})
                         for s in ("", "-review")])
    oth = layered_labels(other)
    warm = (subsets.get(other) or {}).get("warmup")
    shared = sorted(p for p in ref.keys() & oth.keys() if p.split(":")[0] != warm)
    if not shared:
        return
    by_cv: dict[str, list[tuple[int, int]]] = {}
    for p in shared:
        by_cv.setdefault(p.split(":")[0], []).append((ref[p], oth[p]))
    a = [ref[p] for p in shared]
    b = [oth[p] for p in shared]
    lo, hi = kappa_ci(by_cv)
    exact = sum(x == y for x, y in zip(a, b)) / len(a)
    print(f"\nAgreement {reference} (after review) vs {other}, warm-up excluded: {len(shared)} pairs, "
          f"{len(by_cv)} CVs, exact {exact:.0%}, quadratic kappa {weighted_kappa(a, b):.2f} "
          f"[95% CI {lo:.2f}-{hi:.2f}], linear kappa {weighted_kappa(a, b, weights='linear'):.2f}")
    for cv, pairs in sorted(by_cv.items()):
        x, y = zip(*pairs)
        k = f"{weighted_kappa(list(x), list(y)):.2f}" if len(set(x) | set(y)) > 1 else "-"
        print(f"  {cv}: {len(pairs)} pairs, exact {sum(i == j for i, j in pairs) / len(pairs):.0%}, kappa {k}")


QRELS_FILE = ANNOTATION_DIR / "qrels.json"            # iteration 1 (v1.0), rounds 1-2
QRELS_IT2_FILE = ANNOTATION_DIR / "qrels_it2.json"    # iteration 2, every round
V1_ROUNDS = 2


def build_qrels(pool: dict, reference: str, layers: dict[str, dict]) -> dict:
    """The frozen ground truth: one final label per pooled pair, with its provenance.

    layers: {layer name: labels}, applied in order (first pass, review,
    adjudication); the last layer that labeled a pair gives its label.
    Every pooled pair must be labeled: a missing judgment would silently
    count as not relevant.
    """
    labels: dict[str, int] = {}
    source: dict[str, str] = {}
    for name, layer in layers.items():
        for pid, e in layer.items():
            labels[pid] = e["label"]
            source[pid] = name
    pooled = all_pair_ids(pool)
    missing = sorted(pooled - labels.keys())
    if missing:
        raise SystemExit(f"{len(missing)} pooled pairs have no label, e.g. {missing[:3]}")
    by_cv: dict[str, dict[str, int]] = {}
    for pid in sorted(pooled):
        cv, oid = pid.split(":")
        by_cv.setdefault(cv, {})[oid] = labels[pid]
    return {
        "format": "jobmatcher-qrels/1",
        "kit_id": pool["kit_id"],
        "frozen_at": datetime.now().isoformat(timespec="seconds"),
        "reference": reference,
        "layers": list(layers),
        "scale": {"0": "not relevant", "1": "marginal", "2": "relevant", "3": "highly relevant"},
        "relevant_from": 2,
        "catalog": pool["rounds"][-1].get("catalog") if pool.get("rounds") else None,
        "source_counts": dict(Counter(source.values())),
        "qrels": by_cv,
    }


def cmd_freeze(args) -> None:
    """Write data/annotation/qrels.json, the ground truth used by every experiment."""
    pool = load_pool()
    layers = {}
    for suffix in ("", "-review", "-adjudicated"):
        data = read_json(LABELS_DIR / f"{args.reference}{suffix}.json")
        if data:
            layers[f"{args.reference}{suffix}"] = data["labels"]
    qrels = build_qrels(pool, args.reference, layers)
    later = any(p["round"] > V1_ROUNDS for cv in pool["cvs"].values() for p in cv["pairs"])
    out = QRELS_IT2_FILE if later else QRELS_FILE
    if later:
        print(f"The pool has pairs of iteration 2: writing {out.name}; "
              f"{QRELS_FILE.name} (iteration 1) is left unchanged.")
    write_json(out, qrels)
    flat = [l for cv in qrels["qrels"].values() for l in cv.values()]
    dist = Counter(flat)
    relevant = {cv: sum(l >= 2 for l in ls.values()) for cv, ls in qrels["qrels"].items()}
    print(f"{out.relative_to(ROOT)}: {len(flat)} pairs, {len(relevant)} CVs, "
          f"labels 0/1/2/3 = {'/'.join(str(dist.get(i, 0)) for i in range(4))}")
    print("final label from: " + ", ".join(f"{k} {v}" for k, v in qrels["source_counts"].items()))
    none = sorted(cv for cv, n in relevant.items() if n == 0)
    print(f"relevant offers (2+) per CV: median {statistics.median(relevant.values()):.0f}, "
          f"min {min(relevant.values())}, max {max(relevant.values())}"
          + (f"; none for {', '.join(none)}" if none else ""))


def cmd_import(args) -> None:
    pool = load_pool()
    data = read_export(args.file)
    if data["kit_id"] != pool["kit_id"]:
        raise SystemExit(f"{args.file.name} belongs to {data['kit_id']}, not to this pool ({pool['kit_id']})")
    annotator = args.annotator or data["annotator"]
    path = LABELS_DIR / f"{annotator}.json"
    stored = read_json(path, {"kit_id": pool["kit_id"], "annotator": annotator, "labels": {}})
    merged, counts = merge_labels(stored["labels"], data["labels"], all_pair_ids(pool))
    stored.update(labels=merged, updated_at=datetime.now().isoformat(timespec="seconds"))
    write_json(path, stored)
    print(f"{annotator}: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items() if v)
          + f" -> {len(merged)} labels in {path.relative_to(ROOT)}")


def cmd_status(args) -> None:
    pool = load_pool()
    stats = pool_stats(pool)
    print(f"Pool {pool['kit_id']}: {stats['pairs']} pairs, {stats['cvs']} CVs, "
          f"rounds {stats['per_round']}")
    subsets = read_json(SUBSETS_FILE, {})
    files = sorted(LABELS_DIR.glob("*.json")) if LABELS_DIR.exists() else []
    if not files:
        print("No labels imported yet.")
        return
    labeled: dict[str, dict] = {}
    for f in files:
        labels = read_json(f)["labels"]
        name = f.stem
        labeled[name] = labels
        assigned = subsets.get(name)
        cvs = ([assigned["warmup"]] if assigned and assigned.get("warmup") else []) + \
              (assigned["cvs"] if assigned else sorted(pool["cvs"]))
        todo = set(assigned["pairs"]) if assigned and assigned.get("pairs") else \
            {pair_id(k, p["offer_id"]) for k in cvs for p in pool["cvs"][k]["pairs"]}
        done = [labels[p] for p in todo if p in labels]
        dist = Counter(e["label"] for e in done)
        secs = [e["seconds"] for e in done if e.get("seconds")]
        print(f"\n{name}: {len(done)}/{len(todo)} pairs ({100 * len(done) / max(len(todo), 1):.0f} %)  "
              f"labels 0/1/2/3 = {'/'.join(str(dist.get(i, 0)) for i in range(4))}  "
              f"unsure {sum(1 for e in done if e.get('unsure'))}"
              + (f"  median {statistics.median(secs):.0f} s per pair" if secs else ""))
        left = sorted({p.split(":")[0] for p in todo if p not in labels})
        if left:
            print(f"  CVs not finished ({len(left)}): {', '.join(left[:8])}{' ...' if len(left) > 8 else ''}")
    # a review pass is compared after its source: "arij -> arij-review"
    names = sorted(labeled, key=lambda n: (n.removesuffix("-review"), n.endswith("-review")))
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            warm = {subsets.get(n, {}).get("warmup") for n in (a, b)} - {None}
            both = [p for p in labeled[a] if p in labeled[b] and p.split(":")[0] not in warm]
            same = sum(1 for p in both if labeled[a][p]["label"] == labeled[b][p]["label"])
            if both:
                near = sum(1 for p in both
                           if abs(labeled[a][p]["label"] - labeled[b][p]["label"]) <= 1)
                print(f"\n{a} and {b}: {len(both)} pairs labeled by both (warm-up excluded), "
                      f"same label on {same} ({100 * same / len(both):.0f} %), "
                      f"within one point on {near} ({100 * near / len(both):.0f} %)")
                moves = Counter((labeled[a][p]["label"], labeled[b][p]["label"]) for p in both
                                if labeled[a][p]["label"] != labeled[b][p]["label"])
                if moves:
                    print(f"  changes {a} -> {b}: " + ", ".join(
                        f"{x}->{y}: {n}" for (x, y), n in moves.most_common()))
    for name, sub in subsets.items():
        if sub.get("warmup") and (LABELS_DIR / f"{name}.json").exists() \
                and (LABELS_DIR / f"{args.reference}.json").exists():
            report_agreement(pool, subsets, args.reference, name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pool", help="pool the top offers of every system")
    p.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    p.add_argument("--systems", nargs="+", help=f"default: {' '.join(DEFAULT_SYSTEMS)}")
    p.add_argument("--models", nargs="+",
                   help="model aliases: pool the five methods of each (e.g. mpnet e5)")
    p.add_argument("--from-runs", action="store_true",
                   help="pool from the run files of run_experiments instead of ranking again")
    p.add_argument("--iteration2", action="store_true",
                   help="with --from-runs: every system of iteration 2")
    p = sub.add_parser("kit", help="generate an annotator's labeling tool")
    p.add_argument("--annotator", required=True, help="short id, e.g. arij or a2 (no full name)")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="every CV of the pool")
    group.add_argument("--subset", type=int, help="N CVs spread over the sectors, plus a warm-up CV")
    p.add_argument("--round", type=int, help="only the pairs added by this pooling round")
    p.add_argument("--reselect", action="store_true", help="draw the subset again")
    p = sub.add_parser("import", help="merge an exported labels file")
    p.add_argument("file", type=Path)
    p.add_argument("--annotator", help="store under this id instead of the one in the file")
    p = sub.add_parser("freeze", help="write the final labels to qrels.json")
    p.add_argument("--reference", default="arij")
    p = sub.add_parser("adjudicate", help="settle together the large disagreements")
    p.add_argument("--reference", default="arij")
    p.add_argument("--other", default="a2")
    p.add_argument("--min-diff", type=int, default=2)
    p = sub.add_parser("review", help="re-judge, blind, the labels given too fast")
    p.add_argument("--source", default="arij", help="annotator whose labels are reviewed")
    p.add_argument("--positive-seconds", type=float, default=4.0,
                   help="re-judge 2s and 3s given faster than this")
    p.add_argument("--one-seconds", type=float, default=3.0,
                   help="re-judge 1s given faster than this")
    p = sub.add_parser("status", help="labeling progress and overlap")
    p.add_argument("--reference", default="arij", help="annotator whose labels are the reference")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    {"pool": cmd_pool, "kit": cmd_kit, "import": cmd_import, "review": cmd_review,
     "adjudicate": cmd_adjudicate, "freeze": cmd_freeze,
     "status": cmd_status}[args.command](args)


if __name__ == "__main__":
    main()
