"""WEB-14: an earlier date with no view.

The person picks "Choose dates" with an earlier pair and asks: "No view exists for that date."
and, because they may build one, "Build one (takes minutes)". Asking costs nothing.

Confirming builds a view on request, which uses one of the person's three builds a day
(caps.requested_builds_per_person_per_day). That half runs only at the gate (E2E_GATE=true), as
E2E_BUILD_USER (default rob.risk): progress lines, then an answer with the earlier time pair in
words, and no source left out (the risk agent reads only products that record when their rows
became known).

The date: the first month end of 2026 (June first, as in the L1 case) for which no view exists yet. A view built on request lives
24 hours (caps.requested_build_ttl_hours), so a date built by an earlier run is skipped.
"""

import calendar
import re

import pytest

CONTEXT = "Mandate M-EU-001 (EU)"
QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
DATES = [f"2026-{m:02d}-{calendar.monthrange(2026, m)[1]:02d}" for m in (6, 7, 8, 9, 5, 4, 3)]


def words(day: str) -> str:
    y, m, d = (int(x) for x in day.split("-"))
    return f"{d} {calendar.month_abbr[m]} {y}"


def ask_for_a_date_without_a_view(portal):
    """Asks for each date in turn until one has no view. Returns (date, outcome)."""
    for day in DATES:
        portal.pick_context(CONTEXT)
        outcome = portal.ask(QUESTION, dates=(day, day), context_label=CONTEXT)
        if not outcome.answered and outcome.code == "no_build_for_time_pair":
            return day, outcome
        # answered: a view of that date exists already; time_pair_not_allowed: outside the data
        assert outcome.answered or outcome.code == "time_pair_not_allowed", f"{day}: {outcome}"
    pytest.fail(f"every date of {DATES} already has a view")


@pytest.mark.web("WEB-14")
def test_web_14_no_view_for_an_earlier_date_offers_to_build_one(signed_in):
    portal = signed_in("rob.risk", "eu").portal
    day, outcome = ask_for_a_date_without_a_view(portal)
    assert outcome.sentence == "No view exists for that date.", outcome.sentence
    page = portal.page
    assert page.get_by_role("button", name="Build one (takes minutes)").count() == 1
    assert page.locator(".answer-text").count() == 0
    assert words(day) in (page.locator(".conversation-header").text_content() or ""), "the header names the date pair"


@pytest.mark.gate
@pytest.mark.web("WEB-14")
def test_web_14_build_one_then_the_earlier_answer(signed_in, settings):
    portal = signed_in(settings.e2e_build_user, "eu").portal
    day, _ = ask_for_a_date_without_a_view(portal)
    page = portal.page
    first = page.url
    page.get_by_role("button", name="Build one (takes minutes)").click()
    page.wait_for_url(lambda url: re.search(r"/c/cnv_[0-9a-f]{32}$", url) is not None and url != first)
    page.get_by_text(re.compile(r"^Building a view for that date: .+\. This takes minutes\.$")).first.wait_for()
    outcome = portal.wait_for_turn(timeout_ms=1_200_000)
    assert outcome.answered, str(outcome)
    assert portal.page.locator(".answer-text").count() == 1
    time_tab = portal.tab("Time").text_content()
    assert f"True as of {words(day)}, as known on {words(day)}" in time_tab, time_tab
    withheld = portal.tab("Withheld").text_content() or ""
    # A requested build leaves out the products that do not record when their rows became known
    # (records_availability false: internal.engagements, market.ticks; projection-builder.md, 4).
    # The risk agent reads neither, so its build leaves nothing out and the sentence is absent
    # (build_on_request_check.py says the same: sources_left_out [] for risk). The sentence itself
    # is checked by portal/web answer.test.tsx.
    # The question is the risk agent's (CONTEXT, QUESTION), so the build is always a risk build.
    assert "is not part of this view: it does not record when its data became known" not in withheld, withheld
