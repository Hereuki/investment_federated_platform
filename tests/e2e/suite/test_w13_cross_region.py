"""W13 (web.md 11): a question with totals from the other cell. Left out of this build.

gina.global signs in on 8080, picks "Mandate M-EU-001 (EU)" and looks for "Add totals from the
other cell" (entry "Mandate M-US-001 (US)"). Cross-region questions are branch 34, which the owner
left out (EU-only build, docs/design/left-out.md, section 4): the screen sends
`cross_region: null` and offers no switch. The case stays an expected failure with that reason; it
passes when branch 34 is built.
"""

import pytest


@pytest.mark.web("W13")
@pytest.mark.xfail(strict=True, reason="cross-region questions are left out of this build (branch 34, left-out.md section 4)")
def test_w13_totals_from_the_other_cell(signed_in):
    portal = signed_in("gina.global", "eu").portal
    portal.pick_context("Mandate M-EU-001 (EU)")
    switch = portal.page.get_by_role("checkbox", name="Add totals from the other cell")
    assert switch.count() == 1, "the switch for totals from the other cell is offered"
