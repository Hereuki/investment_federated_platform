"""CMP-69 to CMP-71: the vocabularies of query plans and the tool query_plan (branch 56b;
docs/contracts/generated-layout.md 4.7; docs/contracts/query-plans.md 2 and 6).

CMP-69 each contract that lists query_plan gets generated/plans/<contract>.json: the classes of its
       terms the projection holds, the relations whose two ends are among them, labels, types and
       property types from the label map; it agrees with the label map (the start check of the
       query API and the slot).
CMP-70 the tool query_plan of the contract's tool list and OpenAPI document: the vocabulary's
       classes and relations as enums, the words in its description; the two surfaces agree.
CMP-71 a system's contract may not list query_plan (unknown_operation); the files are part
       "contracts" of the release fingerprint.
"""

from __future__ import annotations

from conftest import doc, edit_yaml, problems_with, refused

from ifp_common import query_plan


def test_cmp69_each_contract_with_query_plan_has_its_vocabulary(real):
    label_map = doc(real, "graph/label_map.json")
    for contract in ("research", "risk", "ops", "trading", "client"):
        listed = doc(real, f"contracts/{contract}.json")["platform_operations"]
        assert "query_plan" in listed, contract
        vocab = doc(real, f"plans/{contract}.json")
        assert vocab["contract"] == contract and vocab["version"] == 1
        query_plan.check_vocabulary(vocab, label_map)
    research = doc(real, "plans/research.json")
    assert sorted(research["classes"]) == ["DealEvent", "EsgAssessment", "Instrument", "Issuer", "MacroIndicator",
                                           "Person", "SectorNode"]
    assert research["relations"]["suppliesTo"] == {"term": "ifp:suppliesTo", "type": "SUPPLIES_TO",
                                                   "from": "Issuer", "to": "Issuer"}
    assert research["classes"]["EsgAssessment"]["properties"]["totalScore"] == {"type": "decimal", "scale": 0}
    assert not [p for p in real.files if p.startswith("plans/sys-")]


def test_cmp70_the_tool_of_each_surface(real):
    vocab = doc(real, "plans/research.json")
    tools = {t["name"]: t for t in doc(real, "mcp/research.tools.json")["tools"]}
    tool = tools["query_plan"]
    assert tool["inputSchema"] == query_plan.tool_schema(vocab)
    assert "suppliesTo: Issuer -> Issuer" in tool["description"]
    assert tool["description"].startswith("Build a checked read-only query")
    openapi = doc(real, "openapi/research.openapi.json")
    post = openapi["paths"]["/v1/research/query_plan"]["post"]
    assert post["operationId"] == "query_plan"
    assert post["requestBody"]["content"]["application/json"]["schema"] == tool["inputSchema"]


def test_cmp71_a_system_may_not_list_query_plan(root):
    def add(document):
        document["platform_operations"] = list(document.get("platform_operations") or []) + ["query_plan"]

    edit_yaml(root / "systems" / "sample-dashboard" / "contract.yaml", add)
    error = refused(root)
    assert problems_with(error, "unknown_operation")
