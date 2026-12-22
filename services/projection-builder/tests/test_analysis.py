"""Steps 2 to 4 on small hand-made graphs (BLD-06, BLD-25; contract cases 26, 36 to 39)."""

from __future__ import annotations

import copy
import datetime
import decimal

import pytest

from app import analysis
from app.analysis import Data
from app.generated import check_plan
from fakes import small_selection

T = {"residency": "GLOBAL", "valid_from": datetime.date(2026, 1, 1), "valid_to": None,
     "known_at": datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc), "source": "p.x"}


def node(id_, walls=(), **props):
    return dict(T, id=id_, walls=list(walls), **props)


def edge(src, dst, walls=(), **props):
    return dict(T, src_id=src, dst_id=dst, walls=list(walls), **props)


# ------------------------------------------------------------------ BLD-25: ranking and communities by hand


def keys(*ids):
    return [("n_x", i) for i in ids]


def arcs(*pairs):
    return [(("n_x", a), ("n_x", b), 1.0, {}) for a, b in pairs]


def test_bld_25_pagerank_by_hand():
    # A -> C, B -> C. C has no out-arc: its rank is spread over all three.
    # Fixed point: c = 0.45 / (1 - 0.85 / 3 - 0.0) ... worked out: c = 0.45 / 0.783333 = 0.574468,
    # a = b = (1 - c) / 2 = 0.212766.
    rank = analysis.pagerank(keys("A", "B", "C"), arcs(("A", "C"), ("B", "C")))
    assert rank[("n_x", "C")] == pytest.approx(0.574468, abs=1e-3)
    assert rank[("n_x", "A")] == pytest.approx(0.212766, abs=1e-3)
    assert rank[("n_x", "A")] == rank[("n_x", "B")]
    assert sum(rank.values()) == pytest.approx(1.0, abs=1e-9)


def test_bld_25_degree_by_hand():
    assert analysis.degree(keys("A", "B", "C"), arcs(("A", "C"), ("B", "C"))) == {
        ("n_x", "A"): 1.0, ("n_x", "B"): 1.0, ("n_x", "C"): 2.0}


def test_bld_25_community_by_hand():
    # A-B-C and D-E: round 1 gives A, B, C the label of B and D, E the label of E; numbered by first node.
    result = analysis.community(keys("A", "B", "C", "D", "E"), arcs(("A", "B"), ("B", "C"), ("D", "E")))
    assert result == {("n_x", "A"): 1.0, ("n_x", "B"): 1.0, ("n_x", "C"): 1.0, ("n_x", "D"): 2.0,
                      ("n_x", "E"): 2.0}


def test_bld_25_score_table_ranks():
    plan = {"edges": [{"build_table": "e_to", "from": "n_x", "to": "n_x", "relation": "ifp:to"}],
            "scores": [{"metric": "pagerank", "nodes": ["n_x"], "edges": ["e_to"]}]}
    data = Data(nodes={"n_x": {i: node(i) for i in "ABC"}},
                edges={"e_to": {("A", "C"): edge("A", "C", weight=1.0), ("B", "C"): edge("B", "C", ["M-EU-001"],
                                                                                         weight=1.0)}})
    rows = analysis.scores(plan, data, "EU")
    by_id = {r["node_id"]: r for r in rows}
    assert by_id["C"]["rank"] == 1 and by_id["A"]["rank"] == 2 and by_id["B"]["rank"] == 3
    assert all(r["node_class"] == "x" and r["metric"] == "pagerank" for r in rows)
    # one component: every score carries the strictest wall of the rows it was computed from
    assert all(r["walls"] == ["M-EU-001"] for r in rows)


# ------------------------------------------------------------------ BLD-06: a derived edge inherits the wall


def test_bld_06_derived_edge_carries_the_wall():
    plan = {"chains": [{"table": "reach_v", "depth": 1}],
            "derived_edges": [{"table": "d_similar", "algorithm": "jaccard", "between": "n_p", "via": "reach_v",
                               "top_k": 5}]}
    data = Data(nodes={"n_p": {"P1": node("P1"), "P2": node("P2")}})
    reached = {"reach_v": [{"src_id": "P1", "dst_id": "I1", "depth": 1, "path_weight": 1.0, "walls": []},
                           {"src_id": "P2", "dst_id": "I1", "depth": 1, "path_weight": 1.0, "walls": ["M-EU-001"]}]}
    rows = analysis.derived_edges(plan, data, reached, "EU")["d_similar"]
    assert {(r["src_id"], r["dst_id"]) for r in rows} == {("P1", "P2"), ("P2", "P1")}
    assert all(r["walls"] == ["M-EU-001"] and r["score"] == 1.0 and r["method"] == "jaccard" for r in rows)


