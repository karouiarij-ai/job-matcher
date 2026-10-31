# Khedma: job recommendation from a CV

End-of-study project, Data Science and Artificial Intelligence Engineering, TekUP University.

Khedma recommends Tunisian job offers for a candidate's CV. Offers are collected
every day from [Keejob](https://www.keejob.com), CVs are read by a free language
model running locally, and offers are ranked by **content-based filtering** on
**multilingual sentence embeddings**, so a French CV matches an English offer and
the reverse. Every recommendation is explained: matched and missing skills, the
experience and education checks, and the contribution of each field to the score.

The full method and results are in the report (LaTeX, `Rapport Latex/pfe_report_latex`),
structured by the six phases of CRISP-DM.

## Features

- **CV upload** (PDF or DOCX, scanned CVs through OCR), parsed in the background by
  Qwen2.5 3B with Ollama; personal identifiers are removed before any processing.
- **Profile review**: editable skills, positions with their dates, experience timeline.
- **Match cards** in a swipe deck: score, matched and missing skills, offer details,
  and the score broken down by field; like, pass, save, undo.
- **Filters** by city, contract type and minimum score; saved and liked offers.
- **Accounts**: Argon2id passwords, HttpOnly session cookies, each CV visible to its
  owner only, administrator role.
- **French and English interface**, light and dark themes, phone layout, installable
  as an app (PWA).
- **Administrator laboratory**: rank one CV with two configurations side by side,
  with the ground-truth labels and metrics; reaction rates per configuration;
  history of the daily refresh.
- **Daily catalogue refresh**: scraping, expiry, cleaning, deduplication, skill
  extraction and embedding, incremental and logged.

## Results

On a test collection of 34 consented CVs and 2,203 judged offer–CV pairs, 21
configurations were compared (4 embedding models, TF-IDF, early and late fusion,
skill scoring, rules). The deployed configuration is late fusion with the
multilingual MiniLM-L12 model, skills cosine and experience/education penalties.

| Configuration | NDCG@10 | P@10 |
|---|---|---|
| TF-IDF baseline | 0.455 | 0.412 |
| **Late fusion + rules, multilingual MiniLM-L12 (deployed)** | **0.482** | **0.442** |

The gain over keywords is concentrated in IT (NDCG@10 0.566 against 0.342) and is
not statistically significant on average with 33 evaluated CVs. CV skill extraction
reaches F1 = 0.926; ranking the catalogue for one CV takes about 27 ms on a CPU.
Details, confidence intervals and the error analysis are in chapter 5 of the report.

## Architecture

```
Browser (Angular PWA)
   │  pages, /api
   ▼
web: nginx ──/api──▶ api: FastAPI (accounts, candidates, offers, admin lab;
                     │              CV parsing, embeddings, ranking)
                     ├──▶ db: PostgreSQL 16 + pgvector
                     └──▶ Ollama on the host (qwen2.5:3b)
scheduler: daily refresh (APScheduler) ──▶ Keejob sitemap, db, Ollama
```

| Layer | Technologies |
|---|---|
| Front end | Angular 22, Angular Material, Transloco, service worker |
| Backend | Python 3.12, FastAPI, Pydantic, psycopg 3 |
| Machine learning | sentence-transformers (CPU), scikit-learn, Ollama + qwen2.5:3b |
| Documents | PyMuPDF, python-docx, Tesseract OCR, langdetect |
| Scraping | requests, BeautifulSoup, APScheduler |
| Storage | PostgreSQL 16 with pgvector |
| Deployment | Docker Compose, nginx |

## Repository layout

```
backend/
  app/          FastAPI application: routers, accounts, ranking, explanations, uploads
  ml/           embeddings, early and late fusion, TF-IDF, skill matching, rules
  processing/   CV text extraction, redaction, sections, dates, LLM parsing; offer
                cleaning, deduplication, skill extraction, expiry
  scraper/      Keejob scraper (sitemap, robots.txt, 2 s between requests)
  evaluation/   metrics, bootstrap and significance tests, agreement, pooling,
                experiments, learned weights, error analysis, annotation tools
  scripts/      command-line entry points (python -m scripts.<name>)
  probes/       access tests of the candidate job boards (source selection)
db/init/        SQL migrations, applied in order on an empty database
frontend/       Angular application; tools/ for screenshots, icons and serving a build
tests/          backend tests (pytest)
docs/           annotation guides (relevance, CV parsing)
notebooks/      exploratory data analysis
report_assets/  tables and figures exported for the report
Rapport Latex/  the report
```

The `data/` folder (scraped pages, offers, CVs, parsed profiles, annotations) is not
in the repository: it contains personal data and third-party content.

## Run with Docker Compose

Requirements: Docker, and [Ollama](https://ollama.com) on the host with the parsing
model pulled once:

```bash
ollama pull qwen2.5:3b
```

From the repository root:

```bash
cp .env.example .env                  # then set POSTGRES_PASSWORD
docker compose up -d --build          # db, model download (once), api, web
docker compose ps                     # api "healthy", models "exited (0)"
```

- Web interface: http://localhost:8080
- API documentation: http://localhost:8000/docs
- Daily refresh, opt-in: `docker compose --profile scheduler up -d`

The first build downloads PyTorch (CPU-only) and the four embedding models, which
takes a while; later starts take seconds.

**Fill the database.** A new database is empty. Either restore a dump of an existing
installation:

```bash
# on the source machine
docker exec jobmatcher-db pg_dump -U jobmatcher -d jobmatcher -Fc -f /tmp/jobmatcher.dump
docker cp jobmatcher-db:/tmp/jobmatcher.dump .

# on the target machine
docker compose up -d db
docker compose cp jobmatcher.dump db:/tmp/jobmatcher.dump
docker compose exec db dropdb -U jobmatcher --maintenance-db=postgres jobmatcher
docker compose exec db createdb -U jobmatcher jobmatcher
docker compose exec db pg_restore -U jobmatcher -d jobmatcher --no-owner /tmp/jobmatcher.dump
```

or collect a new catalogue with one refresh run (scraping is polite, so a full
catalogue takes some time):

```bash
docker compose run --rm api python -m scripts.refresh_offers
```

**Accounts.** Candidates sign up in the interface. An administrator account, needed
for the laboratory, is created from the command line:

```bash
docker compose exec api python -m scripts.create_user you@example.com --admin
```

The laboratory shows ground-truth labels when `data/annotation/qrels.json` is present
(mounted read-only).

## Development without Docker for the application

The database still runs in its container; the API and the interface run directly.

```bash
cp .env.example .env                  # set POSTGRES_PASSWORD and DATABASE_URL
docker compose up -d db               # PostgreSQL + pgvector on 127.0.0.1:15432

python -m venv .venv
source .venv/bin/activate             # Windows: .venv\Scripts\activate
pip install -r requirements.txt       # backend, tests and notebook tools
```

On Linux without a GPU, install the CPU build of PyTorch first to avoid the large
CUDA build: `pip install torch --index-url https://download.pytorch.org/whl/cpu`.
On Windows, set `TESSERACT_CMD` in `.env` to the Tesseract executable (OCR fallback).

```bash
cd backend
uvicorn app.main:app --reload         # http://localhost:8000/docs

cd ../frontend
npm ci
npx ng serve                          # http://localhost:4200, /api proxied to :8000
```

`ng serve` does not run the service worker; to try the installable app, see
`frontend/README.md`.

## Tests

```bash
python -m pytest                      # from the repository root (pytest.ini)
cd frontend && npx ng test --watch=false
```

The database tests are skipped unless `TEST_DATABASE_URL` is set; the project's
`DATABASE_URL` works, because they run in a temporary schema that they drop
afterwards, without touching the project's tables.

## Catalogue refresh

One run scrapes the offers newly listed in the Keejob sitemap, closes the offers
that left the sitemap or passed their closing date, cleans and deduplicates, loads
them into PostgreSQL, extracts skills with the local LLM (Ollama must be running)
and embeds the new offers with every model. Each step is incremental: a run that
stops half-way is completed by the next one, and an offer becomes visible only once
it is embedded. Every run is logged in `scrape_runs` and shown in the laboratory
(`/admin/catalogue`).

```bash
cd backend
python -m scripts.refresh_offers --max-new 5 --models main   # small test run
python -m scripts.refresh_offers                              # one full run
python -m scripts.expire_offers                               # expiry only, dry run
python -m scripts.scheduler                                   # daily runs (keep it open)
```

The schedule is set in `.env` (`REFRESH_HOUR`, `REFRESH_MINUTE`, `REFRESH_TIMEZONE`,
`REFRESH_MODELS`); the default is 12:30, Africa/Tunis, all four models. When the
scheduler starts and the last successful run is more than 20 hours old, it
refreshes at once.

## Reproducing the evaluation

The evaluation needs the frozen ground truth (`data/annotation/qrels.json`) and the
test-set CVs, which are not distributed. With them, from `backend/`:

```bash
python -m scripts.run_experiments rank        # rank the test CVs with every system
python -m scripts.run_experiments evaluate    # metrics, confidence intervals, tests
python -m scripts.tune_weights                # learned late-fusion weights
python -m scripts.error_analysis all          # sectors, score scales, failure cases
python -m scripts.parsing_eval score <labels.json>   # CV parsing evaluation
```

The LaTeX tables are written to `report_assets/` and copied into the report.

## Data and ethics

- Only Keejob is scraped: its robots.txt allows it, and the scraper waits 2 seconds
  between requests. Tanitjobs is protected against automated access, and this
  protection was respected; LinkedIn's terms forbid scraping.
- The test CVs were collected with the consent of their owners, for this project
  only. CVs are processed locally; no CV text is sent to an external service.
- Names, emails, phone numbers, links and addresses are removed before parsing, and
  a script checks that none remains in the stored profiles.
