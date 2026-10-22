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

## Catalogue refresh

The job catalogue is collected again every day. One run scrapes the offers
newly listed in the Keejob sitemap, closes the offers that left the sitemap or
passed their closing date, cleans and deduplicates, loads into PostgreSQL,
extracts skills with the local LLM (Ollama must be running) and embeds the new
offers with every model. Each step is incremental: a run that stops half-way
is completed by the next one. Every run is logged in `scrape_runs` and shown
in the admin lab (`/admin/catalogue`).

```bash
cd backend
python -m scripts.refresh_offers --max-new 5 --models main   # small test run
python -m scripts.refresh_offers                              # one full run
python -m scripts.expire_offers                               # expiry only, dry run
python -m scripts.scheduler                                   # daily runs (keep it open)
```

The schedule is set in `.env` (`REFRESH_HOUR`, `REFRESH_MINUTE`,
`REFRESH_TIMEZONE`, `REFRESH_MODELS`); the default is 12:30, Africa/Tunis,
all four models. When the scheduler starts and the last successful run is
more than 20 hours old, it refreshes at once.
