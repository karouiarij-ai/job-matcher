import pytest

from ml.recommend import Filters, build_early_query, build_eligible_query
from ml.tfidf import STOP_WORDS, TfidfIndex, strip_accents

OFFERS = {
    1: "Développeur Java\nJava, Spring Boot\nDéveloppement d'API REST pour une banque",
    2: "Comptable\nComptabilité, fiscalité\nTenue de la comptabilité et déclarations fiscales",
    3: "Téléconseiller\nService client, relation client\nTraitement des appels du service client",
    4: "Développeur C++\nC++, C#\nDéveloppement de logiciels embarqués",
    5: "Ingénieur Node.js\nnode.js, JavaScript\nDéveloppement backend avec node.js",
}


def make_index(**params):
    # min_df=1 and max_df=1.0: the default thresholds are meant for a
    # thousand offers and would empty the vocabulary of this tiny corpus.
    return TfidfIndex(list(OFFERS), list(OFFERS.values()),
                      **{"min_df": 1, "max_df": 1.0, **params})


def tokens(index, text):
    return index.vectorizer.build_analyzer()(text)


def test_accents_case_and_stop_words_are_normalized():
    index = make_index(ngram_range=(1, 1))
    assert tokens(index, "Développeur de la Comptabilité") == ["developpeur", "comptabilite"]


def test_programming_language_names_are_kept_whole():
    index = make_index(ngram_range=(1, 1))
    assert tokens(index, "C++, C#, Node.js, ASP.NET et R") == ["c++", "c#", "node.js", "asp.net", "r"]
    assert tokens(index, "fin.") == ["fin"]


def test_dates_and_numbers_are_not_terms():
    index = make_index(ngram_range=(1, 1))
    assert tokens(index, "Aug 2023 – Present, janvier 2019, 11 ans") == ["present", "ans"]
    assert tokens(index, "3D, S4HANA, Office 365") == ["3d", "s4hana", "office"]


def test_c_is_not_a_stop_word_but_elisions_are():
    assert "c" not in STOP_WORDS and "r" not in STOP_WORDS
    assert {"d", "l", "qu", "h", "f"} <= set(STOP_WORDS)
    assert all(word == strip_accents(word) for word in STOP_WORDS)


def test_bigrams_capture_multi_word_skills():
    index = make_index()
    assert "service client" in index.vectorizer.vocabulary_


def test_the_matching_offer_ranks_first():
    index = make_index()
    ranked = index.rank("Comptable confirmé, comptabilité générale et fiscalité")
    assert ranked[0][0] == 2
    assert all(0 < score <= 1 for _, score in ranked)
    assert [s for _, s in ranked] == sorted((s for _, s in ranked), reverse=True)


def test_offers_without_any_shared_term_are_not_returned():
    index = make_index()
    ranked = index.rank("Comptabilité")
    assert [oid for oid, _ in ranked] == [2]


def test_eligible_offers_k_and_min_score_restrict_the_ranking():
    index = make_index()
    query = "Développeur Java, C++ et node.js"
    everything = index.rank(query, k=10)
    assert {oid for oid, _ in everything} == {1, 4, 5}
    assert [oid for oid, _ in index.rank(query, k=10, eligible={4, 2})] == [4]
    assert len(index.rank(query, k=2)) == 2
    threshold = everything[1][1]
    assert [oid for oid, _ in index.rank(query, k=10, min_score=threshold)] == \
        [oid for oid, _ in everything[:2]]


def test_ties_are_broken_by_offer_id():
    index = TfidfIndex([7, 3, 5], ["java", "java", "java"], min_df=1, max_df=1.0)
    assert [oid for oid, _ in index.rank("java")] == [3, 5, 7]


def test_unknown_words_give_an_empty_ranking():
    assert make_index().rank("astrophysique quantique") == []


def test_cosine_of_an_offer_with_itself_is_one():
    index = make_index()
    assert index.scores(OFFERS[3])[2] == pytest.approx(1.0)


def test_top_terms_show_the_heaviest_terms():
    terms = [t for t, _ in make_index().top_terms("service client service client appels", n=3)]
    assert "service client" in terms


def test_ids_and_texts_must_align():
    with pytest.raises(ValueError):
        TfidfIndex([1, 2], ["only one"])


def test_eligible_query_uses_the_same_hard_filters_as_early_fusion():
    filters = Filters(languages=["fr"], cities=["Tunis"], contract_types=["CDI"], min_score=0.5)
    eligible_sql, eligible_params = build_eligible_query(filters)
    early_sql, early_params = build_early_query(filters)
    assert "min_score" not in eligible_params
    assert {k: v for k, v in early_params.items() if k != "min_score"} == eligible_params
    for condition in ("NOT o.is_duplicate", "o.is_active", "o.language = ANY(%(offer_languages)s)",
                      "required_languages && %(missing_languages)s",
                      "lower(o.city) = ANY(%(cities)s)", "o.contract_type = ANY(%(contract_types)s)"):
        assert condition in eligible_sql and condition in early_sql


class FakeConn:
    """Answers the three queries of build_tfidf_index and recommend_tfidf."""

    def __init__(self, offers, profile, eligible):
        self.offers, self.profile, self.eligible = offers, profile, eligible

    def execute(self, sql, params=None):
        if "required_skills" in sql:              # offer texts for the index
            return iter([(oid, t, d, req, None) for oid, (t, d, req) in self.offers.items()])
        if "SELECT profile" in sql:                # candidate profile
            return _Result([(self.profile,)])
        if sql.startswith("SELECT o.id"):          # eligible offers
            return iter([(oid,) for oid in self.eligible])
        if "url" in sql:                           # offer cards
            return iter([(oid, self.offers[oid][0], "Co", "Tunis", "CDI", "fr", f"u{oid}")
                         for oid in params[0]])
        raise AssertionError(sql)


class _Result(list):
    def fetchone(self):
        return self[0] if self else None


def test_recommend_tfidf_end_to_end_with_a_fake_connection():
    from ml.tfidf import build_tfidf_index, recommend_tfidf
    offers = {10: ("Comptable", "Comptabilité générale et fiscalité", ["comptabilité"]),
              11: ("Comptable senior", "Comptabilité et audit", ["comptabilité", "audit"]),
              12: ("Téléconseiller", "Service client", ["relation client"])}
    profile = {"title": "Comptable", "skills": ["Comptabilité", "Audit"], "summary": None,
               "experience_text": "Comptable chez un cabinet d'audit"}
    conn = FakeConn(offers, profile, eligible=[11, 12])
    index = build_tfidf_index(conn, min_df=1, max_df=1.0)
    recs = recommend_tfidf(conn, index, candidate_id=1, k=5)
    assert [r.offer_id for r in recs] == [11]           # offer 10 is filtered out, 12 shares no term
    assert recs[0].title == "Comptable senior" and recs[0].url == "u11"
    assert recommend_tfidf(FakeConn(offers, {}, [11]), index, candidate_id=1) == []
