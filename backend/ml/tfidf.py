"""TF-IDF baseline: lexical ranking of job offers for a candidate.

This is the non-neural reference point of the evaluation. It ranks offers
exactly like early fusion does, with the same inputs and the same filters,
and changes only the representation:

    inputs    the candidate's 'full' text and each offer's 'full' text,
              built by ml/fields.py (title + skills + description)
    filters   the same hard filters (ml/recommend.py, offer_conditions)
    score     cosine similarity between TF-IDF vectors instead of
              sentence embeddings

Any difference in the results therefore comes from the representation alone.

Design choices:
- The vocabulary and IDF weights are learned from the offer catalogue only,
  the collection being searched. A CV is a query: it is projected onto that
  vocabulary, and words that appear in no offer are ignored.
- Accents are removed and text is lowercased, so "Développeur" and
  "developpeur" are one term. There is no stemming: it is language-specific
  and the corpus mixes French and English.
- French and English function words are removed (stop words). Single
  letters "c" and "r" are kept because they are programming languages.
- Dates are not content: a token must contain a letter, so years and
  numbers ("2023", "11") are dropped, and month names in English and
  French are stop words. Experience sections are full of dates, which
  would otherwise match any offer that mentions a year.
- The token pattern keeps "c++", "c#", "node.js" and "asp.net" whole.
- Unigrams and bigrams are used, so "service client" and "ressources
  humaines" count as terms of their own.
- min_df=2 drops terms that occur in a single offer (typos, names);
  max_df=0.5 drops terms present in more than half of the offers, which
  carry almost no ranking signal.
- sublinear_tf replaces a term count n by 1 + log(n), so a word repeated
  ten times in a long description does not dominate the vector.
- Vectors are L2-normalized, so cosine similarity is a dot product, as for
  the embeddings.

These settings are fixed before evaluation and are never tuned on the
labeled test set, so the baseline is not advantaged or handicapped by
the test data.

Offers sharing no term with the CV get a score of 0. They are not returned:
their relative order would be arbitrary, so the list may be shorter than k.
TF-IDF also cannot match a French CV with an English offer (no shared
words); this expected limit is what the multilingual embedding model fixes.
"""
from __future__ import annotations

import unicodedata

import numpy as np
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer

from ml.fields import candidate_field_texts, offer_field_texts
from ml.recommend import (Filters, Recommendation, candidate_profile, eligible_offer_ids,
                          to_recommendations)

# Common French function words, plus single letters left by elisions
# (l', d', j', qu', n', s', m', t') and the "H/F" of job titles.
# "c" is not listed: it is also the C programming language.
FRENCH_STOP_WORDS = frozenset("""
a afin ai aie aient aies ait alors as au aucun aucune aupres auquel aura aurai auront aussi
autre autres aux auxquels avaient avais avait avant avec avez aviez avoir avons ayant
ca car ce ceci cela celle celles celui cependant ces cet cette ceux chacun chaque chez ci
comme comment d dans de des desquels deux devra doit donc dont du duquel durant
elle elles en encore entre es est et etaient etais etait etant ete etre eu eux
f fait faire fois h hors i il ils j je jusqu jusque l la laquelle le lequel les lesquelles
lesquels leur leurs lors lorsque lui m ma mais me meme memes mes moi mon n ne ni non nos
notre nous on ont ou par parce parmi pas peu peut peuvent plus plusieurs pour pourquoi
pourra qu quand que quel quelle quelles quels qui quoi s sa sans se selon ses si sien
soi soit sommes son sont sous suis sur t ta te tel telle telles tels tes toi ton tous tout
toute toutes tres tu un une unes uns vers via voici voila vos votre vous y
""".split())


