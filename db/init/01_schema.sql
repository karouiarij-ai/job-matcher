CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS offers (
    id            BIGSERIAL PRIMARY KEY,
    offer_key     TEXT        NOT NULL UNIQUE,
    source        TEXT        NOT NULL,
    url           TEXT        NOT NULL,
    title         TEXT        NOT NULL,
    company       TEXT,
    location      TEXT,
    contract_type TEXT,
    description   TEXT,
    skills        JSONB       NOT NULL DEFAULT '[]',
    published_at  DATE,
    language      TEXT,
    is_active     BOOLEAN     NOT NULL DEFAULT TRUE,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    raw           JSONB       NOT NULL
);

CREATE INDEX IF NOT EXISTS offers_active_idx ON offers (is_active);