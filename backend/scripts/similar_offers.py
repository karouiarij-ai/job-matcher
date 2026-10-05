"""Show the offers closest to a reference offer (sanity check of embeddings).

The reference is the first non-duplicate offer whose title contains the
given text. Scores are cosine similarities (vectors are L2-normalized, so
pgvector's negative inner product <#> gives -cosine).

Usage (from the backend folder):
    python -m scripts.similar_offers "ascenseur" --model main -k 5
    python -m scripts.similar_offers "ascenseur" --model baseline --field skills
"""
import argparse

from ml.embeddings import resolve_model

REFERENCE = """
SELECT o.id, o.title, o.city
FROM offers o
JOIN offer_embeddings e ON e.offer_id = o.id AND e.model = %(model)s AND e.field = %(field)s
WHERE NOT o.is_duplicate AND o.title ILIKE %(pattern)s
ORDER BY o.id
LIMIT 1
"""

NEIGHBOURS = """
SELECT o.title, o.city, round((-(e.embedding <#> r.embedding))::numeric, 3) AS cosine
FROM offer_embeddings e
JOIN offers o ON o.id = e.offer_id
JOIN offer_embeddings r
  ON r.offer_id = %(ref)s AND r.model = e.model AND r.field = e.field
WHERE e.model = %(model)s AND e.field = %(field)s
  AND e.offer_id <> %(ref)s AND NOT o.is_duplicate
ORDER BY e.embedding <#> r.embedding
LIMIT %(k)s
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("title", help="text contained in the reference offer's title")
    parser.add_argument("--model", default="main")
    parser.add_argument("--field", default="full",
                        choices=["full", "title", "skills", "description"])
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args()

    import psycopg

    from app.config import settings

    params = {"model": resolve_model(args.model), "field": args.field,
              "pattern": f"%{args.title}%", "k": args.k}
    with psycopg.connect(settings.database_url) as conn:
        ref = conn.execute(REFERENCE, params).fetchone()
        if ref is None:
            print("No embedded offer has this text in its title.")
            return
        params["ref"] = ref[0]
        print(f"reference: {ref[1]} ({ref[2]})  model={params['model']} field={args.field}")
        for title, city, cosine in conn.execute(NEIGHBOURS, params):
            print(f"  {cosine}  {title} ({city})")


if __name__ == "__main__":
    main()
