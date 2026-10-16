"""Sentence embeddings for texts longer than the model's input limit.

A sentence-transformer reads at most `max_seq_length` tokens (128 for the
main multilingual model) and silently drops the rest. To embed a full CV
or job description, each text is:

1. split into sentences (punctuation, line breaks, bullet points);
2. packed greedily into chunks that fit the model's token budget, using the
   model's own tokenizer to count tokens;
3. embedded chunk by chunk (each chunk vector is L2-normalized);
4. pooled with a mean weighted by each chunk's token count, so a short
   leftover chunk does not weigh as much as a full one;
5. L2-normalized again, so that cosine similarity equals a dot product.

Instruction prefixes: the E5 models were trained with a prefix telling the
model which side of a search a text is on ("query: " for what is searched
for, "passage: " for what is searched in), and their authors report lower
quality without it. Here the CV is the query and the offer the passage; for
symmetric tasks (a skill compared with a skill) E5 recommends "query: " on
both sides. The other models were trained without prefixes and get none.
The prefix is added to every chunk, and its tokens are taken from the chunk
budget, so that no chunk is truncated by the model.
"""
import re
from typing import Callable

import numpy as np

MODELS = {
    "main": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    "baseline": "sentence-transformers/all-MiniLM-L6-v2",
    "mpnet": "sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
    "e5": "intfloat/multilingual-e5-base",
}

ROLES = ("query", "passage", "symmetric")
PREFIXES = {
    "intfloat/multilingual-e5-base": {"query": "query: ", "passage": "passage: ",
                                      "symmetric": "query: "},
}

# [CLS] and [SEP] (or <s> and </s>) take two positions of the input.
SPECIAL_TOKENS = 2

_SENTENCE_BREAK = re.compile(r"(?<=[.!?;])\s+|\n+")
_BULLET = re.compile(r"^[\s\-•*·▪►➢✓–]+")


def resolve_model(name: str) -> str:
    """Accept an alias ('main', 'baseline') or a full model name."""
    return MODELS.get(name, name)


def model_alias(model_name: str) -> str:
    """Short name of a model ('main', 'e5'...), or the full name if it has none."""
    return next((a for a, m in MODELS.items() if m == model_name), model_name)


def prefix_for(model_name: str, role: str) -> str:
    """Instruction prefix of a model for a role: 'query' (CV), 'passage' (offer), 'symmetric'."""
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}, got {role!r}")
    return PREFIXES.get(resolve_model(model_name), {}).get(role, "")


def split_sentences(text: str) -> list[str]:
    sentences = []
    for part in _SENTENCE_BREAK.split(text or ""):
        part = _BULLET.sub("", part).strip()
        if part:
            sentences.append(" ".join(part.split()))
    return sentences


def _split_long(sentence: str, count_tokens: Callable[[str], int],
                budget: int) -> list[tuple[str, int]]:
    """Cut a sentence longer than the budget at word boundaries."""
    pieces: list[tuple[str, int]] = []
    words: list[str] = []
    total = 0
    for word in sentence.split():
        n = count_tokens(word)
        if words and total + n > budget:
            pieces.append((" ".join(words), total))
            words, total = [], 0
        words.append(word)
        total += n
    if words:
        pieces.append((" ".join(words), total))
    return pieces


def chunk_text(text: str, count_tokens: Callable[[str], int],
               budget: int) -> list[tuple[str, int]]:
    """Pack whole sentences into chunks of at most `budget` tokens.

    Returns a list of (chunk text, token count).
    """
    chunks: list[tuple[str, int]] = []
    current: list[str] = []
    length = 0
    for sentence in split_sentences(text):
        n = count_tokens(sentence)
        pieces = [(sentence, n)] if n <= budget else _split_long(sentence, count_tokens, budget)
        for piece, m in pieces:
            if current and length + m > budget:
                chunks.append((" ".join(current), length))
                current, length = [], 0
            current.append(piece)
            length += m
    if current:
        chunks.append((" ".join(current), length))
    return chunks


def embed_texts(model, texts: list[str], batch_size: int = 32,
                prefix: str = "") -> tuple[np.ndarray, list[int]]:
    """Embed each text as the weighted mean of its chunk embeddings.

    `model` is a SentenceTransformer (anything with `tokenizer`,
    `max_seq_length` and `encode`); `prefix` is the model's instruction
    prefix for this role (prefix_for), prepended to every chunk. Returns
    (vectors of shape (len(texts), dim), L2-normalized; number of chunks per
    text).
    """
    def count_tokens(s: str) -> int:
        return len(model.tokenizer.tokenize(s))

    budget = model.max_seq_length - SPECIAL_TOKENS - (count_tokens(prefix) if prefix else 0)
    if budget < 1:
        raise ValueError("the prefix leaves no room for text in the model's input")

    chunk_texts: list[str] = []
    owners: list[int] = []
    weights: list[int] = []
    for i, text in enumerate(texts):
        chunks = chunk_text(text, count_tokens, budget)
        if not chunks:
            raise ValueError(f"text {i} is empty: nothing to embed")
        for chunk, n in chunks:
            chunk_texts.append(chunk)
            owners.append(i)
            weights.append(max(n, 1))

    vectors = model.encode([prefix + c for c in chunk_texts], batch_size=batch_size,
                           normalize_embeddings=True, convert_to_numpy=True,
                           show_progress_bar=False)
    vectors = np.asarray(vectors, dtype=np.float32)

    pooled = np.zeros((len(texts), vectors.shape[1]), dtype=np.float32)
    np.add.at(pooled, owners, vectors * np.asarray(weights, dtype=np.float32)[:, None])
    norms = np.linalg.norm(pooled, axis=1, keepdims=True)
    pooled /= np.where(norms == 0, 1.0, norms)

    n_chunks = np.bincount(owners, minlength=len(texts)).tolist()
    return pooled, n_chunks


def to_pgvector(vector) -> str:
    """Format a vector as a pgvector text literal: '[0.1,0.2,...]'."""
    return "[" + ",".join(f"{float(x):.6f}" for x in vector) + "]"
