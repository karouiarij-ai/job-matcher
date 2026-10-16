"""Skill-level matching: which skills of an offer does the candidate have?

For every skill an offer asks for, the candidate is checked in this order:

1. list    the CV's skill list contains the same skill (same normalized key);
2. text    the skill is mentioned word for word in the CV's title, summary
           or experience (normalized text, whole words only);
3. vector  the closest skill of the CV's list, by cosine similarity of the
           skill embeddings (scripts/embed_skills.py), is above the threshold.

The skill is *matched* by the first rule that applies, *missing* otherwise.
Rule 2 exists because many CVs list only tools in their skills section
(Excel, SAGE) while the domain itself (comptabilité, fiscalité) appears in
the experience. An exact mention is evidence; a fuzzy match of a skill
against whole sentences would match anything related, so rule 2 is lexical.
Keys shorter than 3 characters ("c#", "r") are not searched in the text:
they occur by accident in ordinary words and abbreviations.

Coverage, the skills component of late fusion, is a weighted and smoothed
share of the offer's skills that the candidate has:

    coverage = (sum of weights of matched skills + 1) / (sum of all weights + 2)

- Weights: each skill weighs its inverse document frequency across the offer
  catalogue, scaled so that an average skill occurrence weighs 1. Generic
  skills found in hundreds of offers (communication, équipe) weigh little;
  specific ones (Sage, IFRS) weigh a lot. Nice-to-have skills count half.
- Smoothing (Laplace's rule of succession, i.e. a prior of 0.5 worth two
  average skills): one matched skill out of one gives 0.67, not 1.0, and an
  offer without any skill gets a neutral 0.5. Small denominators are weak
  evidence, and the score should say so.

Why coverage rather than one cosine between two skill lists:
- It is asymmetric, like a recruiter's question: does the candidate have
  what the job asks for? Extra skills on the CV are not penalized.
- A long CV list (median 21 skills) is not averaged into a generic vector.
- The matched and missing skills shown on each card are the exact reason
  for the score, so the explanation is faithful to the ranking.

The vector threshold depends on the model, because their similarity scales
differ. It is calibrated on hand-written pairs of equivalent and of related
but different skills (ml/skill_pairs.py, scripts/calibrate_skill_threshold.py),
never on the labeled test set.
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field

import numpy as np

# Calibrated thresholds, per model (scripts/calibrate_skill_threshold.py, on the
# 42 equivalent and 42 different pairs of ml/skill_pairs.py):
#   main      0.599  balanced accuracy 0.869 (equivalent kept 90%, different rejected 83%)
#   baseline  0.571  balanced accuracy 0.714 (equivalent kept 52%, different rejected 90%)
#   mpnet     0.702  balanced accuracy 0.893 (equivalent kept 83%, different rejected 95%)
#   e5        0.897  balanced accuracy 0.845 (equivalent kept 83%, different rejected 86%)
# The baseline misses almost every French/English translation, as expected from
# an English model. Rounded to two decimals, except e5: its scale is so
# compressed (different pairs: median 0.850, equivalent pairs: median 0.922)
# that its best interval, centred on 0.897 and starting above 0.895, ends
# before 0.90. A model without a calibrated value is refused rather than
# given another model's threshold: similarity scales differ too much
# (multilingual-e5-base gives about 0.8 to unrelated texts, so a threshold
# of 0.60 would match nearly every skill).
THRESHOLDS: dict[str, float] = {
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": 0.60,
    "sentence-transformers/all-MiniLM-L6-v2": 0.57,
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2": 0.70,
    "intfloat/multilingual-e5-base": 0.897,
}

NICE_TO_HAVE_WEIGHT = 0.5
PRIOR_MATCHED, PRIOR_TOTAL = 1.0, 2.0      # smoothing: prior of 0.5 worth two average skills
MIN_TEXT_KEY_LENGTH = 3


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


def threshold_for(model: str) -> float:
    """Calibrated skill-matching threshold of a model; an uncalibrated model is an error."""
    if model not in THRESHOLDS:
        raise ValueError(f"no calibrated skill threshold for {model}: run "
                         "`python -m scripts.calibrate_skill_threshold --models <alias>` "
                         "and add the value to THRESHOLDS in ml/skills.py")
    return THRESHOLDS[model]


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


def distinct_skills(raw_skills) -> dict[str, str]:
    """{key: first clean spelling} for every non-empty skill."""
    out: dict[str, str] = {}
    for s in raw_skills:
        key = skill_key(s)
        if key and key not in out:
            out[key] = clean_skill(s)
    return out


def load_skill_vectors(conn, model: str) -> SkillVectors:
    """All skill embeddings of one model."""
    keys, rows = [], []
    for key, vec in conn.execute("SELECT skill_key, embedding::text FROM skill_embeddings "
                                 "WHERE model = %s ORDER BY skill_key", (model,)):
        keys.append(key)
        rows.append(parse_vector(vec))
    dim = len(rows[0]) if rows else 0
    return SkillVectors(keys, np.vstack(rows) if rows else np.zeros((0, dim), np.float32))


class SkillWeights:
    """IDF weight of each skill across the offer catalogue.

    idf = ln((N + 1) / (df + 1)) + 1, as in scikit-learn's smoothed IDF, where
    N is the number of offers and df the number of offers listing the skill.
    Weights are divided by the mean IDF over all skill occurrences, so an
    average skill of an average offer weighs 1. A skill never seen in the
    catalogue gets the weight of the rarest skills (df = 0).
    """

    def __init__(self, offer_skill_lists):
        n_offers, df = 0, {}
        for skills in offer_skill_lists:
            n_offers += 1
            for key in {skill_key(s) for s in skills or []} - {""}:
                df[key] = df.get(key, 0) + 1
        self.n_offers = n_offers
        idf = {k: math.log((n_offers + 1) / (d + 1)) + 1 for k, d in df.items()}
        occurrences = sum(df.values())
        self.scale = (sum(idf[k] * df[k] for k in df) / occurrences) if occurrences else 1.0
        self.weights = {k: v / self.scale for k, v in idf.items()}
        self.unseen = (math.log(n_offers + 1) + 1) / self.scale

    def __call__(self, skill) -> float:
        return self.weights.get(skill_key(skill), self.unseen)


@dataclass
class SkillHit:
    """One skill of an offer and how the candidate covers it."""
    skill: str                    # the offer's skill, as written in the offer
    required: bool                # False: nice-to-have
    weight: float                 # IDF weight, halved for nice-to-have skills
    via: str | None = None        # 'list', 'text', 'vector', or None when missing
    cv_skill: str | None = None   # the CV skill that matched ('list' and 'vector')
    similarity: float = 0.0       # 1.0 for 'list' and 'text', the cosine for 'vector'

    @property
    def matched(self) -> bool:
        return self.via is not None


@dataclass
class SkillMatch:
    """How the CV covers one offer's skills."""
    hits: list[SkillHit]

    def _select(self, required: bool, matched: bool) -> list[SkillHit]:
        return [h for h in self.hits if h.required == required and h.matched == matched]

    @property
    def matched(self) -> list[SkillHit]:
        return self._select(True, True)

    @property
    def missing(self) -> list[SkillHit]:
        return self._select(True, False)

    @property
    def matched_nice(self) -> list[SkillHit]:
        return self._select(False, True)

    @property
    def missing_nice(self) -> list[SkillHit]:
        return self._select(False, False)

    @property
    def coverage(self) -> float:
        """Smoothed, weighted share of the offer's skills the CV covers (0.5 if none)."""
        total = sum(h.weight for h in self.hits)
        got = sum(h.weight for h in self.hits if h.matched)
        return (got + PRIOR_MATCHED) / (total + PRIOR_TOTAL)


