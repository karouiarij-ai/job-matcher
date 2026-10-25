-- Recognise more of the language names Keejob uses for required languages.
--
-- 06_offer_languages.sql knew only Arabic, French, English, German, Italian
-- and Spanish. The catalogue also asks for Portuguese and Russian (call-centre
-- offers), and the same recruiters post in Turkish and Dutch, so these names
-- are added together with Chinese, which the CV parser already recognises.
--
-- required_languages is a STORED generated column: replacing the function
-- alone would leave the stored values stale. The column is dropped and added
-- again so PostgreSQL recomputes it for every row. Nothing else depends on it.
--
-- Every code added here other than ar/fr/en must also be listed in
-- ml/recommend.py BLOCKING_LANGUAGES (checked by tests/test_language_codes.py).

ALTER TABLE offers DROP COLUMN IF EXISTS required_languages;

-- STRICT: NULL in -> NULL out ("unknown", not "no requirement").
CREATE OR REPLACE FUNCTION lang_names_to_codes(s text)
RETURNS text[] LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT coalesce(array_agg(DISTINCT m.code ORDER BY m.code), '{}'::text[])
  FROM regexp_split_to_table(lower(s), '\s+') AS t(name)
  JOIN (VALUES ('arabe','ar'), ('français','fr'), ('francais','fr'),
               ('anglais','en'), ('allemand','de'), ('italien','it'),
               ('espagnol','es'), ('portugais','pt'), ('russe','ru'),
               ('turc','tr'), ('néerlandais','nl'), ('neerlandais','nl'),
               ('chinois','zh')) AS m(name, code)
    ON m.name = t.name
$$;

ALTER TABLE offers
  ADD COLUMN required_languages text[]
  GENERATED ALWAYS AS (lang_names_to_codes(raw->>'languages')) STORED;
