"""Load parsed CVs into the candidates table and embed them (idempotent).

Reads the profiles written by `cv_parse.py --batch` (one cv_xxxxxxxx.json per
CV; index.json, which maps ids to file names, is never read), upserts them
into `candidates`, then embeds the fields 'full', 'title', 'skills' and
'description' for each requested model. Storage and embedding are done by
ml/candidate_store.py, the same code the API uses for uploaded CVs.

Re-running the script after a new parsing batch only embeds what changed.

Usage (from the backend folder):
    python -m scripts.load_candidates
    python -m scripts.load_candidates --models main baseline
    python -m scripts.load_candidates --prune     # also delete test-set CVs no longer in the folder
"""
import argparse
import json
import os
import time
from pathlib import Path

from ml.candidate_store import embed_candidates, save_candidate
from ml.embeddings import resolve_model
from ml.fields import candidate_field_texts

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PARSED = ROOT / "data" / "cvs" / "parsed"


def read_profiles(folder: Path) -> dict[str, dict]:
    """{cv_key: profile} for every cv_*.json file of the folder."""
    profiles = {}
    for path in sorted(folder.glob("cv_*.json")):
        profiles[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    return profiles


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parsed", type=Path, default=DEFAULT_PARSED)
    parser.add_argument("--models", nargs="+", default=["main", "baseline"],
                        help="aliases ('main', 'baseline', 'mpnet', 'e5') or full model names")
    parser.add_argument("--prune", action="store_true",
                        help="delete test-set candidates whose file is no longer in the folder")
    args = parser.parse_args()

    os.environ.setdefault("HF_HUB_OFFLINE", "1")   # models are in the local cache
    import psycopg
    from sentence_transformers import SentenceTransformer

    from app.config import settings

    profiles = read_profiles(args.parsed)
    if not profiles:
        raise SystemExit(f"No cv_*.json file in {args.parsed}")

    with psycopg.connect(settings.database_url) as conn:
        ids = {cv_key: save_candidate(conn, cv_key, profile)
               for cv_key, profile in profiles.items()}
        stale = [row[0] for row in conn.execute(
            "SELECT cv_key FROM candidates WHERE source = 'test_set' AND NOT cv_key = ANY(%s)",
            (list(profiles),))]
        if stale and args.prune:
            conn.execute("DELETE FROM candidates WHERE cv_key = ANY(%s)", (stale,))
        conn.commit()
        print(f"candidates loaded={len(ids)} not_in_folder={len(stale)}"
              f"{' (deleted)' if stale and args.prune else ''}")

        texts_by_id = {ids[k]: candidate_field_texts(p) for k, p in profiles.items()}
        for alias in args.models:
            model_name = resolve_model(alias)
            model = SentenceTransformer(model_name, device="cpu")
            t0 = time.perf_counter()
            embedded, removed = embed_candidates(conn, model, model_name, texts_by_id)
            conn.commit()
            print(f"model={model_name} embedded={embedded} removed={removed} "
                  f"seconds={time.perf_counter() - t0:.1f}")


if __name__ == "__main__":
    main()