-- Candidate profiles parsed from CVs, and their embeddings.
-- A candidate is identified by cv_key: the anonymous id of a test-set CV
-- (cv_xxxxxxxx) or, later, the id of a CV uploaded through the application.
-- No personal identifier (name, email, phone, address) is ever stored here:
-- they are removed before parsing.
CREATE TABLE IF NOT EXISTS candidates (
    id                  BIGSERIAL   PRIMARY KEY,
    cv_key              TEXT        NOT NULL UNIQUE,
    source              TEXT        NOT NULL DEFAULT 'test_set'
                        CHECK (source IN ('test_set', 'upload')),
    title               TEXT,
    language            TEXT,                 -- language the CV is written in
    language_codes      JSONB       NOT NULL DEFAULT '[]',   -- spoken languages (ISO 639-1)
    location            TEXT,
    years_of_experience REAL,                 -- NULL: unknown
    skills              JSONB       NOT NULL DEFAULT '[]',
    profile             JSONB       NOT NULL, -- full parsed profile, for display and review
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Same layout as offer_embeddings, so a CV field and an offer field with the
-- same name are compared directly (see backend/ml/fields.py).
CREATE TABLE IF NOT EXISTS candidate_embeddings (
    candidate_id BIGINT      NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    model        TEXT        NOT NULL,
    field        TEXT        NOT NULL
                 CHECK (field IN ('full', 'title', 'skills', 'description')),
    n_chunks     INT         NOT NULL,
    text_hash    TEXT        NOT NULL,
    embedding    vector      NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (candidate_id, model, field)
);
