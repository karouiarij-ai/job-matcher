"""Refresh the job catalogue: one complete run of the collection pipeline.

Steps, in order (each one is incremental, so a run that fails half-way is
completed by the next one instead of redoing everything):

  scrape         fetch the offers newly listed in the Keejob sitemap
  expire         close the offers that left the sitemap or passed their closing date
  clean          cleaning, language detection, duplicate flags (published flags locked)
  load           upsert the cleaned offers into PostgreSQL
  skills         LLM skill extraction of the new open offers (local Ollama)
  load_skills    copy the extracted skills into the offers table
  embed:<model>  embed the new offer fields and skills, one step per model

A step runs only when the steps it depends on succeeded; an offer becomes
visible to the recommender only once it is embedded, so a failure (Ollama
not running, no network) never shows half-processed offers. Two runs can
never overlap: a PostgreSQL advisory lock is held for the whole run. Every
run is logged in scrape_runs with the outcome of each step.

Usage (from the backend folder):
    python -m scripts.refresh_offers
    python -m scripts.refresh_offers --max-new 20             # small test run
    python -m scripts.refresh_offers --skip-scrape            # process what is already scraped
    python -m scripts.refresh_offers --models main baseline
"""
from __future__ import annotations

import argparse
import gc
import logging
import os
import time
from dataclasses import dataclass, field
from logging.handlers import RotatingFileHandler
from typing import Callable

from app.config import ROOT

log = logging.getLogger("refresh")

LOCK_KEY = 7_264_001          # arbitrary constant identifying the refresh lock
MODELS = ("main", "baseline", "mpnet", "e5")
OFFERS_DIR = ROOT / "data" / "offers"
LOG_FILE = ROOT / "data" / "logs" / "refresh.log"

OPEN_OFFER_KEYS = "SELECT offer_key FROM offers WHERE is_active AND NOT is_duplicate"

CATALOG_SUMMARY = """
SELECT count(*) FILTER (WHERE is_active AND NOT is_duplicate),
       count(*) FILTER (WHERE is_active AND NOT is_duplicate AND EXISTS (
           SELECT 1 FROM offer_embeddings e
           WHERE e.offer_id = o.id AND e.model = %s AND e.field = 'full')),
       count(*)
FROM offers o
"""


# ------------------------------------------------------------------ steps
@dataclass
class Step:
    name: str
    fn: Callable[[], dict | None]
    requires: tuple[str, ...] = ()


@dataclass
class RunResult:
    status: str                                  # ok | partial | failed
    steps: dict[str, dict] = field(default_factory=dict)


def run_steps(steps: list[Step], on_done: Callable[[], None] | None = None,
              on_error: Callable[[], None] | None = None) -> RunResult:
    """Run the steps in order, skipping those whose dependencies did not succeed.

    on_done / on_error run after each successful / failed step (commit and
    rollback of the database connection). A run is "ok" when every step
    succeeded, "failed" when none did, and "partial" otherwise.
    """
    results: dict[str, dict] = {}
    for step in steps:
        missing = [r for r in step.requires if results.get(r, {}).get("status") != "ok"]
        if missing:
            results[step.name] = {"status": "skipped", "because": missing}
            log.warning("step %s skipped: %s did not succeed", step.name, ", ".join(missing))
            continue
        log.info("step %s ...", step.name)
        t0 = time.perf_counter()
        try:
            out = step.fn() or {}
        except Exception as exc:   # one failed step must not stop the independent ones
            log.exception("step %s failed", step.name)
            results[step.name] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:500],
                                  "seconds": round(time.perf_counter() - t0, 1)}
            if on_error:
                on_error()
            continue
        results[step.name] = {"status": "ok", "seconds": round(time.perf_counter() - t0, 1), **out}
        log.info("step %s ok in %.1fs: %s", step.name, results[step.name]["seconds"], out)
        if on_done:
            on_done()
    statuses = [r["status"] for r in results.values()]
    if all(s == "ok" for s in statuses):
        status = "ok"
    elif not any(s == "ok" for s in statuses):
        status = "failed"
    else:
        status = "partial"
    return RunResult(status, results)


def build_steps(conn, *, max_new: int | None, skip_scrape: bool, models: list[str],
                skills_model: str, protect_max_id: int | None) -> list[Step]:
    """The pipeline steps, bound to a database connection."""
    from processing import clean_offers, extract_offer_skills
    from scripts import expire_offers, load_offer_skills, load_offers

    context: dict = {"sitemap_ids": None}

    def scrape() -> dict:
        from scraper import keejob
        out = keejob.scrape(max_new, log=log.info)
        context["sitemap_ids"] = out.pop("sitemap_ids")
        return out

    def expire() -> dict:
        _, counts = expire_offers.expire(conn, context["sitemap_ids"],
                                         protect_max_id=protect_max_id)
        return counts

    def clean() -> dict:
        report = clean_offers.run([OFFERS_DIR / "keejob.jsonl"])
        return {k: report[k] for k in ("unique_records", "new_offers", "duplicates_flagged",
                                       "offers_kept")}

    def load() -> dict:
        return load_offers.load(conn, OFFERS_DIR / "offers_clean.jsonl")

    def skills() -> dict:
        keys = {row[0] for row in conn.execute(OPEN_OFFER_KEYS)}
        return extract_offer_skills.extract_pending(model=skills_model, only_keys=keys)

    def load_skills() -> dict:
        return load_offer_skills.load(conn, OFFERS_DIR / "offer_skills.jsonl")

    def embed(alias: str) -> Callable[[], dict]:
        def run() -> dict:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")   # models are in the local cache
            from sentence_transformers import SentenceTransformer

            from ml.embeddings import resolve_model
            from scripts.embed_offers import embed_offers
            from scripts.embed_skills import embed_skills
            name = resolve_model(alias)
            model = SentenceTransformer(name, device="cpu")
            try:
                offers = embed_offers(conn, model, name, log=log.info)
                skills_out = embed_skills(conn, model, name, log=log.info)
            finally:
                del model
                gc.collect()
            return {"offers": offers, "skills": skills_out}
        return run

    steps = [] if skip_scrape else [Step("scrape", scrape)]
    steps += [
        Step("expire", expire),
        Step("clean", clean),
        Step("load", load, requires=("clean",)),
        Step("skills", skills, requires=("load",)),
        Step("load_skills", load_skills, requires=("skills",)),
    ]
    steps += [Step(f"embed:{m}", embed(m), requires=("load_skills",)) for m in models]
    return steps


