# Job Matcher - Intelligent Job Recommendation System

End-of-study project (TekUP University). CV <-> Tunisian job offer matching with
multilingual sentence embeddings and content-based filtering.

## Step 1 - database + API skeleton

```bash
cp .env.example .env
docker compose up -d db              # PostgreSQL 16 + pgvector on port 5433
docker compose ps                    # wait for "healthy"

cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Test: open http://localhost:8000/health, expected:
`{"status":"ok","pgvector":"0.x.x","job_offers":0}`

pgvector smoke test:
```bash
docker exec -it jobmatch-db psql -U jobmatch -d jobmatch -c \
"SELECT '[1,0,0]'::vector <=> '[0.9,0.1,0]'::vector AS cosine_distance;"
```
(`<=>` is cosine distance = 1 - cosine similarity.)

Schema changes: init scripts only run on an empty volume.
To reset: `docker compose down -v && docker compose up -d db`.