def normalize_text(text) -> str:
    """CV text normalized like skill keys, with punctuation turned into spaces.

    '+', '#' and '.' are kept inside words so that 'c++', 'c#' and 'node.js'
    can still be found.
    """
    key = skill_key(text)
    return " ".join(re.sub(r"[^\w+#.]+", " ", key).split())


class CandidateSkills:
    """A candidate's skills and CV text, ready to be matched against any offer."""

    def __init__(self, cv_skills, vectors: SkillVectors, threshold: float,
                 text: str = "", weights: SkillWeights | None = None):
        self.skills = unique_skills(cv_skills)
        self.keys = [skill_key(s) for s in self.skills]
        self.by_key = dict(zip(self.keys, self.skills))
        self.vectors = vectors
        self.threshold = threshold
        self.text = f" {normalize_text(text)} "
        self.weights = weights
        self._embedded = [k for k in self.keys if k in vectors]
        self._matrix = vectors.vectors(self._embedded) if self._embedded else None
        self._cache: dict[str, tuple[str | None, str | None, float]] = {}

    def mentions(self, key: str) -> bool:
        """True if the normalized key appears as whole words in the CV text."""
        if len(key) < MIN_TEXT_KEY_LENGTH:
            return False
        needle = normalize_text(key)
        return bool(needle) and re.search(rf"(?<![\w+#]){re.escape(needle)}(?![\w+#])",
                                          self.text) is not None

    def find(self, offer_skill: str) -> tuple[str | None, str | None, float]:
        """(via, cv_skill, similarity) for an offer skill; via is None if missing."""
        key = skill_key(offer_skill)
        if key in self._cache:
            return self._cache[key]
        if key in self.by_key:
            result = ("list", self.by_key[key], 1.0)
        elif self.mentions(key):
            result = ("text", None, 1.0)
        elif self._matrix is not None and key in self.vectors:
            sims = self._matrix @ self.vectors.vectors([key])[0]
            best = int(np.argmax(sims))
            sim = float(sims[best])
            cv_skill = self.by_key[self._embedded[best]]
            result = ("vector" if sim >= self.threshold else None, cv_skill, sim)
        else:
            result = (None, None, 0.0)
        self._cache[key] = result
        return result

    def match(self, required, nice_to_have) -> SkillMatch:
        """Matched and missing skills of one offer.

        A skill listed as both required and nice-to-have counts as required.
        """
        req = unique_skills(required)
        req_keys = {skill_key(s) for s in req}
        nice = [s for s in unique_skills(nice_to_have) if skill_key(s) not in req_keys]
        hits = []
        for skills, is_required in ((req, True), (nice, False)):
            for s in skills:
                weight = (self.weights(s) if self.weights else 1.0) * \
                    (1.0 if is_required else NICE_TO_HAVE_WEIGHT)
                via, cv_skill, sim = self.find(s)
                hits.append(SkillHit(s, is_required, weight, via,
                                     cv_skill if via else None, sim if via else 0.0))
        return SkillMatch(hits)
