-- Skills extracted from each offer by the local LLM, kept apart from the
-- "skills" column (skills listed by the job board itself).
-- NULL means "not extracted yet"; an empty array means "extracted, nothing kept".
ALTER TABLE offers
    ADD COLUMN IF NOT EXISTS required_skills     JSONB,
    ADD COLUMN IF NOT EXISTS nice_to_have_skills JSONB,
    ADD COLUMN IF NOT EXISTS skills_model        TEXT;