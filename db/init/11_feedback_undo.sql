-- Undo of a reaction, kept in the append-only log.
--
-- An undo is a new event that points at the event it cancels, rather than a
-- deletion: the log stays a complete record of what candidates did, so the
-- online signals can count accidental swipes (the undo rate) instead of
-- losing them. Readers treat an event pointed at by an undo as not having
-- happened: an undone card comes back to the deck, an undone save leaves the
-- saved list.
--
-- Idempotent: safe to run again on a database that already has it.

ALTER TABLE feedback DROP CONSTRAINT IF EXISTS feedback_action_check;
ALTER TABLE feedback ADD CONSTRAINT feedback_action_check
    CHECK (action IN ('like', 'dismiss', 'save', 'unsave', 'open', 'undo'));

ALTER TABLE feedback ADD COLUMN IF NOT EXISTS undoes BIGINT
    REFERENCES feedback(id) ON DELETE CASCADE;

-- Only an undo points at another event, and every undo points at one.
ALTER TABLE feedback DROP CONSTRAINT IF EXISTS feedback_undo_target_check;
ALTER TABLE feedback ADD CONSTRAINT feedback_undo_target_check
    CHECK ((action = 'undo') = (undoes IS NOT NULL));

-- An event is undone at most once, even if two requests race.
CREATE UNIQUE INDEX IF NOT EXISTS feedback_undoes_idx ON feedback (undoes) WHERE undoes IS NOT NULL;
