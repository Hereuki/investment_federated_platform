import datetime
import re

import pytest

from ifp_common import clock, ids


def test_new_id_has_prefix_and_32_hex():
    value = ids.new_id("ses")
    assert re.fullmatch(r"ses_[0-9a-f]{32}", value)


def test_new_ids_differ():
    assert ids.new_id("evt") != ids.new_id("evt")


@pytest.mark.parametrize("prefix", ["", "Ses", "se_s", "1a", "a-b"])
def test_new_id_refuses_a_bad_prefix(prefix):
    with pytest.raises(ValueError):
        ids.new_id(prefix)


def test_is_id():
    good = "ses_" + "a1" * 16
    assert ids.is_id(good, "ses")
    assert not ids.is_id(good, "run")  # wrong prefix
    assert not ids.is_id("ses_" + "A1" * 16, "ses")  # upper case
    assert not ids.is_id("ses_" + "a1" * 15, "ses")  # too short
    assert not ids.is_id("ses" + "a1" * 16, "ses")  # no underscore
    assert not ids.is_id(None, "ses")  # not text


def test_request_id_is_32_hex_without_prefix():
    value = ids.new_request_id()
    assert re.fullmatch(r"[0-9a-f]{32}", value)
    assert ids.is_request_id(value)
    assert not ids.is_request_id(value.upper())
    assert not ids.is_request_id(value[:-1])
    assert not ids.is_request_id(None)


def test_now_is_utc_and_aware():
    value = clock.now()
    assert value.tzinfo is not None
    assert value.utcoffset() == datetime.timedelta(0)


def test_ts_format():
    value = datetime.datetime(2026, 12, 21, 9, 15, 2, 987654, tzinfo=datetime.timezone.utc)
    assert clock.ts(value) == "2026-12-21T09:15:02Z"


def test_ts_converts_to_utc():
    plus_two = datetime.timezone(datetime.timedelta(hours=2))
    value = datetime.datetime(2026, 12, 21, 11, 15, 2, tzinfo=plus_two)
    assert clock.ts(value) == "2026-12-21T09:15:02Z"


def test_ts_refuses_a_time_without_zone():
    with pytest.raises(ValueError):
        clock.ts(datetime.datetime(2026, 12, 21, 9, 15, 2))


def test_freeze_and_unfreeze():
    fixed = datetime.datetime(2026, 12, 18, 18, 0, 0, tzinfo=datetime.timezone.utc)
    clock.freeze(fixed)
    assert clock.now() == fixed
    clock.unfreeze()
    assert clock.now() != fixed


def test_frozen_block():
    fixed = datetime.datetime(2026, 12, 18, 18, 0, 0, tzinfo=datetime.timezone.utc)
    with clock.frozen(fixed):
        assert clock.ts(clock.now()) == "2026-12-18T18:00:00Z"
    assert clock.now() != fixed
