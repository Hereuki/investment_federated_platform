"""CMP-17 of the schema-compiler test plan (drawing 04), run here because it needs the Ontop image and
a record database: the steward endpoints start with the generated `ontop/steward/mapping.obda` and
`lenses.json` over the `stw` views, and every key a lens declares holds in the data. Each declared
key is one data check:

- a unique constraint (`uniqueConstraints.added`): no two rows of the view share its determinants;
- a not-null constraint (`nonNullConstraints.added`): no row of the view has the column null.

Ontop trusts these declarations when it rewrites a query (a key lets it drop a join or a
DISTINCT); a declaration that does not hold in the data would make it answer wrongly without an
error. The checks run as `steward_allwalls`, the role that reads every row of every view (the
quarantine view included). Branch 31; `compiler/tests/test_l2.py` points here.
"""

from __future__ import annotations

import json

import pytest

import l2lib as L

LENSES = json.loads((L.GENERATED / "ontop" / "steward" / "lenses.json").read_text(encoding="utf-8"))["relations"]


def name_of(parts: list[str]) -> str:
    """["\\"stw\\"", "\\"fund\\""] -> "stw"."fund" (the lens file quotes each part)."""
    return ".".join(parts)


@pytest.mark.parametrize("lens", LENSES, ids=[lens["baseRelation"][-1].strip('"') for lens in LENSES])
def test_cmp17_every_key_a_lens_declares_holds_in_the_data(lens):
    view = name_of(lens["baseRelation"])
    with L.record("steward_allwalls") as db:
        for key in (lens.get("uniqueConstraints") or {}).get("added", []):
            columns = ", ".join(key["determinants"])
            repeated = db.execute(f"SELECT count(*) FROM (SELECT {columns} FROM {view} GROUP BY {columns}"
                                  " HAVING count(*) > 1) AS repeated").fetchone()[0]
            assert repeated == 0, f"{view}: the key {key['name']} ({columns}) is not unique"
        for column in (lens.get("nonNullConstraints") or {}).get("added", []):
            nulls = db.execute(f"SELECT count(*) FROM {view} WHERE {column} IS NULL").fetchone()[0]
            assert nulls == 0, f"{view}: {column} is declared not null"


def test_cmp17_both_steward_endpoints_start_with_the_lenses_and_answer():
    query = "PREFIX ifp: <https://ifp.example/ontology#>\nSELECT ?s WHERE { ?s a ifp:Fund } LIMIT 1"
    for service, token in (("ontop-steward", L.session("steward")), ("ontop-steward-allwalls", L.all_walls_session())):
        L.wait_state(service, None, timeout=300)
        response = L.sparql(service, query, caller="steward-query", token=token, build_id=None)
        assert response.status_code == 200, (service, response.text)


def test_cmp17_one_lens_per_view_with_its_id_key():
    """A class view is keyed by "id" (generated-layout.md 7.3); a relation view (rel_<name>) has
    no id column and is keyed by its two ends, src_id and dst_id."""
    names = [lens["baseRelation"][-1].strip('"') for lens in LENSES]
    assert len(names) == len(set(names)) and names
    for lens, name in zip(LENSES, names):
        keys = (lens.get("uniqueConstraints") or {}).get("added", [])
        key = ['"src_id"', '"dst_id"'] if name.startswith("rel_") else ['"id"']
        assert any(declared["determinants"] == key for declared in keys), lens["baseRelation"]
