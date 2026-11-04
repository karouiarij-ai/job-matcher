"""Convert a ranked Recommendation into its API form, with its explanation.

The ranking code (ml/) keeps rich internal objects: FieldScore, SkillMatch,
RuleMatch. This module turns them into the response schemas the front end
relies on (app/schemas.py), so a match card can show why an offer was
recommended:

- breakdown: each late-fusion field's similarity, weight and contribution;
- skills: the offer's matched and missing skills, required and nice-to-have,
  and how each matched skill was found (skill list, CV text, close skill);
- requirements: the candidate's years and degree level against the offer's,
  each rule's fit, and the share of the score it removed (0 when the rules
  only explain and do not change the score, as with early fusion);
- details: facts about the job itself (sector, work mode, salary, dates,
  required languages, description), read by app.offer_details.
"""
from __future__ import annotations

import math

from app.schemas import (EducationRuleOut, ExperienceRuleOut, FieldScoreOut, OfferDetailsOut,
                         RecommendationOut, RequirementsOut, SkillOut, SkillsOut)
from ml.late_fusion import FIELDS
from ml.recommend import Recommendation
from ml.rules import EDUCATION_LEVELS, RuleMatch
from ml.skills import SkillHit, SkillMatch


def skill_out(hit: SkillHit) -> SkillOut:
    return SkillOut(skill=hit.skill, via=hit.via, cv_skill=hit.cv_skill)


def skills_out(match: SkillMatch) -> SkillsOut:
    return SkillsOut(coverage=match.coverage,
                     matched=[skill_out(h) for h in match.matched],
                     missing=[skill_out(h) for h in match.missing],
                     matched_nice=[skill_out(h) for h in match.matched_nice],
                     missing_nice=[skill_out(h) for h in match.missing_nice])


def requirements_out(rules: RuleMatch, penalties: dict[str, float]) -> RequirementsOut:
    """Both rules of one offer; `penalties` are those applied to the score ({} if none)."""
    losses = rules.losses(penalties)
    experience = education = None
    if rules.experience is not None:
        hi = rules.required_years.hi
        experience = ExperienceRuleOut(candidate_years=rules.years, min_years=rules.required_years.lo,
                                       max_years=None if math.isinf(hi) else hi,
                                       fit=rules.experience, penalty=losses.get("experience", 0.0))
    if rules.education is not None:
        education = EducationRuleOut(candidate_level=EDUCATION_LEVELS[rules.level],
                                     required_level=EDUCATION_LEVELS[rules.required_level],
                                     fit=rules.education, penalty=losses.get("education", 0.0))
    return RequirementsOut(experience=experience, education=education)


def recommendation_out(rec: Recommendation, penalties: dict[str, float] | None = None,
                       details: OfferDetailsOut | None = None) -> RecommendationOut:
    """API form of one recommendation; `penalties` are those applied to its score,
    `details` the facts about the job read by app.offer_details (None to leave them out)."""
    breakdown = None
    if rec.breakdown is not None:
        # Fixed order (skills, description, title), whatever order the rows came in.
        breakdown = [FieldScoreOut(field=f, similarity=fs.similarity, weight=fs.weight,
                                   contribution=fs.contribution)
                     for f in FIELDS if (fs := rec.breakdown.get(f)) is not None]
    return RecommendationOut(
        offer_id=rec.offer_id, title=rec.title, company=rec.company, city=rec.city,
        contract_type=rec.contract_type, language=rec.language, url=rec.url,
        score=rec.score, base_score=rec.base_score, breakdown=breakdown,
        rank_score=rec.rank_score, keyword_score=rec.keyword_score,
        skills=skills_out(rec.skills) if rec.skills is not None else None,
        requirements=requirements_out(rec.rules, penalties or {}) if rec.rules is not None else None,
        details=details,
    )
