"""Decide which offers leave (or return to) the active catalogue.

Two independent signals mark an offer as expired:

- left_sitemap: the source no longer lists the offer in its job sitemap. The
  sitemap is the source's own list of open offers, so this is the primary
  signal; it is only trusted when the sitemap looks complete (see
  sitemap_is_trusted), because a truncated or failed download would
  otherwise expire most of the catalogue at once.
- valid_through_passed: the closing date published with the offer
  (schema.org JobPosting.validThrough) is before today.

An expired offer that is listed again with a closing date still to come is
reactivated: a source can extend an offer instead of reposting it.

This module only plans; scripts/expire_offers.py reads the database state
and applies the plan, so the rules can be tested without a database.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

LEFT_SITEMAP = "left_sitemap"
VALID_THROUGH_PASSED = "valid_through_passed"

# The sitemap must list at least this share of the currently active offers
# for "left the sitemap" to be trusted. A normal day changes a few percent of
# the catalogue; losing half of it at once means a broken download.
MIN_SITEMAP_RATIO = 0.5


@dataclass(frozen=True)
class OfferState:
    id: int
    source_id: str | None          # id of the offer at the source (Keejob reference)
    is_active: bool
    valid_through: date | None


@dataclass
class ExpiryPlan:
    expire: dict[int, str] = field(default_factory=dict)   # offer id -> reason
    reactivate: list[int] = field(default_factory=list)
    seen: list[int] = field(default_factory=list)          # listed in the sitemap today
    sitemap_trusted: bool = False
    sitemap_size: int = 0
    active_before: int = 0

    def counts(self) -> dict:
        reasons = list(self.expire.values())
        return {
            "active_before": self.active_before,
            "sitemap_size": self.sitemap_size,
            "sitemap_trusted": self.sitemap_trusted,
            "expired": len(self.expire),
            "expired_left_sitemap": reasons.count(LEFT_SITEMAP),
            "expired_valid_through": reasons.count(VALID_THROUGH_PASSED),
            "reactivated": len(self.reactivate),
            "seen": len(self.seen),
        }


def parse_date(value) -> date | None:
    """'2026-11-30' or '2026-11-30T23:59:00' -> date; anything else -> None."""
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def sitemap_is_trusted(sitemap_ids: set[str] | None, active: int,
                       min_ratio: float = MIN_SITEMAP_RATIO) -> bool:
    """True when the sitemap is complete enough to expire offers missing from it."""
    if not sitemap_ids:
        return False
    return active == 0 or len(sitemap_ids) >= min_ratio * active


def plan_expiry(offers: list[OfferState], sitemap_ids: set[str] | None, today: date,
                min_ratio: float = MIN_SITEMAP_RATIO) -> ExpiryPlan:
    """Plan the changes of is_active for the offers of one source.

    sitemap_ids: ids listed in the source's sitemap today, or None when the
    sitemap could not be read (then only closing dates are used).
    """
    active = sum(o.is_active for o in offers)
    trusted = sitemap_is_trusted(sitemap_ids, active, min_ratio)
    plan = ExpiryPlan(sitemap_trusted=trusted, sitemap_size=len(sitemap_ids or ()),
                      active_before=active)
    for o in offers:
        listed = trusted and o.source_id is not None and o.source_id in sitemap_ids
        closed = o.valid_through is not None and o.valid_through < today
        if listed:
            plan.seen.append(o.id)
        if o.is_active:
            if closed:
                plan.expire[o.id] = VALID_THROUGH_PASSED
            elif trusted and not listed:
                plan.expire[o.id] = LEFT_SITEMAP
        elif listed and not closed:
            plan.reactivate.append(o.id)
    return plan
