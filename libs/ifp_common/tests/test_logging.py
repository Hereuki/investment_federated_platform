import datetime
import json
import logging as stdlib_logging

import pytest

from ifp_common import clock, request_id
from ifp_common.logging import log_event, setup_logging


def test_one_json_object_per_line_with_the_fixed_fields(capsys):
    clock.freeze(datetime.datetime(2026, 12, 21, 9, 15, 2, tzinfo=datetime.timezone.utc))
    log_event("query.closed", ids={"session_id": "ses_" + "a" * 32}, status=200, ms=41)
    out = capsys.readouterr().out
    assert out.endswith("\n")
    assert out.count("\n") == 1
    line = json.loads(out)
    assert list(line) == ["time", "service", "cell", "level", "event", "ids", "detail"]
    assert line == {
        "time": "2026-12-21T09:15:02Z",
        "service": "unit-test",
        "cell": "eu",
        "level": "info",
        "event": "query.closed",
        "ids": {"session_id": "ses_" + "a" * 32},
        "detail": {"status": 200, "ms": 41},
    }


def test_ids_and_detail_are_always_present(log_lines):
    log_event("service.started")
    line = log_lines()[0]
    assert line["ids"] == {}
    assert line["detail"] == {}


def test_the_request_id_is_added_inside_a_request(log_lines):
    token = request_id.set_request_id("0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4")
    try:
        log_event("something")
    finally:
        request_id.reset_request_id(token)
    assert log_lines()[0]["ids"] == {"request_id": "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"}


def test_level_threshold_comes_from_ifp_log_level(monkeypatch, log_lines):
    monkeypatch.setenv("IFP_LOG_LEVEL", "warning")
    setup_logging()
    log_event("quiet", "info")
    log_event("loud", "warning")
    assert [line["event"] for line in log_lines()] == ["loud"]


def test_debug_is_hidden_by_default(log_lines):
    setup_logging()
    log_event("hidden", "debug")
    log_event("shown", "info")
    assert [line["event"] for line in log_lines()] == ["shown"]


def test_unknown_level_is_refused():
    with pytest.raises(ValueError):
        log_event("x", "fatal")


def test_detail_refuses_nested_content():
    # A dict or an object in "detail" is how a request body ends up in a log by mistake.
    with pytest.raises(TypeError):
        log_event("x", body={"question": "..."})


def test_detail_takes_flat_lists(log_lines):
    log_event("x", missing=["A", "B"])
    assert log_lines()[0]["detail"] == {"missing": ["A", "B"]}


def test_long_text_is_cut(log_lines):
    log_event("x", note="n" * 1000)
    assert len(log_lines()[0]["detail"]["note"]) < 250


def test_ids_must_be_text():
    with pytest.raises(TypeError):
        log_event("x", ids={"session_id": {"not": "an id"}})


def test_standard_logging_becomes_json_lines(log_lines):
    setup_logging()
    stdlib_logging.getLogger("some.library").warning("disk is %s", "slow")
    line = log_lines()[0]
    assert line["event"] == "log"
    assert line["level"] == "warning"
    assert line["detail"] == {"logger": "some.library", "message": "disk is slow"}


def test_library_info_lines_are_dropped_but_uvicorn_start_lines_are_kept(log_lines):
    setup_logging()
    stdlib_logging.getLogger("httpx").info("HTTP Request: GET http://example/?q=secret")
    stdlib_logging.getLogger("uvicorn.error").info("Started server process")
    lines = log_lines()
    assert [line["detail"]["logger"] for line in lines] == ["uvicorn.error"]


def test_the_access_log_is_off(log_lines):
    setup_logging()
    stdlib_logging.getLogger("uvicorn.access").info('GET /v1/x?q=secret HTTP/1.1" 200')
    assert log_lines() == []


def test_an_exception_is_logged_by_type_and_place_only(capsys):
    setup_logging()
    try:
        raise RuntimeError("the secret fact value 4.2")
    except RuntimeError:
        stdlib_logging.getLogger("uvicorn.error").exception("Exception in ASGI application")
    out = capsys.readouterr().out
    assert "secret fact value" not in out
    assert "Traceback" not in out
    line = json.loads(out)
    assert line["level"] == "error"
    assert line["detail"]["exception"] == "RuntimeError"
    assert line["detail"]["at"].startswith("test_logging.py:")