# -------------------------------------------------------------- the run
class AlreadyRunning(RuntimeError):
    pass


def refresh(*, trigger: str = "manual", max_new: int | None = None, skip_scrape: bool = False,
            models: list[str] | None = None, skills_model: str | None = None) -> tuple[int, RunResult]:
    """Run the whole pipeline once; return the scrape_runs id and the result.

    Raises AlreadyRunning when another refresh holds the lock.
    """
    import psycopg
    from psycopg.types.json import Jsonb

    from app.config import settings
    from ml.embeddings import resolve_model
    from processing.extract_offer_skills import DEFAULT_MODEL
    from scripts.expire_offers import frozen_max_id

    models = list(models or MODELS)
    # The lock connection stays in autocommit: the run row is visible while
    # the run is going, and the lock is released if the process dies.
    with psycopg.connect(settings.database_url, autocommit=True) as lock_conn:
        if not lock_conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]:
            raise AlreadyRunning("another refresh is running")
        # Holding the lock proves no other run is alive: a row still marked
        # running belongs to a run that was killed (laptop restart...).
        lock_conn.execute(
            "UPDATE scrape_runs SET status = 'failed', finished_at = coalesce(finished_at, now()), "
            "error = coalesce(error, 'interrupted: the process stopped before the end of the run') "
            "WHERE status = 'running'")
        run_id = lock_conn.execute(
            "INSERT INTO scrape_runs (trigger) VALUES (%s) RETURNING id", (trigger,)).fetchone()[0]
        log.info("refresh run %d started (trigger=%s, models=%s)", run_id, trigger, models)
        result = RunResult("failed")
        error = None
        try:
            with psycopg.connect(settings.database_url) as conn:
                steps = build_steps(conn, max_new=max_new, skip_scrape=skip_scrape, models=models,
                                    skills_model=skills_model or DEFAULT_MODEL,
                                    protect_max_id=frozen_max_id(settings.qrels_file))
                result = run_steps(steps, on_done=conn.commit, on_error=conn.rollback)
                active, embedded, total = conn.execute(
                    CATALOG_SUMMARY, (resolve_model("main"),)).fetchone()
                result.steps["catalog"] = {"open_offers": active, "open_embedded_main": embedded,
                                           "all_offers": total}
        except Exception as exc:   # setup failure (database unreachable...): logged, then re-raised
            error = f"{type(exc).__name__}: {exc}"[:1000]
            raise
        finally:
            lock_conn.execute(
                "UPDATE scrape_runs SET finished_at = now(), status = %s, stats = %s, error = %s "
                "WHERE id = %s",
                ("failed" if error else result.status, Jsonb(result.steps), error, run_id))
            lock_conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
            log.info("refresh run %d finished: %s", run_id, "failed" if error else result.status)
    return run_id, result


def setup_logging(log_file=LOG_FILE) -> None:
    """Console + rotating file log (the scheduler runs unattended)."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not root.handlers:
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)
    file_handler = RotatingFileHandler(log_file, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)
    for noisy in ("httpx", "urllib3", "sentence_transformers", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-new", type=int, default=None,
                        help="fetch at most this many new offers (default: all newly listed)")
    parser.add_argument("--skip-scrape", action="store_true",
                        help="no request to the site; expiry then uses closing dates only")
    parser.add_argument("--models", nargs="+", default=list(MODELS), choices=MODELS)
    parser.add_argument("--skills-model", default=None, help="Ollama model (default: qwen2.5:3b)")
    args = parser.parse_args()
    setup_logging()
    try:
        run_id, result = refresh(max_new=args.max_new, skip_scrape=args.skip_scrape,
                                 models=args.models, skills_model=args.skills_model)
    except AlreadyRunning as exc:
        raise SystemExit(str(exc))
    except Exception as exc:
        if type(exc).__module__.startswith("psycopg") and "connect" in str(exc).lower() \
                or type(exc).__name__ == "ConnectionTimeout":
            raise SystemExit(f"Cannot reach PostgreSQL ({type(exc).__name__}: {exc}). "
                             "Is the database container running? Check DATABASE_URL in .env.")
        raise
    print(f"\nrun {run_id}: {result.status}")
    for name, out in result.steps.items():
        print(f"  {name:<16} {out}")


if __name__ == "__main__":
    main()
