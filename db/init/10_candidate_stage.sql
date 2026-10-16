-- Step reached by a CV being processed, shown by the interface while it waits:
-- queued (behind another CV), reading (text extraction and removal of contact
-- details), understanding (local LLM), embedding (profile vectors). NULL once
-- the candidate is ready or failed, and for test-set CVs.
ALTER TABLE candidates
    ADD COLUMN IF NOT EXISTS stage TEXT
        CHECK (stage IN ('queued', 'reading', 'understanding', 'embedding'));
