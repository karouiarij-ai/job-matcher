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

from ml.candidate_store import embed_new_skills
from ml.embeddings import resolve_model
from ml.skills import distinct_skills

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


def embed_skills(conn, model, model_name: str, batch: int = 256, log=print) -> dict:
    """Embed the offer and CV skills that have no vector yet for this model."""
    skills = distinct_skills(row[0] for row in conn.execute(SELECT_SKILLS))
    log(f"{model_name}: {len(skills)} distinct skills")
    t0 = time.perf_counter()
    n = embed_new_skills(conn, model, model_name, skills.values(), batch=batch,
                         progress=lambda done, todo: log(f"  {done}/{todo}"))
    conn.commit()
    log(f"{n} embedded, the others were already embedded ({time.perf_counter() - t0:.0f} s)")
    return {"distinct_skills": len(skills), "embedded": n}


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
        model = SentenceTransformer(model_name, device="cpu")
        embed_skills(conn, model, model_name, args.batch)


if __name__ == "__main__":
    main()
