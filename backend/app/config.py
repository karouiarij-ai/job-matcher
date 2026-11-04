from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str

    # Session cookie (app/accounts.py). Secure makes the browser send it over
    # HTTPS only: keep it off for http://localhost during development, and
    # turn it on (COOKIE_SECURE=true) wherever the app is served over HTTPS.
    cookie_secure: bool = False

    # Ranking configuration of the candidate interface. Candidates cannot
    # change it: the /candidates routes always rank with these values, and
    # only the admin lab can try other models and fusion methods.
    #
    # v1.1 (iteration 2): the hybrid ranking (ml/hybrid.py), late fusion with
    # the skill lists compared by cosine, the experience and education
    # penalties, and the TF-IDF similarity as a fourth field on per-CV
    # normalized scores, with weight rec_hybrid_lambda, on the multilingual
    # MiniLM: NDCG@10 0.523 against 0.471 for v1.0's late fusion on the
    # extended ground truth (+0.052, significant after Holm correction). The
    # cards keep v1.0's absolute score; the hybrid score only orders them.
    # v1.0 was rec_fusion = "late" (rec_skills and rec_rules as below).
    # Matched and missing skills are shown on every card, computed after the
    # ranking (app/ranking.py, attach_explanations).
    rec_model: str = "main"
    rec_fusion: Literal["early", "late", "hybrid"] = "hybrid"
    rec_skills: Literal["cosine", "coverage"] = "cosine"
    rec_rules: bool = True
    rec_hybrid_lambda: float = 0.1

    # Frozen ground truth of the test collection. The admin lab reads it to
    # show the annotators' labels and the evaluation metrics; when the file
    # is missing the lab works without them. Iteration 2's (round 3 included)
    # when it exists, iteration 1's otherwise.
    qrels_file: Path = (ROOT / "data" / "annotation" / "qrels_it2.json"
                        if (ROOT / "data" / "annotation" / "qrels_it2.json").exists()
                        else ROOT / "data" / "annotation" / "qrels.json")

    # Daily refresh of the catalogue (scripts/scheduler.py). The time is in
    # the source's time zone; offers are published during the working day, so
    # any fixed daily time collects them. refresh_models are the embedding
    # models kept up to date: all of them, so the admin lab can compare
    # models on the new offers too.
    refresh_hour: int = 12
    refresh_minute: int = 30
    refresh_timezone: str = "Africa/Tunis"
    refresh_models: list[str] = ["main", "baseline", "mpnet", "e5"]


settings = Settings()
