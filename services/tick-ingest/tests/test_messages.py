"""EP1 for ticks: the rules and tags of stream.md 6.3 (contract cases 8 to 11; TIN-04, TIN-05 in part)."""

from __future__ import annotations

import datetime

import pytest

from conftest import NOW, message, tick

WALLS = frozenset({"M-EU-001", "M-EU-002", "RL-EU-01"})


def check(msg, generated, **kw):
    from app.messages import check as run

    return run(msg, generated=generated, walls=kw.pop("walls", WALLS), region="EU", window_id="bat_" + "a" * 32,
               now=NOW, max_future_seconds=5, **kw)


def reason(outcome):
    from app.messages import Reject

    assert isinstance(outcome, Reject), outcome
    return outcome.reason


def test_a_good_public_price_is_accepted_with_its_tags(generated):
    received = NOW - datetime.timedelta(seconds=3)
    outcome = check(message(17, tick(1), received=received), generated)
    assert outcome.series_id == "TICK-INS-GL-0001" and outcome.kind == "trade_price"
    assert str(outcome.value) == "48.37" and outcome.unit == "EUR"
    assert outcome.walls == () and outcome.residency == "EU" and outcome.source == "market.ticks"
    assert outcome.known_at == received and outcome.batch_id == "bat_" + "a" * 32
    assert outcome.ts == datetime.datetime(2026, 12, 21, 9, 15, 2, tzinfo=datetime.timezone.utc)


def test_tin05_the_mark_carries_its_wall(generated):
    outcome = check(message(1, tick(1, "MARK-PRT-EU-M001")), generated)
    assert outcome.walls == ("M-EU-001",) and outcome.subject_class == "Portfolio" and outcome.kind == "mandate_mark"


def test_walls_are_sorted_without_duplicates(generated):
    outcome = check(message(1, tick(1, "MARK-PRT-EU-M001", walls=["RL-EU-01", "M-EU-001", "M-EU-001"])), generated)
    assert outcome.walls == ("M-EU-001", "RL-EU-01")


def test_case_8_the_planted_bad_tick_is_a_shape_violation(generated):
    outcome = check(message(1, tick(50, "TICK-INS-GL-0002", value="-1")), generated)
    assert reason(outcome) == "shape_violation" and outcome.rule == "tick.value.positive"
    assert outcome.detail == "tick.value.positive@0:1"


def test_case_9_a_message_without_walls_is_refused_never_public(generated):
    body = tick(1)
    del body["walls"]
    assert reason(check(message(1, body), generated)) == "missing_wall_tag"


@pytest.mark.parametrize("walls", [None, "M-EU-001", {"wall": "M-EU-001"}])
def test_walls_that_are_not_a_list_are_a_missing_wall_tag(generated, walls):
    assert reason(check(message(1, tick(1, walls=walls)), generated)) == "missing_wall_tag"


@pytest.mark.parametrize("walls", [["M-EU-999"], ["M-US-001"], [7], ["M-EU-001", None]])
def test_case_10_an_unregistered_wall_is_refused(generated, walls):
    assert reason(check(message(1, tick(1, "MARK-PRT-EU-M001", walls=walls)), generated)) == "unknown_wall"


def test_the_wall_list_is_the_one_read_from_ctl_wall(generated):
    outcome = check(message(1, tick(1, "MARK-PRT-EU-M001")), generated, walls=frozenset({"M-EU-002"}))
    assert reason(outcome) == "unknown_wall"


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]", b"\xff\xfe", b"", b'{"schema_version": 1, "value": NaN}'])
def test_case_11_not_json_or_not_an_object_is_a_shape_violation(generated, raw):
    outcome = check(message(1, raw), generated)
    assert reason(outcome) == "shape_violation"
    assert set(outcome.payload) == {"raw"}


