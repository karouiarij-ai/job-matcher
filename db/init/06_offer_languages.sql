-- Maps Keejob's French language names to ISO 639-1 codes.
-- STRICT: NULL in -> NULL out ("unknown", not "no requirement").
CREATE OR REPLACE FUNCTION lang_names_to_codes(s text)
RETURNS text[] LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT coalesce(array_agg(DISTINCT m.code ORDER BY m.code), '{}'::text[])
  FROM regexp_split_to_table(lower(s), '\s+') AS t(name)
  JOIN (VALUES ('arabe','ar'), ('français','fr'), ('francais','fr'),
               ('anglais','en'), ('allemand','de'), ('italien','it'),
               ('espagnol','es')) AS m(name, code)
    ON m.name = t.name
$$;

ALTER TABLE offers
  ADD COLUMN IF NOT EXISTS required_languages text[]
  GENERATED ALWAYS AS (lang_names_to_codes(raw->>'languages')) STORED;