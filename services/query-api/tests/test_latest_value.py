"""latest_value (api/query-api.md 6.3, test 20; docs/test-plans/query-api.md QRY-16, QRY-17 at level L1).

The agents instance as app.startup builds it, with the stand-ins of conftest.py and the real
policy engine; live-db is FakeLiveDb, which shows a row only when every wall of the row is in the
walls the query API passes (the row-level security of data-model.md 4). The same cases against the
real live-db are in services/tick-ingest/checks/l3.sh (QRY-16, QRY-17, DBL-14)."""

from __future__ import annotations

import datetime
import decimal
import json

import pytest

from conftest import a_build, write_creds

TRADING_BUILD = "b_" + "3" * 32
PUBLIC_BUILD = "b_" + "4" * 32
FIXED = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}


def utc(*args) -> datetime.datetime:
    return datetime.datetime(*args, tzinfo=datetime.timezone.utc)


def row(series: str, value: str, walls: list[str], *, known_at: datetime.datetime | None = None) -> dict:
    mark = series.startswith("MARK-")
    moment = known_at or datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    return {"series_id": series, "subject_class": "Portfolio" if mark else "Instrument",
            "subject_id": series.split("-", 1)[1], "kind": "mandate_mark" if mark else "trade_price",
            "value": decimal.Decimal(value), "unit": "EUR", "ts": moment - datetime.timedelta(seconds=1),
            "seq": 1798103702004, "known_at": moment, "walls": walls, "residency": "EU", "source": "market.ticks"}


class FakeLiveDb:
    """live.latest_value read as live_reader: a row is shown only if all its walls are in the
    walls given (row-level security); `down` makes live-db unreachable."""

    def __init__(self, rows):
        self.rows = {r["series_id"]: r for r in rows}
        self.down = False
        self.ignore_walls = False  # a broken store that shows every row
        self.asked: list[tuple[str, list]] = []

    async def latest(self, series, walls):
        from app.live import live_unavailable

        self.asked.append((series, list(walls)))
        if self.down:
            raise live_unavailable()
        found = self.rows.get(series)
        if found is None or (not self.ignore_walls and not set(found["walls"]) <= set(walls)):
            return None
        return dict(found)


@pytest.fixture
def live(instance):
    settings = instance.rt.settings
    for build_id, scope in ((TRADING_BUILD, "eu-m001"), (PUBLIC_BUILD, "eu-public")):
        instance.registry.builds[("trading", scope, "latest")] = a_build(build_id, projection="trading", scope=scope)
        write_creds(settings.build_creds_dir, build_id)
        instance.build_db.identity[build_id] = [(build_id, "trading", scope, "EU")]
    instance.build_db.stamps["market.ticks"] = {"owner": "market-data", "quality_score": "1.000",
                                                "freshness_ok": True, "synthetic": True}
    store = FakeLiveDb([
        row("TICK-INS-GL-0001", "48.37000000", []),
        row("MARK-PRT-EU-M001", "710412.56000000", ["M-EU-001"]),
        row("MARK-PRT-EU-M002", "720102.10000000", ["M-EU-002"]),
    ])
    instance.rt.live_db = store
    return store


def ask(instance, series="TICK-INS-GL-0001", *, scope="eu-m001", tp=None, body=None, identity=None):
    changes = {"roles": ["trader"], "holder": "agent-trading-m001"}
    if tp is not None:
        changes["tp"] = tp
    token, claims = instance.session(agent="trading", scope=scope, **changes)
    return instance.ask("latest_value", body if body is not None else {"series": series}, contract="trading",
                        token=token, claims=claims, identity=identity)


def code_of(response) -> str:
    return response.json()["error"]["code"]


# ------------------------------------------------------------------ QRY-16, test 20


def test_qry16_latest_value_as_an_mcp_tool_gives_the_same_fact(instance, live):
    """Integration of 26 and 30: the MCP tool latest_value runs the same steps, surface mcp."""
    token, claims = instance.session(agent="trading", scope="eu-m001", roles=["trader"], holder="agent-trading-m001")
    rest = instance.ask("latest_value", {"series": "TICK-INS-GL-0001"}, contract="trading", token=token,
                        claims=claims).json()["body"]
    response = instance.call_tool("latest_value", {"series": "TICK-INS-GL-0001"}, contract="trading", token=token,
                                  claims=claims)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["isError"] is False, result
    body = result["structuredContent"]["body"]
    assert body["kind"] == "live" and body["operation"]["surface"] == "mcp"
    assert [fact["values"] for fact in body["facts"]] == [fact["values"] for fact in rest["facts"]]
    assert [event["fields"]["surface"] for event in instance.audit.of_type("query.opened")] == ["rest", "mcp"]


