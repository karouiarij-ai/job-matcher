-- Processing status of a candidate. A CV uploaded through the application is
-- parsed and embedded in the background (about one minute on CPU), so its row
-- exists before its profile does. Test-set CVs are loaded already parsed: 'ready'.
ALTER TABLE candidates
    ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'ready'
        CHECK (status IN ('processing', 'ready', 'failed')),
    ADD COLUMN IF NOT EXISTS error  TEXT;   -- reason of a failure, NULL otherwise