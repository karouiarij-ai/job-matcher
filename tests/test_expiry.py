"""Expiry rules of the catalogue refresh (processing/expiry.py)."""
from datetime import date

from processing.expiry import (LEFT_SITEMAP, VALID_THROUGH_PASSED, OfferState, parse_date,
                               plan_expiry, sitemap_is_trusted)

TODAY = date(2026, 10, 22)


def state(i, active=True, vt=None, sid=None):
    return OfferState(id=i, source_id=sid or str(i), is_active=active, valid_through=vt)


def test_offer_missing_from_the_sitemap_expires():
    offers = [state(1), state(2), state(3)]
    plan = plan_expiry(offers, {"1", "2"}, TODAY)
    assert plan.expire == {3: LEFT_SITEMAP}
    assert plan.seen == [1, 2]


def test_passed_closing_date_expires_even_when_still_listed():
    offers = [state(1, vt=date(2026, 10, 21)), state(2, vt=TODAY)]   # the closing day itself is open
    plan = plan_expiry(offers, {"1", "2"}, TODAY)
    assert plan.expire == {1: VALID_THROUGH_PASSED}


def test_truncated_sitemap_is_not_trusted():
    offers = [state(i) for i in range(1, 11)]
    plan = plan_expiry(offers, {"1", "2", "3"}, TODAY)        # 3 of 10 active offers listed
    assert not plan.sitemap_trusted
    assert plan.expire == {} and plan.seen == []


def test_unreadable_sitemap_uses_closing_dates_only():
    offers = [state(1, vt=date(2026, 10, 1)), state(2)]
    plan = plan_expiry(offers, None, TODAY)
    assert plan.expire == {1: VALID_THROUGH_PASSED}


def test_offer_listed_again_is_reactivated_unless_closed():
    offers = [state(1), state(2, active=False), state(3, active=False, vt=date(2026, 10, 1))]
    plan = plan_expiry(offers, {"1", "2", "3"}, TODAY)
    assert plan.reactivate == [2]
    assert plan.expire == {}


def test_counts_and_trust_rule():
    plan = plan_expiry([state(1), state(2, vt=date(2026, 1, 1))], {"2"}, TODAY)
    c = plan.counts()
    assert c["expired"] == 2 and c["expired_left_sitemap"] == 1 and c["expired_valid_through"] == 1
    assert sitemap_is_trusted({"a"}, active=0)
    assert not sitemap_is_trusted(set(), active=0)
    assert sitemap_is_trusted({"a", "b"}, active=4)           # exactly half


def test_parse_date():
    assert parse_date("2026-11-30T23:59:00+01:00") == date(2026, 11, 30)
    assert parse_date(None) is None and parse_date("bientôt") is None