def test_qry16_case_20_latest_value_is_one_fact_labelled_live(instance, live):
    response = ask(instance)
    assert response.status_code == 200, response.text
    body = response.json()["body"]
    assert body["kind"] == "live" and body["signer"] == "query-api" and body["truncated"] is False
    assert body["operation"] == {"contract": "trading", "name": "latest_value", "template_version": "platform",
                                 "surface": "rest"}
    assert body["build"]["build_id"] == TRADING_BUILD and body["time_pair"]["mode"] == "latest"
    assert body["withheld"] == {"items_outside_view": 117, "standing_restriction_notice": False}
    [fact] = body["facts"]
    stored = live.rows["TICK-INS-GL-0001"]
    event_time = stored["ts"].strftime("%Y-%m-%dT%H:%M:%SZ")
    assert fact["fact_id"] == body["envelope_id"] + ":1" and fact["live"] is True
    assert fact["statement"] == f"TICK-INS-GL-0001 is 48.37 EUR as of {event_time} (live)."
    assert fact["subject"] == {"class": "ifp:Instrument", "id": "INS-GL-0001", "label": "TICK-INS-GL-0001"}
    assert fact["values"] == {"series": "TICK-INS-GL-0001", "ts": event_time, "value": "48.37", "unit": "EUR",
                              "kind": "trade_price", "seq": 1798103702004}
    assert fact["provenance"] == {
        "data_product": "market.ticks", "owner": "market-data", "valid_from": event_time[:10], "valid_to": None,
        "known_at": stored["known_at"].strftime("%Y-%m-%dT%H:%M:%SZ"), "quality_score": "1.000",
        "freshness_ok": True, "synthetic": True, "walls": None}  # walls: from branch 45 (tokens.md 4.4)
    assert fact["marks"] == [] and body["engine"] is None and body["completion"] is None
    assert live.asked == [("TICK-INS-GL-0001", ["M-EU-001"])]


def test_qry16_the_audit_pair_names_a_live_envelope(instance, live):
    response = ask(instance)
    assert response.status_code == 200
    opened, closed = instance.audit.of_type("query.opened")[0], instance.audit.of_type("query.closed")[0]
    assert opened["ids"]["operation"] == "trading/latest_value" and opened["payloads"][0]["json"] == {
        "series": "TICK-INS-GL-0001"}
    assert closed["pair_of"] == opened["event_id"] and closed["outcome"] == "ok"
    assert closed["fields"]["kind"] == "live" and closed["fields"]["fact_count"] == 1
    assert closed["ids"]["build_id"] == TRADING_BUILD and closed["ids"]["decision_id"]
    assert response.json()["body"]["audit_ref"] == opened["event_id"]
    assert "48.37" not in json.dumps(closed["fields"])


def test_qry16_case_20_with_a_fixed_time_pair_it_is_refused(instance, live):
    instance.registry.builds[("trading", "eu-m001", "fixed")] = a_build(
        TRADING_BUILD, projection="trading", mode="fixed", as_of=FIXED["as_of"], known_at=FIXED["known_at"])
    response = ask(instance, tp=FIXED)
    assert response.status_code == 409 and code_of(response) == "live_needs_latest"
    assert live.asked == [] and instance.registry.calls == []          # nothing was read
    closed = instance.audit.of_type("query.closed")[0]
    assert closed["outcome"] == "refused" and closed["reason_code"] == "live_needs_latest"
    assert response.json()["error"]["audit_ref"] == instance.audit.of_type("query.opened")[0]["event_id"]


# ------------------------------------------------------------------ QRY-17 and the walled mark (test 20)


def test_qry17_a_series_behind_another_wall_gives_no_fact(instance, live):
    response = ask(instance, "MARK-PRT-EU-M002")
    assert response.status_code == 200 and response.json()["body"]["facts"] == []
    assert live.asked == [("MARK-PRT-EU-M002", ["M-EU-001"])]


def test_case_20_the_walled_mark_in_its_own_scope(instance, live):
    response = ask(instance, "MARK-PRT-EU-M001")
    [fact] = response.json()["body"]["facts"]
    assert fact["values"]["value"] == "710412.56" and fact["subject"]["class"] == "ifp:Portfolio"


def test_case_20_atr06_the_walled_mark_in_the_public_scope_gives_no_fact(instance, live):
    response = ask(instance, "MARK-PRT-EU-M001", scope="eu-public")
    assert response.status_code == 200 and response.json()["body"]["facts"] == []
    assert live.asked == [("MARK-PRT-EU-M001", [])]
    assert response.json()["body"]["build"]["build_id"] == PUBLIC_BUILD


def test_a_series_that_does_not_exist_also_gives_no_fact(instance, live):
    response = ask(instance, "TICK-INS-GL-0099")
    assert response.status_code == 200 and response.json()["body"]["facts"] == []


def test_the_walls_are_checked_in_code_too(instance, live):
    live.ignore_walls = True                                            # a store whose filter is broken
    response = ask(instance, "MARK-PRT-EU-M002")
    assert response.status_code == 200 and response.json()["body"]["facts"] == []
    assert "WALLMARK" not in response.text and "720102" not in response.text


def test_a_restricted_subject_is_removed_and_not_counted(instance, live):
    instance.registry.restricted = [{"class": "ifp:Instrument", "id": "INS-GL-0001"}]
    response = ask(instance)
    body = response.json()["body"]
    assert body["facts"] == [] and body["withheld"]["items_outside_view"] == 117