def strip_accents(text: str) -> str:
    """'Développeur' -> 'Developpeur' (same transformation as strip_accents='unicode')."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(ch))


# Month names and abbreviations, in English and French (experience dates).
MONTHS = frozenset("""
january february march april may june july august september october november december
jan feb mar apr jun jul aug sep sept oct nov dec
janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre
janv fev avr juil
""".split())

# Stop words are compared with tokens after lowercasing and accent removal.
STOP_WORDS = sorted({strip_accents(w) for w in FRENCH_STOP_WORDS | ENGLISH_STOP_WORDS | MONTHS})

# A token contains at least one letter (the lookahead), so pure numbers such
# as years are not tokens. It starts with a letter or digit and may contain
# "+" and "#" (c++, c#) and inner dots followed by letters or digits
# (node.js, asp.net). A final dot ("fin.") is not part of the token.
TOKEN_PATTERN = r"(?u)\b(?=\w*[^\W\d_])\w[\w+#]*(?:\.\w+)*"

DEFAULT_PARAMS = dict(strip_accents="unicode", lowercase=True, token_pattern=TOKEN_PATTERN,
                      stop_words=STOP_WORDS, ngram_range=(1, 2), min_df=2, max_df=0.5,
                      sublinear_tf=True, norm="l2")


class TfidfIndex:
    """TF-IDF vectors of the offer catalogue, ready to score a query text."""

    def __init__(self, offer_ids: list[int], texts: list[str], **params):
        if len(offer_ids) != len(texts):
            raise ValueError("offer_ids and texts must have the same length")
        self.offer_ids = np.asarray(offer_ids)
        self.vectorizer = TfidfVectorizer(**{**DEFAULT_PARAMS, **params})
        self.matrix = self.vectorizer.fit_transform(texts)   # offers x terms, rows L2-normalized

    @property
    def vocabulary_size(self) -> int:
        return len(self.vectorizer.vocabulary_)

    def scores(self, text: str) -> np.ndarray:
        """Cosine similarity between `text` and every offer, in offer_ids order."""
        query = self.vectorizer.transform([text])
        return (self.matrix @ query.T).toarray().ravel()

    def rank(self, text: str, k: int = 10, eligible: set[int] | None = None,
             min_score: float | None = None) -> list[tuple[int, float]]:
        """Top-k (offer_id, score) pairs, best first.

        `eligible` restricts the ranking to offers that passed the hard
        filters (None = all offers). Offers with a score of 0 are dropped.
        Ties are broken by offer id, so the ranking is deterministic.
        """
        scores = self.scores(text)
        keep = scores > 0
        if eligible is not None:
            keep &= np.isin(self.offer_ids, list(eligible))
        if min_score is not None:
            keep &= scores >= min_score
        idx = np.flatnonzero(keep)
        order = idx[np.lexsort((self.offer_ids[idx], -scores[idx]))][:k]
        return [(int(self.offer_ids[i]), float(scores[i])) for i in order]

    def top_terms(self, text: str, n: int = 10) -> list[tuple[str, float]]:
        """Highest-weighted terms of `text` in this index's vocabulary (for inspection)."""
        row = self.vectorizer.transform([text])
        terms = self.vectorizer.get_feature_names_out()
        order = np.argsort(-row.data)[:n]
        return [(str(terms[row.indices[i]]), float(row.data[i])) for i in order]


SELECT_OFFER_TEXTS = """
SELECT id, title, description, required_skills, nice_to_have_skills
FROM offers
WHERE NOT is_duplicate AND (%(max_id)s::bigint IS NULL OR id <= %(max_id)s::bigint)
ORDER BY id
"""


def build_tfidf_index(conn, max_offer_id: int | None = None, **params) -> TfidfIndex:
    """Fit the TF-IDF index on the 'full' text of every non-duplicate offer.

    Same offers and same text as the 'full' embeddings (scripts/embed_offers.py).
    max_offer_id fits it on the frozen evaluation catalogue (Filters.catalog_max_id),
    so the IDF statistics do not depend on offers scraped afterwards.
    Fitting takes about a second for a thousand offers; build it once per
    process and reuse it for every candidate.
    """
    ids, texts = [], []
    for oid, title, description, required, nice in conn.execute(SELECT_OFFER_TEXTS,
                                                                {"max_id": max_offer_id}):
        full = offer_field_texts(title, description, required, nice).get("full")
        if full:
            ids.append(oid)
            texts.append(full)
    return TfidfIndex(ids, texts, **params)


_index_cache: dict = {}


def cached_tfidf_index(conn, max_offer_id: int | None = None) -> TfidfIndex:
    """The TF-IDF index of the catalogue, rebuilt only when the catalogue changes.

    For the application (the hybrid ranking): one index per catalogue cap,
    refitted when the daily refresh adds offers (or flags new duplicates),
    detected by the count and highest id of the non-duplicate offers, as for
    the skill IDF weights (ml/late_fusion.skill_weights). Expired offers stay
    in the index, like in the evaluation's; the hard filters leave them out.
    """
    stamp = conn.execute(
        "SELECT count(*), max(id) FROM offers WHERE NOT is_duplicate "
        "AND (%(max_id)s::bigint IS NULL OR id <= %(max_id)s::bigint)",
        {"max_id": max_offer_id}).fetchone()
    cached = _index_cache.get(max_offer_id)
    if cached is None or cached[0] != tuple(stamp):
        _index_cache[max_offer_id] = (tuple(stamp), build_tfidf_index(conn, max_offer_id))
    return _index_cache[max_offer_id][1]


def recommend_tfidf(conn, index: TfidfIndex, candidate_id: int, k: int = 10,
                    filters: Filters | None = None) -> list[Recommendation]:
    """Top-k offers for a candidate with the TF-IDF baseline."""
    filters = filters or Filters()
    profile = candidate_profile(conn, candidate_id)
    text = candidate_field_texts(profile or {}).get("full")
    if not text:
        return []
    eligible = eligible_offer_ids(conn, filters)
    return to_recommendations(conn, index.rank(text, k, eligible, filters.min_score))
