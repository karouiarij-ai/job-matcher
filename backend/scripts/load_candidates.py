"""Load parsed CVs into the candidates table and embed them (idempotent).

Reads the profiles written by `cv_parse.py --batch` (one cv_xxxxxxxx.json per
CV; index.json, which maps ids to file names, is never read), upserts them
into `candidates`, then embeds the fields 'full', 'title', 'skills' and
'description' for each requested model, with the same chunking as the
offers (ml/embeddings.py) so that CV and offer vectors are comparable.

A field is (re-)embedded only if it is new or its text changed (text_hash);
a field that became empty is removed. Re-running the script after a new
parsing batch therefore only embeds what changed.

Usage (from the backend folder):
    python -m scripts.load_candidates
    python -m scripts.load_candidates --models main baseline
    python -m scripts.load_candidates --prune     # also delete test-set CVs no longer in the folder
"""
import argparse
import hashlib
import json
import os
import time
from pathlib import Path

from ml.embeddings import embed_texts, resolve_model, to_pgvector
from ml.fields import candidate_field_texts

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PARSED = ROOT / "data" / "cvs" / "parsed"

UPSERT_CANDIDATE = """
INSERT INTO candidates (cv_key, source, title, language, language_codes, location,
                        years_of_experience, skills, profile)
VALUES (%(cv_key)s, 'test_set', %(title)s, %(language)s, %(language_codes)s, %(location)s,
        %(years)s, %(skills)s, %(profile)s)
ON CONFLICT (cv_key) DO UPDATE
SET title = EXCLUDED.title, language = EXCLUDED.language,
    language_codes = EXCLUDED.language_codes, location = EXCLUDED.location,
    years_of_experience = EXCLUDED.years_of_experience, skills = EXCLUDED.skills,
    profile = EXCLUDED.profile, updated_at = now()
RETURNING id
"""

SELECT_HASHES = """
SELECT candidate_id, field, text_hash FROM candidate_embeddings WHERE model = %s
"""

UPSERT_EMBEDDING = """
INSERT INTO candidate_embeddings (candidate_id, model, field, n_chunks, text_hash, embedding)
VALUES (%s, %s, %s, %s, %s, %s::vector)
ON CONFLICT (candidate_id, model, field) DO UPDATE
SET n_chunks = EXCLUDED.n_chunks, text_hash = EXCLUDED.text_hash,
    embedding = EXCLUDED.embedding, created_at = now()
"""

DELETE_FIELD = """
DELETE FROM candidate_embeddings WHERE candidate_id = %s AND model = %s AND field = %s
"""


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_profiles(folder: Path) -> dict[str, dict]:
    """{cv_key: profile} for every cv_*.json file of the folder."""
    profiles = {}
    for path in sorted(folder.glob("cv_*.json")):
        profiles[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    return profiles


def candidate_params(cv_key: str, profile: dict, jsonb) -> dict:
    return {
        "cv_key": cv_key,
        "title": profile.get("title"),
        "language": profile.get("language"),
        "language_codes": jsonb(profile.get("language_codes") or []),
        "location": profile.get("location"),
        "years": profile.get("years_of_experience"),
        "skills": jsonb(profile.get("skills") or []),
        "profile": jsonb(profile),
    }


def plan_embeddings(texts_by_id: dict[int, dict[str, str]],
                    existing: dict[tuple[int, str], str]):
    """Split the work: (fields to embed, fields to delete).

    to_embed: list of (candidate_id, field, text, hash) that are new or changed;
    to_delete: list of (candidate_id, field) stored but now empty.
    """
    to_embed, to_delete = [], []
    for cid, fields in texts_by_id.items():
        for field, text in fields.items():
            h = text_hash(text)
            if existing.get((cid, field)) != h:
                to_embed.append((cid, field, text, h))
    for cid, field in existing:
        if cid in texts_by_id and field not in texts_by_id[cid]:
            to_delete.append((cid, field))
    return to_embed, to_delete


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parsed", type=Path, default=DEFAULT_PARSED)
    parser.add_argument("--models", nargs="+", default=["main", "baseline"],
                        help="aliases ('main', 'baseline') or full model names")
    parser.add_argument("--prune", action="store_true",
                        help="delete test-set candidates whose file is no longer in the folder")
    args = parser.parse_args()

    os.environ.setdefault("HF_HUB_OFFLINE", "1")   # models are in the local cache
    import psycopg
    from psycopg.types.json import Jsonb
    from sentence_transformers import SentenceTransformer

    from app.config import settings

    profiles = read_profiles(args.parsed)
    if not profiles:
        raise SystemExit(f"No cv_*.json file in {args.parsed}")

    with psycopg.connect(settings.database_url) as conn:
        ids = {}
        for cv_key, profile in profiles.items():
            ids[cv_key] = conn.execute(UPSERT_CANDIDATE,
                                       candidate_params(cv_key, profile, Jsonb)).fetchone()[0]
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
            existing = {(cid, field): h for cid, field, h in
                        conn.execute(SELECT_HASHES, (model_name,))}
            to_embed, to_delete = plan_embeddings(texts_by_id, existing)

            t0 = time.perf_counter()
            rows = []
            if to_embed:
                vectors, n_chunks = embed_texts(model, [t[2] for t in to_embed])
                rows = [(cid, model_name, field, n, h, to_pgvector(vec))
                        for (cid, field, _, h), vec, n in zip(to_embed, vectors, n_chunks)]
            with conn.cursor() as cur:
                if rows:
                    cur.executemany(UPSERT_EMBEDDING, rows)
                for cid, field in to_delete:
                    cur.execute(DELETE_FIELD, (cid, model_name, field))
            conn.commit()
            print(f"model={model_name} embedded={len(rows)} removed={len(to_delete)} "
                  f"seconds={time.perf_counter() - t0:.1f}")


if __name__ == "__main__":
    main()
