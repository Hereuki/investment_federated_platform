"""WEB-23 and WEB-24: what the Evidence tabs draw.

WEB-23: tom.trader asks the Trading agent for the latest price of Northwind Energy SE (one of its
suggested questions) in "Mandate M-EU-001 (EU)": the value read from the live price feed carries
the "live" label and its time on the Facts tab, and the Time tab notes "Includes live values".

WEB-24: the Graph tab of an answer draws its nodes and links only from the facts of that answer,
by the rule of web.md 5.4: one node per distinct subject id of a cited fact (a row of the Facts
tab with a marker); for each
value that is a string equal to another node's id or shaped like an id (^[A-Z]{2,4}(-[A-Z0-9]+)+$),
a node for that id and a link from the subject, labelled with the column name. A fact of a total
(no subject id) draws nothing. The expected picture is computed here from the turn as the page
reads it (GET /api/v1/turns/{turn_id}) and compared with the drawn one (data-node-id on each node,
data-from, data-to and data-label on each link).
"""

import re

import pytest

ID_SHAPE = re.compile(r"^[A-Z]{2,4}(-[A-Z0-9]+)+$")
LIVE_QUESTION = "What is the latest price of Northwind Energy SE?"


def expected_graph(turn: dict) -> tuple[set[str], set[tuple[str, str, str]]]:
    cited = {c["fact_id"] for c in (turn.get("answer") or {}).get("citations") or []}
    facts = [f for item in turn.get("evidence") or [] for f in item["envelope"].get("facts") or [] if f["fact_id"] in cited]
    subjects = {f["subject"]["id"] for f in facts if (f.get("subject") or {}).get("id")}
    nodes, links = set(subjects), set()
    for f in facts:
        source = (f.get("subject") or {}).get("id")
        if not source:
            continue
        for column, value in (f.get("values") or {}).items():
            if isinstance(value, str) and value != source and (value in subjects or ID_SHAPE.match(value)):
                nodes.add(value)
                links.add((source, value, column))
    return nodes, links


@pytest.mark.web("WEB-23")
def test_web_23_a_live_price_carries_the_live_label_and_its_time(signed_in):
    window = signed_in("tom.trader", "eu")
    portal = window.portal
    context = "Mandate M-EU-001 (EU)"
    portal.pick_context(context)
    assert LIVE_QUESTION in portal.suggestions()
    outcome = portal.ask(LIVE_QUESTION, context_label=context)
    assert outcome.answered, str(outcome)
    portal.tab("Facts")
    live_rows = portal.page.locator("table.facts tbody tr", has=portal.page.locator(".mark.live"))
    assert live_rows.count() >= 1, "a fact carries the live label"
    known_at = live_rows.first.locator("td").nth(5).text_content() or ""
    assert re.search(r"\d{1,2} \w{3} \d{4} \d{2}:\d{2}.*UTC", known_at), f"the live value's time: {known_at!r}"
    assert "Includes live values" in (portal.tab("Time").text_content() or "")


@pytest.mark.web("WEB-24")
def test_web_24_the_graph_is_drawn_only_from_the_cited_facts(signed_in):
    window = signed_in("rob.risk", "eu")
    portal = window.portal
    context = "Mandate M-EU-001 (EU)"
    portal.pick_context(context)
    question = next(q for q in portal.suggestions() if "other cell" not in q)
    outcome = portal.ask(question, context_label=context)
    assert outcome.answered, str(outcome)
    turn_id = window.seen.turn_ids()[-1]
    turn = (portal.api("GET", f"/api/v1/turns/{turn_id}")["body"] or {}).get("turn") or {}
    nodes, links = expected_graph(turn)
    assert nodes, "the answer has facts with subjects"

    requests_before = len(window.seen.requests)
    panel = portal.tab("Graph")
    graph = panel.locator("svg.graph")
    graph.wait_for()
    drawn_nodes = set(graph.locator("[data-node-id]").evaluate_all("(els) => els.map((e) => e.dataset.nodeId)"))
    drawn_links = set(tuple(x) for x in graph.locator("[data-from]").evaluate_all(
        "(els) => els.map((e) => [e.dataset.from, e.dataset.to, e.dataset.label])"))
    assert drawn_nodes == nodes, f"drawn {sorted(drawn_nodes)}; from the facts {sorted(nodes)}"
    assert drawn_links == links, f"drawn {sorted(drawn_links)}; from the facts {sorted(links)}"
    api_calls = [r["url"] for r in window.seen.requests[requests_before:] if "/api/" in r["url"]]
    assert api_calls == [], f"the Graph tab fetches nothing: {api_calls}"
