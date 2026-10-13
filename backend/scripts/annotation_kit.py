"""Build the relevance pool, generate the labeling tools, and collect the labels.

Usage (from the backend folder):
    python -m scripts.annotation_kit pool                 # pool the top-10 of every system
    python -m scripts.annotation_kit pool --depth 10 --systems tfidf early:main
    python -m scripts.annotation_kit kit --annotator arij --all
    python -m scripts.annotation_kit kit --annotator a2 --subset 8
    python -m scripts.annotation_kit import path/to/labels_arij_202610142130.json
    python -m scripts.annotation_kit status

pool    Ranks the catalogue for every test-set CV with each system and adds the
        union of their top-d offers to data/annotation/pool.json. Running it
        again with new systems (e.g. new embedding models) only appends the
        offers not pooled yet, as a new round; judged pairs keep their place.
kit     Writes data/annotation/kit_<annotator>.html: the self-contained tool,
        with the anonymized profiles, the offers and the guide. --all gives
        every CV; --subset N picks N CVs spread over the sectors plus one
        warm-up CV, saved in subsets.json so later kits keep the same CVs.
import  Merges a labels file exported by the tool into
        data/annotation/labels/<annotator>.json (latest judgment wins).
status  Progress, label distribution and labeling time per annotator, and the
        number of pairs labeled by both.

Systems: tfidf, and for each embedding model alias (main, baseline) or full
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

from evaluation.kit import (build_kit, cv_sections_for_display, mask_name, merge_labels,
                            offer_for_display, profile_for_display, read_export, render_tool)
from evaluation.pooling import (DEFAULT_DEPTH, extend_cv_pool, labeling_order, pair_id, pool_stats,
                                select_subset, union_runs)

ROOT = Path(__file__).resolve().parents[2]
ANNOTATION_DIR = ROOT / "data" / "annotation"
POOL_FILE = ANNOTATION_DIR / "pool.json"
SUBSETS_FILE = ANNOTATION_DIR / "subsets.json"
LABELS_DIR = ANNOTATION_DIR / "labels"
GUIDE_FILE = ROOT / "docs" / "annotation_guide.md"
CVS_DIR = ROOT / "data" / "cvs"
SECTORS_CSV = CVS_DIR / "sectors.csv"

METHODS = ("early", "late", "late+rules", "coverage", "coverage+rules")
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
    if method not in METHODS or not alias:
        raise SystemExit(f"Unknown system {name!r}: expected tfidf or <method>:<model> with "
                         f"method in {', '.join(METHODS)}")
    return method, alias


def run_system(conn, name: str, candidate_id: int, depth: int, filters, tfidf_index) -> list[int]:
    from ml.embeddings import resolve_model
    from ml.late_fusion import RULE_PENALTIES, recommend_late
    from ml.recommend import recommend_early
    from ml.tfidf import recommend_tfidf

    method, alias = parse_system(name)
    if method == "tfidf":
        recs = recommend_tfidf(conn, tfidf_index, candidate_id, depth, filters)
    elif method == "early":
        recs = recommend_early(conn, candidate_id, resolve_model(alias), depth, filters)
    else:
        base, _, rules = method.partition("+")
        recs = recommend_late(conn, candidate_id, resolve_model(alias), depth, filters,
                              skills="coverage" if base == "coverage" else "cosine",
                              penalties=RULE_PENALTIES if rules else None)
    return [r.offer_id for r in recs]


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

    systems = args.systems or DEFAULT_SYSTEMS
    for name in systems:
        parse_system(name)
    now = datetime.now()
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
        index = build_tfidf_index(conn) if "tfidf" in systems else None
        added_total, skipped = 0, Counter()
        for cid, cv_key in cands:
            filters = Filters(languages=candidate_languages(conn, cid) or None)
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
        "catalog": {"max_offer_id": max_offer_id, "eligible_offers": eligible},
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
        cv_keys, warmup = chosen["cvs"], chosen["warmup"]
        print("CVs: " + ", ".join(f"{k} ({chosen['sectors'].get(k, '?')})" for k in cv_keys))
        if warmup:
            print(f"Warm-up: {warmup} ({chosen['sectors'].get(warmup, '?')})")
    keys = ([warmup] if warmup else []) + cv_keys
    profiles, offers = load_display_data(pool, keys)
    kit = build_kit(pool, args.annotator, cv_keys, profiles, offers, warmup,
                    cv_texts=load_cv_texts(keys))
    out = ANNOTATION_DIR / f"kit_{args.annotator}.html"
    out.write_text(render_tool(kit, GUIDE_FILE.read_text(encoding="utf-8")), encoding="utf-8")
    n = sum(len(c["pairs"]) for c in kit["cvs"])
    print(f"{out.relative_to(ROOT)}: {len(kit['cvs'])} CVs, {n} pairs, "
          f"{out.stat().st_size / 1e6:.1f} MB (about {n * 25 / 3600:.1f} h at 25 s per pair)")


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
        todo = {pair_id(k, p["offer_id"]) for k in cvs for p in pool["cvs"][k]["pairs"]}
        done = [labels[p] for p in todo if p in labels]
        dist = Counter(e["label"] for e in done)
        secs = [e["seconds"] for e in done if e.get("seconds")]
        print(f"\n{name}: {len(done)}/{len(todo)} pairs ({100 * len(done) / max(len(todo), 1):.0f} %)  "
              f"labels 0/1/2/3 = {'/'.join(str(dist.get(i, 0)) for i in range(4))}  "
              f"unsure {sum(1 for e in done if e.get('unsure'))}"
              + (f"  median {statistics.median(secs):.0f} s per pair" if secs else ""))
        left = [k for k in cvs if any(pair_id(k, p["offer_id"]) not in labels
                                      for p in pool["cvs"][k]["pairs"])]
        if left:
            print(f"  CVs not finished ({len(left)}): {', '.join(left[:8])}{' ...' if len(left) > 8 else ''}")
    names = list(labeled)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            warm = {subsets.get(n, {}).get("warmup") for n in (a, b)} - {None}
            both = [p for p in labeled[a] if p in labeled[b] and p.split(":")[0] not in warm]
            same = sum(1 for p in both if labeled[a][p]["label"] == labeled[b][p]["label"])
            if both:
                print(f"\n{a} and {b}: {len(both)} pairs labeled by both (warm-up excluded), "
                      f"same label on {same} ({100 * same / len(both):.0f} %)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pool", help="pool the top offers of every system")
    p.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    p.add_argument("--systems", nargs="+", help=f"default: {' '.join(DEFAULT_SYSTEMS)}")
    p = sub.add_parser("kit", help="generate an annotator's labeling tool")
    p.add_argument("--annotator", required=True, help="short id, e.g. arij or a2 (no full name)")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="every CV of the pool")
    group.add_argument("--subset", type=int, help="N CVs spread over the sectors, plus a warm-up CV")
    p.add_argument("--reselect", action="store_true", help="draw the subset again")
    p = sub.add_parser("import", help="merge an exported labels file")
    p.add_argument("file", type=Path)
    p.add_argument("--annotator", help="store under this id instead of the one in the file")
    sub.add_parser("status", help="labeling progress and overlap")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    {"pool": cmd_pool, "kit": cmd_kit, "import": cmd_import, "status": cmd_status}[args.command](args)


if __name__ == "__main__":
    main()
