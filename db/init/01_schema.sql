-- =====================================================================
-- Job Matcher schema - step 1 (job offers + embeddings + scraping runs)
-- Candidate/CV tables are added on Day 2 with the parsing module.
-- =====================================================================
CREATE EXTENSION IF NOT EXISTS vector;

-- One row per job offer, whatever the source site.
CREATE TABLE IF NOT EXISTS job_offers (
    id              BIGSERIAL PRIMARY KEY,
    offer_key       TEXT NOT NULL UNIQUE,      -- sha256 of the normalized source URL (incremental updates)
    content_hash    TEXT,                      -- sha256 of normalized title+company+description (cross-site dedup)
    source          TEXT NOT NULL,             -- 'tanitjobs', 'keejob', ...
    source_url      TEXT NOT NULL,
    title           TEXT NOT NULL,
    company         TEXT,
    location        TEXT,
    contract_type   TEXT,
    description     TEXT,
    skills_listed   TEXT[],                    -- skills when the site lists them explicitly
    published_at    DATE,
    language        VARCHAR(8),                -- filled by language detection (fr / en / mixed)
    parsed          JSONB,                     -- structured output of the LLM extraction (Day 2)
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    duplicate_of    BIGINT REFERENCES job_offers(id),
    first_seen_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_offers_active       ON job_offers (is_active);
CREATE INDEX IF NOT EXISTS idx_offers_content_hash ON job_offers (content_hash);
CREATE INDEX IF NOT EXISTS idx_offers_source       ON job_offers (source);

-- Embeddings live in their own table: one row per (offer, model, field).
--   field = 'full'  -> early fusion (one vector per document)
--   field = 'skills' | 'title' | 'experience' | 'education' -> late fusion
-- The vector column has no fixed dimension, so 384-d (MiniLM) and 768-d
-- (mpnet, e5) models can coexist for the model comparison.
CREATE TABLE IF NOT EXISTS offer_embeddings (
    offer_id    BIGINT NOT NULL REFERENCES job_offers(id) ON DELETE CASCADE,
    model_name  TEXT   NOT NULL,
    field       TEXT   NOT NULL,
    embedding   vector NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (offer_id, model_name, field)
);

-- One row per scraper execution: feeds the "scraping success rate" system metric.
CREATE TABLE IF NOT EXISTS scrape_runs (
    id             BIGSERIAL PRIMARY KEY,
    source         TEXT NOT NULL,
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at    TIMESTAMPTZ,
    pages_fetched  INT DEFAULT 0,
    offers_seen    INT DEFAULT 0,
    offers_new     INT DEFAULT 0,
    errors         INT DEFAULT 0,
    status         TEXT DEFAULT 'running'      -- running | success | partial | failed
);
