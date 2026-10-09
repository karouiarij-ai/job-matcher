"""Embedding models used by the API, loaded once at startup.

Loading a sentence-transformer takes several seconds; doing it in each request
would slow down every CV upload. The models are loaded in the FastAPI lifespan
and shared by all requests, keyed by their full Hugging Face name (the value
stored in the `model` column of the embedding tables).
"""
import logging
import os
import time

from fastapi import Request

from ml.embeddings import MODELS

log = logging.getLogger("uvicorn.error")

API_MODELS = ("main", "baseline")


def load_models(aliases=API_MODELS) -> dict:
    """{full model name: SentenceTransformer} for each alias."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")   # models are in the local cache
    from sentence_transformers import SentenceTransformer

    models = {}
    for alias in aliases:
        name = MODELS[alias]
        t0 = time.perf_counter()
        models[name] = SentenceTransformer(name, device="cpu")
        log.info("model %s loaded in %.1fs", name, time.perf_counter() - t0)
    return models


def get_models(request: Request) -> dict:
    """FastAPI dependency: the models loaded at startup."""
    return request.app.state.models