@pytest.mark.parametrize("algorithm,expected", [("jaccard", 1 / 3), ("cosine", 0.5), ("shared_neighbours", 1.0)])
def test_similarity_algorithms(algorithm, expected):
    plan = {"chains": [{"table": "reach_v", "depth": 1}],
            "derived_edges": [{"table": "d_s", "algorithm": algorithm, "between": "n_p", "via": "reach_v", "top_k": 1}]}
    data = Data(nodes={"n_p": {"P1": node("P1"), "P2": node("P2")}})
    reach = [{"src_id": "P1", "dst_id": d, "depth": 1, "walls": []} for d in ("I1", "I2")]
    reach += [{"src_id": "P2", "dst_id": d, "depth": 1, "walls": []} for d in ("I2", "I3")]
    rows = analysis.derived_edges(plan, data, {"reach_v": reach}, "EU")["d_s"]
    assert rows[0]["score"] == pytest.approx(expected)


# ------------------------------------------------------------------ chains and weights on the Risk plan


def test_weight_and_chain_on_the_risk_plan(gen):
    plan = gen.plans["risk"]
    data = small_selection().data
    analysis.weigh(plan, data)
    assert data.edges["e_holds_instrument"][("HLD-1", "INS-GL-0001")]["weight"] == pytest.approx(0.045)
    assert data.edges["e_held_in"][("HLD-1", "PRT-EU-M001")]["weight"] == 1.0
    reached = analysis.reach(plan, data, "EU")
    rows = {(r["src_id"], r["dst_id"]): r for r in reached["reach_portfolio_issuer"]}
    assert rows[("PRT-EU-M001", "HLD-1")]["depth"] == 1
    assert rows[("PRT-EU-M001", "INS-GL-0001")]["depth"] == 2
    issuer = rows[("PRT-EU-M001", "ISS-GL-0001")]
    assert issuer["depth"] == 3 and issuer["path_weight"] == pytest.approx(0.045)
    assert issuer["walls"] == ["M-EU-001"]  # the path runs through walled rows
    assert all(r["depth"] <= 3 for r in reached["reach_portfolio_issuer"])


def test_case_37_weight_from_a_relation_attribute(gen):
    plan = gen.plans["research"]
    data = Data(nodes={"n_issuer": {"ISS-A": node("ISS-A"), "ISS-B": node("ISS-B")}},
                edges={"e_supplies_to": {("ISS-A", "ISS-B"): edge("ISS-A", "ISS-B",
                                                                  revenue_share_pct=decimal.Decimal("35.0"))}})
    for e in plan["edges"]:
        data.edges.setdefault(e["build_table"], {})
    for n in plan["nodes"]:
        data.nodes.setdefault(n["build_table"], {})
    analysis.weigh(plan, data)
    assert data.edges["e_supplies_to"][("ISS-A", "ISS-B")]["weight"] == pytest.approx(0.35)


def test_bld_13_chain_depth_is_honoured(gen):
    plan = copy.deepcopy(gen.plans["risk"])
    for chain in plan["chains"]:
        if chain["name"] == "portfolio_issuer":
            chain["depth"] = 2
    data = small_selection().data
    analysis.weigh(plan, data)
    reached = analysis.reach(plan, data, "EU")["reach_portfolio_issuer"]
    assert max(r["depth"] for r in reached) == 2
    assert not [r for r in reached if r["dst_id"].startswith("ISS")]


def test_case_26_determinism(gen):
    plan = gen.plans["risk"]
    one, two = small_selection().data, small_selection().data
    results = []
    for data in (one, two):
        analysis.weigh(plan, data)
        reached = analysis.reach(plan, data, "EU")
        results.append((reached, analysis.derived_edges(plan, data, reached, "EU"), analysis.scores(plan, data, "EU"),
                        analysis.chunks(plan, data, "EU")))
    assert results[0] == results[1]


def test_loose_edges_are_left_out(gen):
    plan = gen.plans["risk"]
    data = small_selection().data
    data.edges["e_held_in"][("HLD-X", "PRT-EU-M001")] = edge("HLD-X", "PRT-EU-M001")
    assert analysis.drop_loose_edges(plan, data) == 1
    assert ("HLD-X", "PRT-EU-M001") not in data.edges["e_held_in"]


# ------------------------------------------------------------------ chunk texts and references


def test_case_36_holding_chunk(gen):
    plan = gen.plans["risk"]
    data = small_selection().data
    chunks = {c["chunk_id"]: c for c in analysis.chunks(plan, data, "EU")}
    c = chunks["holding_summary:holding/HLD-1"]
    assert c["text"] == "Portfolio M-EU-001 holds Cobalt Semiconductors Inc ordinary shares: weight 4.5 percent, quantity 100."
    assert c["refs"] == ["holding/HLD-1", "instrument/INS-GL-0001", "issuer/ISS-GL-0001", "portfolio/PRT-EU-M001"]
    assert c["walls"] == ["M-EU-001"] and c["subject_class"] == "holding" and c["profile"] == "holding_summary"


