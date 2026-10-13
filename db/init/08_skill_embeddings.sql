-- One vector per distinct skill and embedding model, for skill-level matching.
-- skill_key is the normalized form of the skill (ml/skills.py, skill_key):
-- lowercased, accents removed, spaces collapsed, so "Comptabilité" and
-- "comptabilite " share one row. skill is the text that was embedded (the
-- first spelling seen), kept for inspection.
-- Offer and CV skills share the table: a skill is embedded once, whichever
-- side it comes from.
CREATE TABLE IF NOT EXISTS skill_embeddings (
    model      TEXT        NOT NULL,
    skill_key  TEXT        NOT NULL,
    skill      TEXT        NOT NULL,
    embedding  vector      NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (model, skill_key)
);