# ------------------------------------------------------------------ failure behaviour


def test_dbl14_live_db_down_is_a_refusal_never_an_empty_answer(instance, live):
    live.down = True
    response = ask(instance)
    assert response.status_code == 503 and code_of(response) == "live_db_unavailable"
    closed = instance.audit.of_type("query.closed")[0]
    assert closed["outcome"] == "error" and closed["reason_code"] == "live_db_unavailable"


def test_a_template_operation_is_answered_while_live_db_is_down(instance, live):
    """DBL-14, first half: a question that needs no live value is answered."""
    live.down = True
    response = instance.ask()                                           # risk/factor_exposure_changes
    assert response.status_code == 200


def test_atr07_an_old_value_is_not_fresh(instance, live):
    old = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0) - datetime.timedelta(minutes=10)
    live.rows["TICK-INS-GL-0001"] = row("TICK-INS-GL-0001", "48.37", [], known_at=old)
    [fact] = ask(instance).json()["body"]["facts"]
    assert fact["provenance"]["freshness_ok"] is False and fact["live"] is True


@pytest.mark.parametrize("body", [{"series": "TICK INS"}, {"series": "x" * 65}, {}, {"series": 5},
                                  {"series": "TICK-INS-GL-0001", "wall_scope": "eu-m002"},
                                  {"series": "TICK-INS-GL-0001", "walls": ["M-EU-002"]}])
def test_parameters_outside_the_schema_are_refused(instance, live, body):
    response = ask(instance, body=body)
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    assert live.asked == []


def test_the_build_is_still_probed(instance, live):
    instance.build_db.identity[TRADING_BUILD] = [(TRADING_BUILD, "trading", "eu-m002", "EU")]
    response = ask(instance)
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    assert live.asked == []


def test_latest_value_of_a_contract_on_neo4j_needs_no_ontop_slot(instance, live):
    """After Trading's switch its build has a Neo4j slot and no Ontop slot; latest_value reads
    live-db and the build's tables and uses no slot, so the build resolves with the contract's
    engine (found at the Trading switch's gate: trading-q3 refused build_unavailable)."""
    instance.rt.engines["trading"] = "neo4j"
    build = instance.registry.builds[("trading", "eu-m001", "latest")]
    build["slot_no"], build["slot_identity"] = None, None
    build["graph_slot_no"], build["graph_slot_identity"] = 3, "neo4j-slot-03"
    response = ask(instance)
    assert response.status_code == 200, response.text
    assert [fact["values"]["series"] for fact in response.json()["body"]["facts"]] == ["TICK-INS-GL-0001"]
    build["graph_slot_no"] = None
    assert code_of(ask(instance)) == "build_unavailable"


def test_no_live_build_for_latest_is_build_unavailable(instance, live):
    del instance.registry.builds[("trading", "eu-m001", "latest")]
    response = ask(instance)
    assert response.status_code == 503 and code_of(response) == "build_unavailable"


def test_ask_service_may_not_call_latest_value(instance, live):
    response = ask(instance, identity="ask-service")
    assert response.status_code == 403 and code_of(response) == "caller_not_allowed"


def test_another_contracts_session_does_not_find_latest_value(instance, live):
    token, claims = instance.session()                                  # a risk session
    response = instance.ask("latest_value", {"series": "TICK-INS-GL-0001"}, contract="risk", token=token,
                            claims=claims)
    assert response.status_code == 404 and code_of(response) == "not_found"


# ------------------------------------------------------------------ the pure parts


@pytest.mark.parametrize("value,text", [
    ("48.20000000", "48.20"), ("0.12500000", "0.125"), ("100", "100.00"), ("710412.56000000", "710412.56"),
    ("0.00000001", "0.00000001"), ("48.37", "48.37"), ("1E+2", "100.00"),
])
def test_a_live_value_has_at_least_two_decimals_and_no_trailing_zero(value, text):
    from app.live import live_decimal

    assert live_decimal(decimal.Decimal(value)) == text


@pytest.mark.parametrize("walls,literal", [([], "{}"), (["M-EU-001"], '{"M-EU-001"}'),
                                           (["RL-EU-01", "M-EU-001"], '{"M-EU-001","RL-EU-01"}'),
                                           (['a"b'], '{"a\\"b"}')])
def test_the_walls_literal(walls, literal):
    from app.live import walls_literal

    assert walls_literal(walls) == literal


def test_the_query_reads_one_series_by_a_bound_parameter():
    from app.live import SELECT

    assert SELECT.endswith("FROM live.latest_value WHERE series_id = %s") and "{" not in SELECT


def test_the_live_reader_is_made_from_the_settings(instance):
    from app.live import LiveDb, live_db_of

    instance.rt.live_db = None
    reader = live_db_of(instance.rt)
    assert isinstance(reader, LiveDb) and reader.host == "live-db-eu" and reader.dbname == "live"
    assert live_db_of(instance.rt) is reader
