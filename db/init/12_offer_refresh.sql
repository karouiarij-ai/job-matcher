-- Periodic refresh of the catalogue.
--
-- expired_at / expiry_reason record why an offer left the active catalogue:
--   left_sitemap         the offer is no longer listed in the source's job sitemap
--   valid_through_passed the closing date published by the source has passed
-- Expired offers are kept (feedback, saved offers and the frozen evaluation
-- catalogue reference them); only is_active changes.
ALTER TABLE offers
    ADD COLUMN IF NOT EXISTS expired_at    TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS expiry_reason TEXT;

-- One row per refresh run: what each step did, for monitoring and for the
-- system metrics of the evaluation (scraping success rate, run duration).
CREATE TABLE IF NOT EXISTS scrape_runs (
    id          BIGSERIAL   PRIMARY KEY,
    source      TEXT        NOT NULL DEFAULT 'keejob',
    trigger     TEXT        NOT NULL DEFAULT 'manual'
                CHECK (trigger IN ('manual', 'schedule')),
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    status      TEXT        NOT NULL DEFAULT 'running'
                CHECK (status IN ('running', 'ok', 'partial', 'failed')),
    stats       JSONB       NOT NULL DEFAULT '{}',
    error       TEXT
);

CREATE INDEX IF NOT EXISTS scrape_runs_started_idx ON scrape_runs (started_at DESC);
