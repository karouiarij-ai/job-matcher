-- Reactions of candidates to recommended offers, logged by the interface.
-- Each row is one event (an append-only log, never updated): the current
-- state of an offer for a candidate, such as "saved", is the latest event.
-- The log gives the online signals of the evaluation (like rate, dismiss
-- rate) and keeps the ranking configuration and position the offer was
-- shown with, so the signals can be compared across configurations.
CREATE TABLE IF NOT EXISTS feedback (
    id           BIGSERIAL   PRIMARY KEY,
    candidate_id BIGINT      NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    offer_id     BIGINT      NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
    action       TEXT        NOT NULL
                 CHECK (action IN ('like', 'dismiss', 'save', 'unsave', 'open')),
    position     INTEGER     CHECK (position >= 1),   -- rank of the card when shown
    score        REAL,                               -- match score when shown
    config       JSONB       NOT NULL,               -- model, fusion, skills, rules
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS feedback_candidate_idx ON feedback (candidate_id, created_at);
