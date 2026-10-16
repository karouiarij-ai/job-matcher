import sys
from pathlib import Path

import numpy as np
import pytest

from ml.embeddings import (  
    chunk_text, embed_texts, resolve_model, split_sentences, to_pgvector,
)
from ml.fields import offer_field_texts, skills_text


def count_words(s: str) -> int:
    return len(s.split())


class FakeTokenizer:
    def tokenize(self, s: str) -> list[str]:
        return s.split()


class FakeModel:
    """One token per word; each chunk's vector is set by its first word."""

    max_seq_length = 7  # budget = 5 tokens after the 2 special tokens
    tokenizer = FakeTokenizer()
    basis = {"a": [1.0, 0.0], "b": [0.0, 1.0]}

    def __init__(self):
        self.calls = []

    def encode(self, texts, **kwargs):
        self.calls.append(list(texts))
        return np.array([self.basis[t.split()[0]] for t in texts], dtype=np.float32)


def test_split_sentences_handles_punctuation_lines_and_bullets():
    text = "Nous recrutons. Profil:\n- Java\n• Spring Boot\n\nAnglais courant !"
    assert split_sentences(text) == ["Nous recrutons.", "Profil:", "Java", "Spring Boot",
                                     "Anglais courant !"]


def test_split_sentences_keeps_dotted_names_together():
    assert split_sentences("Node.js et Vue.js requis.") == ["Node.js et Vue.js requis."]


def test_chunks_respect_the_budget_and_keep_every_word_in_order():
    text = "one two three. four five. six seven eight nine. ten"
    chunks = chunk_text(text, count_words, budget=5)
    assert all(n <= 5 for _, n in chunks)
    assert " ".join(c for c, _ in chunks).replace(".", "").split() == \
        "one two three four five six seven eight nine ten".split()
    assert chunks[0] == ("one two three. four five.", 5)


def test_a_sentence_longer_than_the_budget_is_cut_at_words():
    chunks = chunk_text("w1 w2 w3 w4 w5 w6 w7 w8 w9 w10 w11 w12", count_words, budget=5)
    assert [n for _, n in chunks] == [5, 5, 2]


def test_empty_text_gives_no_chunk():
    assert chunk_text("  \n ", count_words, budget=5) == []


def test_single_chunk_text_gets_its_chunk_vector():
    model = FakeModel()
    vectors, n_chunks = embed_texts(model, ["a x y"])
    assert n_chunks == [1]
    np.testing.assert_allclose(vectors[0], [1.0, 0.0])


def test_chunks_are_pooled_by_token_weight_then_normalized():
    model = FakeModel()
    # chunk 1: "a x y z w" (5 tokens, vector a); chunk 2: "b x" (2 tokens, vector b)
    vectors, n_chunks = embed_texts(model, ["a x y z w. b x."])
    assert n_chunks == [2]
    expected = np.array([5.0, 2.0]) / np.linalg.norm([5.0, 2.0])
    np.testing.assert_allclose(vectors[0], expected, rtol=1e-6)
    assert np.isclose(np.linalg.norm(vectors[0]), 1.0)


def test_all_texts_are_encoded_in_one_call_and_kept_apart():
    model = FakeModel()
    vectors, n_chunks = embed_texts(model, ["a x", "b y", "a z. b w w w w"])
    assert len(model.calls) == 1
    assert n_chunks == [1, 1, 2]
    np.testing.assert_allclose(vectors[1], [0.0, 1.0])


def test_empty_text_is_refused():
    with pytest.raises(ValueError):
        embed_texts(FakeModel(), ["a x", "   "])


def test_model_aliases():
    assert resolve_model("main").endswith("paraphrase-multilingual-MiniLM-L12-v2")
    assert resolve_model("baseline").endswith("all-MiniLM-L6-v2")
    assert resolve_model("some/other-model") == "some/other-model"


def test_to_pgvector_format():
    assert to_pgvector(np.array([0.5, -0.25])) == "[0.500000,-0.250000]"


def test_offer_fields_and_full_text():
    fields = offer_field_texts("  Développeur   Java ", "Mission :\n\n  Coder.  \n",
                               ["Java", " Spring Boot "], ["Docker"])
    assert list(fields) == ["full", "title", "skills", "description"]
    assert fields["title"] == "Développeur Java"
    assert fields["skills"] == "Java, Spring Boot, Docker"
    assert fields["description"] == "Mission :\nCoder."
    assert fields["full"] == "Développeur Java\nJava, Spring Boot, Docker\nMission :\nCoder."


def test_offer_without_skills_has_no_skills_field():
    fields = offer_field_texts("Caissier", "Poste en magasin.", [], None)
    assert "skills" not in fields
    assert fields["full"] == "Caissier\nPoste en magasin."
    assert skills_text(None, None) == ""


# ---------------------------------------------------------------- instruction prefixes
class RecordingModel(FakeModel):
    """Like FakeModel, but every chunk gets the same vector, so any text can be encoded."""

    def encode(self, texts, **kwargs):
        self.calls.append(list(texts))
        return np.ones((len(texts), 2), dtype=np.float32)


def test_only_e5_has_prefixes():
    from ml.embeddings import model_alias, prefix_for
    assert prefix_for("e5", "query") == "query: "
    assert prefix_for("intfloat/multilingual-e5-base", "passage") == "passage: "
    assert prefix_for("e5", "symmetric") == "query: "          # skill vs skill
    for alias in ("main", "baseline", "mpnet"):
        assert all(prefix_for(alias, r) == "" for r in ("query", "passage", "symmetric"))
    assert model_alias(resolve_model("mpnet")) == "mpnet"
    assert model_alias("some/other-model") == "some/other-model"
    with pytest.raises(ValueError):
        prefix_for("e5", "document")


def test_prefix_is_on_every_chunk_and_taken_from_the_budget():
    text = "w1 w2 w3 w4 w5"                       # exactly the budget of 5 tokens
    plain = RecordingModel()
    _, n = embed_texts(plain, [text])
    assert n == [1]
    model = RecordingModel()
    _, n = embed_texts(model, [text], prefix="query: ")   # 1 token: 4 left for text
    assert n == [2]
    assert all(t.startswith("query: ") for t in model.calls[0])
    assert all(len(t.split()) <= 5 for t in model.calls[0])


def test_a_prefix_longer_than_the_input_is_refused():
    with pytest.raises(ValueError):
        embed_texts(RecordingModel(), ["w1"], prefix="a b c d e")


def test_an_uncalibrated_model_has_no_skill_threshold():
    from ml.skills import threshold_for
    assert threshold_for(resolve_model("main")) == 0.60
    assert threshold_for(resolve_model("e5")) == 0.897
    with pytest.raises(ValueError, match="calibrate"):
        threshold_for("some/uncalibrated-model")
