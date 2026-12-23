"""L2 of translated_sql (generated-layout.md 7.5; api/ontop-supervisor.md 10.2): on the filled
build b_0123... (fixture.py), the SQL stored in a committed template, run as the build's reader
with every value bound the way the query API binds it (services/query-api/app/clients.py:
$n -> %s, the bare entity id), gives the same rows as Ontop 5.5.0 answering the template's
SPARQL with the same values (a plain endpoint, as a slot runs it). A wrong build id gives no row."""

from __future__ import annotations

import datetime
import json
import os
import re

import httpx
import psycopg
import pytest

from ifp_common import templates as ifp_templates

BUILD = "b_0123456789abcdef0123456789abcdef"
PLATFORM = {"_build_id": BUILD, "_projection": "risk", "_wall_scope": "eu-m001", "_region": "EU"}
ONTOP = "http://ontop:8080/sparql"
CASES = [
    ("fund_holding_weight", {"fund": "FND-T-1", "instrument": "INS-T-1"}, 2),
    ("fund_holding_weight", {"fund": "FND-T-2", "instrument": "INS-T-1"}, 1),
    ("holding_totals", {}, 1),  # the two holdings of the mandate portfolio, both of weight 3.0 or more
    ("portfolio_overview", {"portfolio": "PRT-T-1"}, 1),
]


def template(operation: str) -> dict:
    return json.load(open(f"/app/generated/templates/risk/{operation}.json", encoding="utf-8"))


def through_ontop(operation: str, parameters: dict) -> list[dict]:
    query = ifp_templates.fill(template(operation), parameters, PLATFORM)
    response = httpx.post(ONTOP, data={"query": query}, headers={"Accept": "application/sparql-results+json"},
                          timeout=120)
    assert response.status_code == 200, response.text[:500]
    document = response.json()
    return [{name: (b["type"], b["value"]) for name, b in row.items()} for row in document["results"]["bindings"]]


def through_sql(operation: str, parameters: dict, platform: dict = PLATFORM) -> list[dict]:
    member = template(operation)["translated_sql"]
    values = dict(platform, **parameters)
    sql = re.sub(r"\$[0-9]+", "%s", member["sql"].replace("%", "%%"))  # as clients._positional
    with psycopg.connect(host=os.environ["DB_HOST"], dbname="postgres", user="r_" + BUILD[2:],
                         password=os.environ["READER_PASSWORD"]) as db:
        cursor = db.execute(sql, [values[name] for name in member["parameters"]])
        assert [c.name for c in cursor.description] == member["columns"]
        rows = cursor.fetchall()
    out = []
    for row in rows:
        item = {}
        for name, value in zip(member["columns"], row):
            if value is None:
                continue
            text = str(value)
            item[name] = ("uri" if text.startswith(ifp_templates.ID_BASE) else "literal", text)
        out.append(item)
    return out


def moment(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def same(ontop_rows: list[dict], sql_rows: list[dict], operation: str) -> None:
    assert len(ontop_rows) == len(sql_rows)
    times = {c["var"] for c in template(operation)["result"]["columns"] if c.get("type") == "dateTime"} | {"_prov_known_at"}
    for a, b in zip(ontop_rows, sql_rows):
        assert set(a) == set(b), (a, b)
        for name in a:
            (type_a, value_a), (type_b, value_b) = a[name], b[name]
            assert type_a.replace("typed-literal", "literal") == type_b, (name, a[name], b[name])
            if name in times:
                assert moment(value_a) == moment(value_b), (name, value_a, value_b)
            else:
                assert value_a == value_b, (name, value_a, value_b)


@pytest.mark.parametrize(("operation", "parameters", "count"), CASES)
def test_the_stored_sql_gives_the_rows_ontop_gives(operation, parameters, count):
    ontop_rows, sql_rows = through_ontop(operation, parameters), through_sql(operation, parameters)
    assert ontop_rows
    if count is not None:
        assert len(ontop_rows) == count
    same(ontop_rows, sql_rows, operation)


def test_an_address_with_characters_to_encode_is_the_same():
    rows = through_sql("fund_holding_weight", {"fund": "FND-T-1", "instrument": "INS-T-1"})
    assert ("uri", "https://ifp.example/id/holding/HLD%202%2Fx%23y") in [r["holding"] for r in rows]


@pytest.mark.parametrize("slot", ["_build_id", "_projection", "_wall_scope", "_region"])
def test_a_wrong_platform_value_gives_no_row(slot):
    wrong = dict(PLATFORM, **{slot: "b_ffffffffffffffffffffffffffffffff" if slot == "_build_id" else "other"})
    assert through_sql("fund_holding_weight", {"fund": "FND-T-1", "instrument": "INS-T-1"}, wrong) == []
    assert through_sql("holding_totals", {}, wrong) == []


def test_a_value_is_bound_never_pasted():
    rows = through_sql("fund_holding_weight", {"fund": "FND-T-1' OR '1'='1", "instrument": "INS-T-1"})
    assert rows == []
