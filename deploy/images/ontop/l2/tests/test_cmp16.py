"""CMP-16 of the schema-compiler test plan (decision D3), run here because it needs the Ontop image:
each generated mapping `generated/ontop/<contract>/mapping.obda` is loaded by ifp/ontop against a
fixture build schema made from that contract's builder plan; Ontop starts (the identity probe
passes) and answers every graph template of the contract, filled with sample values. No lens is
used: a slot never loads one (L1 case c02), so the keys of the build tables come from PostgreSQL.

Runs on slot 04 of the L2 project, re-pointed from contract to contract as the builder would.
`compiler/tests/test_l2.py` points here.
"""

from __future__ import annotations

import json

import pytest

import l2lib as L

SLOT = "ontop-slot-04"
SAMPLE = {"entity": "SAMPLE-0001", "string": "sample text", "integer": 1, "decimal": "1.5", "date": "2026-01-31",
          "dateTime": "2026-01-31T00:00:00Z", "boolean": True}


def templates(contract: str) -> list[dict]:
    folder = L.GENERATED / "templates" / contract
    found = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]
    return [t for t in found if t.get("kind") == "graph"]


def sample(template: dict) -> dict:
    return {p["name"]: (p["values"][0] if p["encoder"] == "enum" else SAMPLE[p["encoder"]])
            for p in template["parameters"]}


@pytest.mark.parametrize(("contract", "projection", "build_id"), L.CMP16, ids=[c for c, _, _ in L.CMP16])
def test_cmp16_a_generated_mapping_loads_in_ontop_and_answers_the_templates(contract, projection, build_id):
    wall_scope = "eu-m001" if build_id == L.BUILD_A else "eu-public"
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, build_id, projection=projection, contract=contract, wall_scope=wall_scope)
    ready = L.wait_state(SLOT, generation, states=("ready", "failed"))
    assert ready["state"] == "ready", ready   # Ontop started with the mapping; the identity probe passed
    walls = ["M-EU-001"] if wall_scope == "eu-m001" else []
    token = L.session(projection=projection, contract=contract, wall_scope=wall_scope, walls=walls)
    found = templates(contract)
    assert found, f"no graph template for {contract}"
    for template in found:
        query = L.fill(template, sample(template), L.platform_values(build_id, projection, wall_scope))
        response = L.sparql(SLOT, query, token=token, build_id=build_id, identity=SLOT)
        assert response.status_code == 200, (template["operation"], response.text)
        head = response.json()["head"]["vars"]
        assert all(c["var"] in head for c in template["result"]["columns"]), template["operation"]
