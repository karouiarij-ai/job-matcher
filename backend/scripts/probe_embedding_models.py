"""Probe the four embedding models: input limit, cross-lingual similarity,
token length of the real offers, and encoding speed on CPU.

Usage (from the project root, with nothing else running):
    python backend/scripts/probe_embedding_models.py
"""
import json
import math
import statistics
import time
from pathlib import Path

from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[2]
OFFERS = ROOT / "data" / "offers" / "offers_clean.jsonl"

MODELS = [
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",   # main candidate
    "sentence-transformers/all-MiniLM-L6-v2",                        # baseline
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
    "intfloat/multilingual-e5-base",
]

FR = "Développeur backend Java Spring Boot, conception d'API REST"
EN = "Backend Java developer (Spring Boot), REST API design"
OTHER_FR = "Comptable confirmé, maîtrise de Sage et des déclarations fiscales"
OTHER_EN = "Experienced accountant, skilled in Sage and tax filings"

SPEED_SAMPLE = 128   # offers encoded to estimate the time per 1,000 offers


def load_offer_texts() -> list[str]:
    texts = []
    with OFFERS.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            offer = json.loads(line)
            if offer.get("is_duplicate") or not (offer.get("description") or "").strip():
                continue
            texts.append(f"{offer.get('title') or ''}\n{offer['description']}")
    return texts


def main() -> None:
    texts = load_offer_texts()
    print(f"{len(texts)} offers (duplicates excluded)\n")

    for name in MODELS:
        t0 = time.perf_counter()
        model = SentenceTransformer(name, device="cpu")
        load_s = time.perf_counter() - t0
        # e5 expects a prefix; "query: " on both sides is its recommended form for
        # symmetric similarity. The retrieval setup (query/passage) is tested later.
        prefix = "query: " if "e5" in name else ""
        limit = model.max_seq_length

        print(f"== {name}")
        print(f"   dim={model.get_sentence_embedding_dimension()}  "
              f"max_seq_length={limit} tokens  load={load_s:.1f}s")

        fr, en, o_fr, o_en = model.encode(
            [prefix + s for s in (FR, EN, OTHER_FR, OTHER_EN)], normalize_embeddings=True)
        print(f"   same job FR/EN        : {fr @ en:.3f}")
        print(f"   other job, same lang  : {fr @ o_fr:.3f}")
        print(f"   other job, FR vs EN   : {fr @ o_en:.3f}   "
              f"(margin FR/EN same job minus this: {fr @ en - fr @ o_en:+.3f})")

        ids = model.tokenizer([prefix + t for t in texts], add_special_tokens=True,
                              truncation=False, verbose=False)["input_ids"]
        lengths = sorted(len(i) for i in ids)
        over = sum(n > limit for n in lengths) / len(lengths)
        chunks = sum(math.ceil(n / limit) for n in lengths)
        print(f"   offer length in tokens: median {statistics.median(lengths):.0f}, "
              f"p90 {lengths[int(0.9 * len(lengths))]}, max {lengths[-1]}")
        print(f"   offers longer than the limit: {over:.0%}   "
              f"chunks needed for the catalog: {chunks} "
              f"({chunks / len(lengths):.1f} per offer)")

        batch = [prefix + t for t in texts[:SPEED_SAMPLE]]
        t0 = time.perf_counter()
        model.encode(batch, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
        per_1000 = (time.perf_counter() - t0) / len(batch) * 1000
        print(f"   speed: ~{per_1000:.0f} s per 1,000 offers (one chunk each)\n")


if __name__ == "__main__":
    main()