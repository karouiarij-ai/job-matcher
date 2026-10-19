from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str

    # Admin lab (/admin routes): requests must send this value in the
    # X-Admin-Token header. Left empty, the admin routes are disabled (503).
    admin_token: str | None = None

    # Ranking configuration of the candidate interface. Candidates cannot
    # change it: the /candidates routes always rank with these values, and
    # only the admin lab can try other models and fusion methods. They are
    # the configuration chosen in the evaluation: late fusion with the skill
    # lists compared by cosine, the experience and education penalties, and
    # the hand-set weights, on the multilingual MiniLM (NDCG@10 0.482, the
    # best method on the main model; skill coverage scored 0.387). Matched
    # and missing skills are still shown on every card, computed after the
    # ranking (app/ranking.py, attach_explanations).
    rec_model: str = "main"
    rec_fusion: Literal["early", "late"] = "late"
    rec_skills: Literal["cosine", "coverage"] = "cosine"
    rec_rules: bool = True

    # Frozen ground truth of the test collection. The admin lab reads it to
    # show the annotators' labels and the evaluation metrics; when the file
    # is missing the lab works without them.
    qrels_file: Path = ROOT / "data" / "annotation" / "qrels.json"


settings = Settings()
