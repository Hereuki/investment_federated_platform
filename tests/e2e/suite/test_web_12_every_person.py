"""WEB-12: every demo person, in every cell, through the front door.

- Every person who has a working context in a cell signs in on that cell's portal, sees exactly
  their contexts of that cell, picks the first one where their job role's first agent has a view,
  takes one of that agent's suggested questions (choosing one fills the box and does not send),
  sends it and gets an answer with citations, a verified Facts tab and a receipt naming the model
  of that cell. The conversation's title names the agent. (Stub model in the suite; the local
  model in the final run.)
- Every person who has no working context in a cell (nina.none in both, the people of one cell
  in the other) signs in there too and reads "You have no working context in the <CELL> cell";
  Ask cannot be reached.

The people, passwords, cells and contexts come from the realm file and demo-users.yaml, as the
welcome banner prints them (app/demo_world.py). The suggested question that asks for totals from
the other cell is not taken (cross-region is left out of this build: branch 34).
"""

import re

import pytest

from app import demo_world

DISPLAY = {"research": "Research agent", "risk": "Risk agent", "client": "Client agent",
           "trading": "Trading agent", "ops": "Ops agent"}


def pytest_generate_tests(metafunc):
    world = demo_world.load()
    if "asking" in metafunc.fixturenames:
        cases = world.questions_to_ask()
        metafunc.parametrize("asking", cases, ids=[f"{p.username}-{cell}" for p, cell, _, _ in cases])
    if "without_context" in metafunc.fixturenames:
        cases = [(p, cell) for p in world.people for cell in demo_world.CELLS if not p.contexts_in(cell)]
        metafunc.parametrize("without_context", cases, ids=[f"{p.username}-{cell}" for p, cell in cases])


@pytest.mark.web("WEB-12")
def test_web_12_each_person_asks_a_suggested_question_of_their_agent(asking, open_window):
    person, cell, context, agent = asking
    window = open_window(cell)
    portal = window.portal
    portal.sign_in(person)
    assert portal.open_picker() == [c.label for c in person.contexts_in(cell)]
    assert portal.page.locator(".cell-badge").text_content() == f"{cell.upper()} cell"

    portal.pick_context(context.label)
    assert DISPLAY[agent] in portal.agent_names(), f"the chip offers {portal.agent_names()}"
    route = portal.page.locator(".model-route").text_content()
    assert f"inside the {cell.upper()} cell" in route, route

    question = next(q for q in portal.suggestions() if "other cell" not in q)
    portal.page.get_by_role("region", name="Suggested questions").get_by_role("button", name=question, exact=True).click()
    assert portal.question_box().input_value() == question, "choosing a suggestion fills the box"
    assert not re.search(r"/c/cnv_", portal.page.url), "and does not send"

    outcome = portal.ask(None, context_label=context.label)
    assert outcome.answered, f"{person.username} in {context.label}: {outcome}"
    assert portal.title().startswith(f"{DISPLAY[agent]} - {context.label} - "), portal.title()
    assert portal.banner().startswith("Evidence verified"), portal.banner()
    assert portal.markers() > 0, "the answer carries citations"
    rows, verified = portal.fact_rows()
    assert rows > 0 and verified > 0, f"{rows} fact rows, {verified} verified"
    receipt = portal.receipt()
    assert re.search(rf"Local model .+, ran in the {cell.upper()} cell", receipt), receipt
    assert re.search(r"evt_[0-9a-f]{32}", receipt)


@pytest.mark.web("WEB-12")
def test_web_12_a_person_without_a_context_in_a_cell_is_told_so(without_context, open_window):
    person, cell = without_context
    portal = open_window(cell).portal
    portal.sign_in(person)
    assert portal.open_picker() == []
    empty = portal.page.locator(".contexts .empty").text_content()
    assert f"You have no working context in the {cell.upper()} cell." in empty, empty
    portal.page.goto(f"{portal.origin}/ask")
    portal.page.wait_for_url(f"{portal.origin}/contexts")
    assert portal.page.get_by_role("textbox", name="Your question").count() == 0, "Ask cannot be reached"
