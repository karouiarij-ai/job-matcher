"""Embed every distinct skill of the offers and the CVs into skill_embeddings.

A skill is identified by its normalized key (ml/skills.py, skill_key), so
"Comptabilité" and "comptabilite" are embedded once. Only keys without a
vector for this model are embedded: rerun it after new offers or CVs.

Usage (from the backend folder):
    python -m scripts.embed_skills --model main
    python -m scripts.embed_skills --model baseline
"""
import argparse
import time

from ml.embeddings import embed_texts, resolve_model, to_pgvector
from ml.skills import clean_skill, skill_key

SELECT_SKILLS = """
SELECT s FROM (
    SELECT jsonb_array_elements_text(coalesce(required_skills, '[]'::jsonb)) AS s
    FROM offers WHERE NOT is_duplicate
    UNION ALL
    SELECT jsonb_array_elements_text(coalesce(nice_to_have_skills, '[]'::jsonb))
    FROM offers WHERE NOT is_duplicate
    UNION ALL
    SELECT jsonb_array_elements_text(skills) FROM candidates
) t
"""

INSERT = """
INSERT INTO skill_embeddings (model, skill_key, skill, embedding)
VALUES (%s, %s, %s, %s::vector)
ON CONFLICT (model, skill_key) DO NOTHING
"""


def distinct_skills(raw_skills) -> dict[str, str]:
    """{key: first clean spelling} for every non-empty skill."""
    out: dict[str, str] = {}
    for s in raw_skills:
        key = skill_key(s)
        if key and key not in out:
            out[key] = clean_skill(s)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default="main")
    parser.add_argument("--batch", type=int, default=256)
    args = parser.parse_args()
    model_name = resolve_model(args.model)

    import psycopg
    from sentence_transformers import SentenceTransformer

    from app.config import settings

    with psycopg.connect(settings.database_url) as conn:
        skills = distinct_skills(row[0] for row in conn.execute(SELECT_SKILLS))
        done = {row[0] for row in conn.execute(
            "SELECT skill_key FROM skill_embeddings WHERE model = %s", (model_name,))}
        todo = [(k, text) for k, text in skills.items() if k not in done]
        print(f"{model_name}: {len(skills)} distinct skills, {len(done)} already embedded, "
              f"{len(todo)} to embed")
        if not todo:
            return

        model = SentenceTransformer(model_name, device="cpu")
        t0 = time.perf_counter()
        for start in range(0, len(todo), args.batch):
            part = todo[start:start + args.batch]
            vectors, _ = embed_texts(model, [text for _, text in part])
            with conn.cursor() as cur:
                cur.executemany(INSERT, [(model_name, k, text, to_pgvector(v))
                                         for (k, text), v in zip(part, vectors)])
            conn.commit()
            print(f"  {start + len(part)}/{len(todo)}")
        print(f"done in {time.perf_counter() - t0:.0f} s")


if __name__ == "__main__":
    main()
