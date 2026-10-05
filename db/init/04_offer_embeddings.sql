-- One vector per offer, per embedding model, per field.
--   field 'full'                          -> early fusion (one vector per offer)
--   fields 'title', 'skills', 'description' -> late fusion (one vector per field)
-- The vector column has no fixed dimension so models of different sizes
-- (384, 768) share the table; queries always filter on one model.
-- text_hash identifies the exact text that was embedded: if an offer's text
-- changes, the embedding script detects it and re-embeds that field only.
CREATE TABLE IF NOT EXISTS offer_embeddings (
    offer_id   BIGINT      NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
    model      TEXT        NOT NULL,
    field      TEXT        NOT NULL
               CHECK (field IN ('full', 'title', 'skills', 'description')),
    n_chunks   INT         NOT NULL,
    text_hash  TEXT        NOT NULL,
    embedding  vector      NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (offer_id, model, field)
);

CREATE INDEX IF NOT EXISTS offer_embeddings_model_field_idx
    ON offer_embeddings (model, field);