def test_case_11_a_tick_one_hour_ahead_is_bad_time(generated):
    ahead = (NOW + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert reason(check(message(1, tick(1, ts=ahead)), generated)) == "bad_time"


def test_a_tick_five_seconds_ahead_is_still_accepted(generated):
    ahead = (NOW + datetime.timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert check(message(1, tick(1, ts=ahead)), generated).series_id == "TICK-INS-GL-0001"


@pytest.mark.parametrize("ts", ["2026-12-21 09:15:02", "2026-12-21T09:15:02.5Z", "2026-12-21T09:15:02+01:00",
                                "2026-13-40T09:15:02Z"])
def test_a_time_that_is_not_utc_seconds_z_is_bad_time(generated, ts):
    assert reason(check(message(1, tick(1, ts=ts)), generated)) == "bad_time"


@pytest.mark.parametrize("change", [
    {"schema_version": 2}, {"schema_version": "1"}, {"schema_version": True}, {"seq": "12"}, {"seq": 1.5},
    {"seq": True}, {"value": 48.37}, {"unit": 5}, {"series_id": None}, {"ts": 1798103702},
])
def test_rule_1_wrong_types_are_a_shape_violation(generated, change):
    assert reason(check(message(1, tick(1, **change)), generated)) == "shape_violation"


@pytest.mark.parametrize("name", ["schema_version", "series_id", "subject_class", "subject_id", "kind", "ts", "seq",
                                  "value", "unit"])
def test_rule_1_every_required_field_must_be_present(generated, name):
    body = tick(1)
    del body[name]
    assert reason(check(message(1, body), generated)) == "shape_violation"


def test_a_null_unit_is_allowed(generated):
    assert check(message(1, tick(1, unit=None)), generated).unit is None


@pytest.mark.parametrize("change", [
    {"kind": "dividend"}, {"value": "0"}, {"value": "0.00"}, {"value": "1.123456789"}, {"value": "1e3"},
    {"value": "1234567890123"}, {"value": " 48.37"}, {"seq": -1}, {"seq": 2**63},
])
def test_rule_3_content_is_a_shape_violation(generated, change):
    assert reason(check(message(1, tick(1, **change)), generated)) == "shape_violation"


def test_rule_3_eight_decimals_are_allowed(generated):
    assert str(check(message(1, tick(1, value="48.12345678")), generated).value) == "48.12345678"


@pytest.mark.parametrize("change", [
    {"series_id": "TICK-INS-GL-9999", "subject_id": "INS-GL-9999"},       # an unknown instrument
    {"subject_id": "INS-GL-0002"},                                          # the series names another subject
    {"subject_class": "Portfolio"},                                         # the kind writes an instrument
    {"series_id": "MARK-INS-GL-0001"},                                      # the prefix of the other kind
])
def test_tin04_an_unknown_or_wrong_subject_is_unresolved(generated, change):
    assert reason(check(message(1, tick(1, **change)), generated)) == "unresolved_entity"


def test_a_mark_of_another_cells_portfolio_is_unresolved(generated):
    body = tick(1, "MARK-PRT-EU-M001", series_id="MARK-PRT-US-M001", subject_id="PRT-US-M001")
    assert reason(check(message(1, body), generated)) == "unresolved_entity"


def test_the_first_failure_decides(generated):
    body = tick(1, value="-1", ts="2030-01-01T00:00:00Z")
    del body["walls"]
    assert reason(check(message(1, body), generated)) == "missing_wall_tag"
    assert reason(check(message(1, tick(1, value="-1", ts="2030-01-01T00:00:00Z")), generated)) == "shape_violation"


def test_the_quarantine_payload_is_the_message_as_it_arrived(generated):
    body = tick(1, value="-1")
    outcome = check(message(3, body, partition=0), generated)
    assert outcome.payload == body and outcome.detail.endswith("@0:3")


def test_newest_per_series_takes_the_greatest_ts_then_seq(generated):
    from app.messages import newest_per_series

    a = check(message(1, tick(1, ts="2026-12-21T09:15:05Z", seq=10)), generated)
    b = check(message(2, tick(2, ts="2026-12-21T09:15:04Z", seq=99)), generated)
    c = check(message(3, tick(3, ts="2026-12-21T09:15:05Z", seq=11)), generated)
    assert [t.offset for t in newest_per_series([a, b, c])] == [3]


def test_repeats_inside_a_window_are_counted_once(generated):
    from app.messages import without_repeats

    a = check(message(1, tick(1)), generated)
    b = check(message(2, tick(1)), generated)
    unique, repeats = without_repeats([a, b])
    assert [t.offset for t in unique] == [1] and repeats == 1
