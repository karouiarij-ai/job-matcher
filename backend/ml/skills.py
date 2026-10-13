"""Skill-level matching: which skills of an offer does the candidate have?

Each skill is embedded on its own (scripts/embed_skills.py). For every skill
an offer asks for, the closest skill of the CV is found by cosine similarity:
above a threshold the offer skill is *matched*, otherwise it is *missing*.

    coverage = (matched required + 0.5 * matched nice-to-have)
               / (required + 0.5 * nice-to-have)

Why coverage rather than one cosine between two skill lists:
- It is asymmetric, like a recruiter's question: does the candidate have
  what the job asks for? Extra skills on the CV are not penalized.
- A long CV list (median 21 skills) is not averaged into a generic vector.
- The matched and missing lists shown on each card are the exact reason
  for the score, so the explanation is faithful to the ranking.

Nice-to-have skills count half: missing one should cost less than missing
a requirement. Identical skills (same normalized key) match with similarity
1 without using the vectors.

The threshold depends on the model, because their similarity scales differ.
It is calibrated on hand-written pairs of equivalent and of related but
different skills (ml/skill_pairs.py, scripts/calibrate_skill_threshold.py),
never on the labeled test set.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

import numpy as np

# Calibrated thresholds, per model (scripts/calibrate_skill_threshold.py, on the
# 42 equivalent and 42 different pairs of ml/skill_pairs.py):
#   main      0.599  balanced accuracy 0.869 (equivalent kept 90%, different rejected 83%)
#   baseline  0.571  balanced accuracy 0.714 (equivalent kept 52%, different rejected 90%)
# The baseline misses almost every French/English translation, as expected from
# an English model. Rounded to two decimals; models without a calibrated value
# use the main model's threshold.
THRESHOLDS: dict[str, float] = {
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": 0.60,
    "sentence-transformers/all-MiniLM-L6-v2": 0.57,
}
DEFAULT_THRESHOLD = 0.60

NICE_TO_HAVE_WEIGHT = 0.5


def skill_key(skill) -> str:
    """Normalized form of a skill: 'Comptabilité ' -> 'comptabilite'."""
    text = unicodedata.normalize("NFKD", str(skill or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    text = " ".join(text.split())
    return text.strip(" .,;:-–•*")


def clean_skill(skill) -> str:
    """Display form of a skill: original spelling, spaces collapsed."""
    return " ".join(str(skill or "").split()).strip(" .,;:-–•*")


def unique_skills(skills) -> list[str]:
    """Clean skills, dropping empty ones and duplicates (same key), in order."""
    seen, out = set(), []
    for s in skills or []:
        text, key = clean_skill(s), skill_key(s)
        if key and key not in seen:
            seen.add(key)
            out.append(text)
    return out


def parse_vector(text: str) -> np.ndarray:
    """pgvector text literal '[0.1,0.2]' -> float32 array."""
    return np.array(text.strip("[]").split(","), dtype=np.float32)


@dataclass
class SkillVectors:
    """Embeddings of skills for one model, looked up by normalized key."""
    keys: list[str]
    matrix: np.ndarray                    # len(keys) x dim, rows L2-normalized
    index: dict[str, int] = field(init=False)

    def __post_init__(self):
        self.index = {k: i for i, k in enumerate(self.keys)}

    def __contains__(self, key: str) -> bool:
        return key in self.index

    def vectors(self, keys: list[str]) -> np.ndarray:
        return self.matrix[[self.index[k] for k in keys]]


def load_skill_vectors(conn, model: str) -> SkillVectors:
    """All skill embeddings of one model."""
    keys, rows = [], []
    for key, vec in conn.execute("SELECT skill_key, embedding::text FROM skill_embeddings "
                                 "WHERE model = %s ORDER BY skill_key", (model,)):
        keys.append(key)
        rows.append(parse_vector(vec))
    dim = len(rows[0]) if rows else 0
    return SkillVectors(keys, np.vstack(rows) if rows else np.zeros((0, dim), np.float32))


@dataclass
class SkillMatch:
    """How the CV covers one offer's skills."""
    matched: list[tuple[str, str, float]]   # (offer skill, closest CV skill, similarity)
    missing: list[str]                      # offer skills without a close CV skill
    matched_nice: list[tuple[str, str, float]]
    missing_nice: list[str]

    @property
    def coverage(self) -> float | None:
        """Weighted share of the offer's skills the CV covers; None if the offer has none."""
        req = len(self.matched) + len(self.missing)
        nice = len(self.matched_nice) + len(self.missing_nice)
        total = req + NICE_TO_HAVE_WEIGHT * nice
        if total == 0:
            return None
        return (len(self.matched) + NICE_TO_HAVE_WEIGHT * len(self.matched_nice)) / total


class CandidateSkills:
    """A candidate's skills, ready to be matched against any offer."""

    def __init__(self, cv_skills, vectors: SkillVectors, threshold: float):
        self.skills = unique_skills(cv_skills)
        self.keys = [skill_key(s) for s in self.skills]
        self.by_key = dict(zip(self.keys, self.skills))
        self.vectors = vectors
        self.threshold = threshold
        embedded = [k for k in self.keys if k in vectors]
        self._embedded = embedded
        self._matrix = vectors.vectors(embedded) if embedded else None
        self._cache: dict[str, tuple[str | None, float]] = {}

    def closest(self, offer_skill: str) -> tuple[str | None, float]:
        """Closest CV skill to an offer skill, and their similarity.

        An identical key gives similarity 1. A skill without an embedding
        (on either side) can only match identically.
        """
        key = skill_key(offer_skill)
        if key in self._cache:
            return self._cache[key]
        if key in self.by_key:
            result = (self.by_key[key], 1.0)
        elif self._matrix is None or key not in self.vectors:
            result = (None, 0.0)
        else:
            sims = self._matrix @ self.vectors.vectors([key])[0]
            best = int(np.argmax(sims))
            result = (self.by_key[self._embedded[best]], float(sims[best]))
        self._cache[key] = result
        return result

    def match(self, required, nice_to_have) -> SkillMatch:
        """Matched and missing skills of one offer.

        A skill listed as both required and nice-to-have counts as required.
        """
        req = unique_skills(required)
        req_keys = {skill_key(s) for s in req}
        nice = [s for s in unique_skills(nice_to_have) if skill_key(s) not in req_keys]
        out = SkillMatch([], [], [], [])
        for skills, matched, missing in ((req, out.matched, out.missing),
                                         (nice, out.matched_nice, out.missing_nice)):
            for s in skills:
                cv_skill, sim = self.closest(s)
                if cv_skill is not None and sim >= self.threshold:
                    matched.append((s, cv_skill, sim))
                else:
                    missing.append(s)
        return out


def threshold_for(model: str) -> float:
    return THRESHOLDS.get(model, DEFAULT_THRESHOLD)