def test_case_36_without_the_placeholder_the_ref_path_still_holds_the_instrument(gen):
    plan = copy.deepcopy(gen.plans["risk"])
    for chunk in plan["chunks"]:
        if chunk["profile"] == "holding_summary":
            chunk["text"] = "A holding of weight {weightPct} percent."
    data = small_selection().data
    data.nodes["n_issuer"]["ISS-GL-0001"]["name"] = "Zeta"   # shorter than 4? no: 4 characters, not in the text
    c = {c["chunk_id"]: c for c in analysis.chunks(plan, data, "EU")}["holding_summary:holding/HLD-1"]
    assert "instrument/INS-GL-0001" in c["refs"] and "issuer/ISS-GL-0001" in c["refs"]


SEARCH_PLAN = {
    "projection": "client", "version": "1.0.0", "row_cap": 100, "sources": ["internal.engagements"],
    "nodes": [
        {"class": "ifp:Issuer", "record_table": "rec.issuer", "build_table": "n_issuer",
         "columns": [{"name": "name", "type": "text"}]},
        {"class": "ifp:Engagement", "record_table": "rec.engagement", "build_table": "n_engagement",
         "columns": [{"name": "summary", "type": "text"}, {"name": "score", "type": "numeric", "scale": 1}]},
    ],
    "edges": [{"relation": "ifp:engagesWith", "record_table": "rec.rel_engages_with", "build_table": "e_engages_with",
               "from": "n_engagement", "to": "n_issuer", "weight": {"kind": "constant", "value": "1.0"}}],
    "chains": [], "derived_edges": [], "scores": [], "series": [], "extraction": {"enabled": False},
    "chunks": [{"profile": "note", "subject": "n_engagement", "text": "{summary} With: {engagesWith.name}. Score {score}.",
                "refs": []}],
}


def test_case_38_and_39_chunk_text_and_name_search():
    check_plan(SEARCH_PLAN)
    data = Data(
        nodes={"n_issuer": {"ISS-GL-0042": node("ISS-GL-0042", name="Halcyon Robotics AG"),
                            "ISS-GL-0007": node("ISS-GL-0007", name="Abc"),
                            "ISS-GL-0001": node("ISS-GL-0001", name="Aurora Mining")},
               "n_engagement": {
                   "ENG-1": node("ENG-1", summary="Dialogue with Halcyon Robotics AG on executive pay.",
                                 score=decimal.Decimal("4.50")),
                   "ENG-2": node("ENG-2", summary="Dialogue with Halcyon on pay. Abc.", score=None),
                   "ENG-3": node("ENG-3", summary="Two.", score=decimal.Decimal("1"))}},
        edges={"e_engages_with": {("ENG-3", "ISS-GL-0042"): edge("ENG-3", "ISS-GL-0042"),
                                  ("ENG-3", "ISS-GL-0001"): edge("ENG-3", "ISS-GL-0001")}})
    chunks = {c["subject_id"]: c for c in analysis.chunks(SEARCH_PLAN, data, "EU")}
    one, two, three = chunks["ENG-1"], chunks["ENG-2"], chunks["ENG-3"]
    assert one["chunk_id"] == "note:engagement/ENG-1"
    assert one["text"] == "Dialogue with Halcyon Robotics AG on executive pay. With: . Score 4.5."   # no target: empty
    assert one["refs"] == ["engagement/ENG-1", "issuer/ISS-GL-0042"]                                 # found by name
    assert two["refs"] == ["engagement/ENG-2"]          # a part of a name, and a name shorter than 4, add nothing
    assert three["text"] == "Two. With: Aurora Mining, Halcyon Robotics AG. Score 1.0."           # id order
    assert three["refs"] == ["engagement/ENG-3", "issuer/ISS-GL-0001", "issuer/ISS-GL-0042"]


def test_bld_12_two_agents_get_different_chunk_texts_over_the_same_rows(gen):
    data = small_selection().data
    risk = {c["chunk_id"]: c["text"] for c in analysis.chunks(gen.plans["risk"], data, "EU")}
    trading_plan = gen.plans["trading"]
    trading_data = Data(nodes={n["build_table"]: {} for n in trading_plan["nodes"]},
                        edges={e["build_table"]: {} for e in trading_plan["edges"]})
    trading_data.nodes["n_instrument"] = copy.deepcopy(data.nodes["n_instrument"])
    trading = {c["chunk_id"]: c["text"] for c in analysis.chunks(trading_plan, trading_data, "EU")}
    assert risk["instrument_profile:instrument/INS-GL-0001"] == trading["instrument_profile:instrument/INS-GL-0001"]
    assert "holding_summary:holding/HLD-1" in risk and not any(k.startswith("holding_summary") for k in trading)
