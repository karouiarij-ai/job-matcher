"""Store parsed candidate profiles and their embeddings.

Shared by the batch loader (scripts.load_candidates, test-set CVs) and the
API (CVs uploaded through the application), so both paths write exactly the
same rows: same columns, same field texts, same chunking, same incremental rule.

A field is (re-)embedded only if it is new or its text changed (text_hash);
a field that became empty is removed. The caller controls the transaction.
"""
import hashlib

from psycopg.types.json import Jsonb

from ml.embeddings import embed_texts, prefix_for, to_pgvector
from ml.skills import distinct_skills

UPSERT_CANDIDATE = """
INSERT INTO candidates (cv_key, source, title, language, language_codes, location,
                        years_of_experience, skills, profile)
VALUES (%(cv_key)s, %(source)s, %(title)s, %(language)s, %(language_codes)s, %(location)s,
        %(years)s, %(skills)s, %(profile)s)
ON CONFLICT (cv_key) DO UPDATE
SET title = EXCLUDED.title, language = EXCLUDED.language,
    language_codes = EXCLUDED.language_codes, location = EXCLUDED.location,
    years_of_experience = EXCLUDED.years_of_experience, skills = EXCLUDED.skills,
    profile = EXCLUDED.profile, updated_at = now()
RETURNING id
"""

SELECT_HASHES = """
SELECT candidate_id, field, text_hash FROM candidate_embeddings
WHERE model = %s AND candidate_id = ANY(%s)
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


def candidate_params(cv_key: str, profile: dict, source: str) -> dict:
    return {
        "cv_key": cv_key,
        "source": source,
        "title": profile.get("title"),
        "language": profile.get("language"),
        "language_codes": Jsonb(profile.get("language_codes") or []),
        "location": profile.get("location"),
        "years": profile.get("years_of_experience"),
        "skills": Jsonb(profile.get("skills") or []),
        "profile": Jsonb(profile),
    }


def save_candidate(conn, cv_key: str, profile: dict, source: str = "test_set") -> int:
    """Insert or update one candidate; return its id."""
    return conn.execute(UPSERT_CANDIDATE, candidate_params(cv_key, profile, source)).fetchone()[0]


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


def embed_candidates(conn, model, model_name: str,
                     texts_by_id: dict[int, dict[str, str]]) -> tuple[int, int]:
    """Embed the new or changed fields of these candidates with one model.

    Returns (fields embedded, fields removed).
    """
    existing = {(cid, field): h for cid, field, h in
                conn.execute(SELECT_HASHES, (model_name, list(texts_by_id)))}
    to_embed, to_delete = plan_embeddings(texts_by_id, existing)

    rows = []
    if to_embed:
        vectors, n_chunks = embed_texts(model, [t[2] for t in to_embed],
                                        prefix=prefix_for(model_name, "query"))
        rows = [(cid, model_name, field, n, h, to_pgvector(vec))
                for (cid, field, _, h), vec, n in zip(to_embed, vectors, n_chunks)]
    with conn.cursor() as cur:
        if rows:
            cur.executemany(UPSERT_EMBEDDING, rows)
        for cid, field in to_delete:
            cur.execute(DELETE_FIELD, (cid, model_name, field))
    return len(rows), len(to_delete)

INSERT_SKILL = """
INSERT INTO skill_embeddings (model, skill_key, skill, embedding)
VALUES (%s, %s, %s, %s::vector)
ON CONFLICT (model, skill_key) DO NOTHING
"""


def embed_new_skills(conn, model, model_name: str, skills, batch: int = 256,
                     progress=None) -> int:
    """Embed the skills that have no vector yet for this model; returns how many.

    Skill matching (ml/skills.py) finds a close skill only when both skills
    have a vector, so the skills of a CV uploaded or edited in the
    application are embedded with its fields. Skills are identified by their
    normalized key, so a skill already embedded (from an offer or another CV)
    is not embedded again.
    """
    wanted = distinct_skills(skills)
    if not wanted:
        return 0
    done = {row[0] for row in conn.execute(
        "SELECT skill_key FROM skill_embeddings WHERE model = %s AND skill_key = ANY(%s)",
        (model_name, list(wanted)))}
    todo = [(k, text) for k, text in wanted.items() if k not in done]
    for start in range(0, len(todo), batch):
        part = todo[start:start + batch]
        vectors, _ = embed_texts(model, [text for _, text in part],
                                 prefix=prefix_for(model_name, "symmetric"))
        with conn.cursor() as cur:
            cur.executemany(INSERT_SKILL, [(model_name, k, text, to_pgvector(v))
                                           for (k, text), v in zip(part, vectors)])
        if progress:
            progress(start + len(part), len(todo))
    return len(todo)
