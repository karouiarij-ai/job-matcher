"""Embed job offers into offer_embeddings, field by field (incremental).

For every non-duplicate offer, the fields 'full', 'title', 'skills' and
'description' are embedded with chunk averaging (see ml/embeddings.py).
A field is (re-)embedded only if it has no vector yet for this model or if
its text changed since it was embedded (text_hash differs). Progress is
committed after each batch, so an interrupted run resumes where it stopped.

Usage (from the backend folder):
    python -m scripts.embed_offers --model main
    python -m scripts.embed_offers --model baseline
    python -m scripts.embed_offers --model mpnet
    python -m scripts.embed_offers --model e5
    python -m scripts.embed_offers --model main --limit 20
"""
import argparse
import hashlib
import os
import time
from collections import defaultdict

from ml.embeddings import embed_texts, prefix_for, resolve_model, to_pgvector
from ml.fields import offer_field_texts

SELECT_OFFERS = """
SELECT id, title, description, required_skills, nice_to_have_skills
FROM offers
WHERE NOT is_duplicate
ORDER BY id
"""

SELECT_HASHES = """
SELECT offer_id, field, text_hash FROM offer_embeddings WHERE model = %s
"""

UPSERT = """
INSERT INTO offer_embeddings (offer_id, model, field, n_chunks, text_hash, embedding)
VALUES (%s, %s, %s, %s, %s, %s::vector)
ON CONFLICT (offer_id, model, field) DO UPDATE
SET n_chunks = EXCLUDED.n_chunks,
    text_hash = EXCLUDED.text_hash,
    embedding = EXCLUDED.embedding,
    created_at = now()
"""


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def embed_offers(conn, model, model_name: str, limit: int | None = None,
                 batch: int = 256, log=print) -> dict:
    """Embed the offer fields that are new or changed for this model; return the counts.

    Commits after each batch, so an interrupted run resumes where it stopped.
    """
    existing = {(oid, field): h for oid, field, h in conn.execute(SELECT_HASHES, (model_name,))}

    todo = []  # (offer_id, field, text, hash)
    offers_todo = set()
    n_offers = 0
    for oid, title, description, required, nice in conn.execute(SELECT_OFFERS):
        n_offers += 1
        if limit and oid not in offers_todo and len(offers_todo) >= limit:
            continue
        for field, text in offer_field_texts(title, description, required, nice).items():
            h = text_hash(text)
            if existing.get((oid, field)) != h:
                todo.append((oid, field, text, h))
                offers_todo.add(oid)

    log(f"offers={n_offers} offers_to_embed={len(offers_todo)} fields_to_embed={len(todo)}")

    chunks_per_field = defaultdict(list)
    t0 = time.perf_counter()
    for start in range(0, len(todo), batch):
        part = todo[start:start + batch]
        vectors, n_chunks = embed_texts(model, [t[2] for t in part],
                                        prefix=prefix_for(model_name, "passage"))
        rows = []
        for (oid, field, _, h), vec, n in zip(part, vectors, n_chunks):
            rows.append((oid, model_name, field, n, h, to_pgvector(vec)))
            chunks_per_field[field].append(n)
        with conn.cursor() as cur:
            cur.executemany(UPSERT, rows)
        conn.commit()
        log(f"  {start + len(part)}/{len(todo)} fields  {time.perf_counter() - t0:.0f}s")

    seconds = time.perf_counter() - t0
    total_chunks = sum(sum(v) for v in chunks_per_field.values())
    log(f"done: fields={len(todo)} chunks={total_chunks} seconds={seconds:.1f}")
    for field in ("full", "title", "skills", "description"):
        values = chunks_per_field.get(field)
        if values:
            log(f"  {field:<12} n={len(values):<4} mean_chunks={sum(values) / len(values):.2f} "
                f"max_chunks={max(values)}")
    return {"offers_embedded": len(offers_todo), "fields": len(todo),
            "chunks": total_chunks, "seconds": round(seconds, 1)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default="main",
                        help="'main', 'baseline', 'mpnet', 'e5' or a full sentence-transformers model name")
    parser.add_argument("--limit", type=int, help="embed at most this many offers (quick test)")
    parser.add_argument("--batch", type=int, default=256, help="field texts per encoding call")
    args = parser.parse_args()
    model_name = resolve_model(args.model)

    # The models are already in the local Hugging Face cache: never go online.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import psycopg
    from sentence_transformers import SentenceTransformer

    from app.config import settings

    t_load = time.perf_counter()
    model = SentenceTransformer(model_name, device="cpu")
    print(f"model={model_name} max_seq_length={model.max_seq_length} "
          f"dim={model.get_sentence_embedding_dimension()} "
          f"loaded_in={time.perf_counter() - t_load:.1f}s")
    with psycopg.connect(settings.database_url) as conn:
        embed_offers(conn, model, model_name, args.limit, args.batch)


if __name__ == "__main__":
    main()
