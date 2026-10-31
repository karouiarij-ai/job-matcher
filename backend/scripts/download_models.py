"""Download the sentence-transformer models into the Hugging Face cache.

The API and the daily refresh load their models with HF_HUB_OFFLINE=1, so a
request never waits for a download and nothing is fetched at run time. In
Docker Compose this script runs once, as the `models` service, and fills the
shared `hf_models` volume; it is quick when the models are already there.

Usage (from the backend folder):
    python -m scripts.download_models                 # the four models
    python -m scripts.download_models main baseline   # only these aliases
"""
from __future__ import annotations

import argparse
import os
import time

from ml.embeddings import MODELS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("aliases", nargs="*", help=f"model aliases among {', '.join(MODELS)} (default: all)")
    args = parser.parse_args()
    unknown = [a for a in args.aliases if a not in MODELS]
    if unknown:
        parser.error(f"unknown alias: {', '.join(unknown)}")

    os.environ["HF_HUB_OFFLINE"] = "0"          # this script is the one place that downloads
    from sentence_transformers import SentenceTransformer

    for alias in args.aliases or list(MODELS):
        name = MODELS[alias]
        t0 = time.perf_counter()
        model = SentenceTransformer(name, device="cpu")
        dim = model.get_sentence_embedding_dimension()
        print(f"{alias:9} {name}  dim {dim}  {time.perf_counter() - t0:.1f}s", flush=True)
        del model


if __name__ == "__main__":
    main()
