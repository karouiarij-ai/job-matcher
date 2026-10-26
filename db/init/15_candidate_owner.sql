-- Each uploaded CV belongs to the account that uploaded it.
--
-- The candidate routes only show a CV to its owner. Test-set CVs and the CVs
-- uploaded before accounts existed keep owner_id NULL: no candidate can reach
-- them, and the admin lab still sees them all.
--
-- ON DELETE CASCADE: deleting an account deletes its CVs, and with them their
-- embeddings and reactions (both cascade from candidates). An account's data
-- leaves with it.
ALTER TABLE candidates
    ADD COLUMN IF NOT EXISTS owner_id BIGINT REFERENCES users (id) ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS candidates_owner_idx ON candidates (owner_id);
