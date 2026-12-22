"""release.loaded at start (api/registry-api.md, sections 6 and 7; generated-layout.md, 7.8)."""

import asyncio
import json

import pytest

from app import api

from conftest import RELEASE


class Stop(Exception):
    pass


def naps(limit):
    """A sleep that does not wait, remembers the delays, and ends the loop after `limit`."""
    delays = []

    async def sleep(delay):
        delays.append(delay)
        if len(delays) >= limit:
            raise Stop

    sleep.delays = delays
    return sleep


def test_release_loaded_is_written_once_and_then_the_routes_are_served(parts):
    runtime, audit, _, _ = parts
    runtime.released = False
    asyncio.run(api.record_release(runtime, sleep=naps(1)))
    assert runtime.released is True
    with open(RELEASE, encoding="utf-8") as handle:
        release = json.load(handle)["release"]
    assert [event["fields"] for event in audit.of_type("release.loaded")] == [{"release": release}]


def test_without_the_release_file_nothing_is_recorded_and_the_reason_is_said_once(parts, tmp_path, capsys):
    runtime, audit, _, _ = parts
    runtime.released, runtime.release_path = False, str(tmp_path / "generated" / "release.json")
    sleep = naps(7)
    with pytest.raises(Stop):
        asyncio.run(api.record_release(runtime, sleep=sleep))
    assert runtime.released is False and audit.events == []
    assert sleep.delays == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0]  # it keeps trying, more and more slowly
    err = capsys.readouterr().err
    assert err.count("release.json") >= 1 and err.count("\n") == 1  # one plain sentence, once
    assert "Traceback" not in err


def test_an_audit_service_that_is_down_delays_the_service_and_does_not_stop_it(parts):
    runtime, audit, _, _ = parts
    runtime.released, audit.fail = False, True
    delays = []

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 3:
            audit.fail = False  # the audit service came up

    asyncio.run(api.record_release(runtime, sleep=sleep))
    assert runtime.released is True and delays == [1.0, 2.0, 4.0]
    assert len(audit.of_type("release.loaded")) == 1


def test_a_release_file_that_is_no_release_is_never_recorded(parts, tmp_path):
    runtime, audit, _, _ = parts
    for text in ("", "{}", '{"release": 5}', "not json", "[]"):
        path = tmp_path / "release.json"
        path.write_text(text, encoding="utf-8")
        runtime.released, runtime.release_path = False, str(path)
        with pytest.raises(Stop):
            asyncio.run(api.record_release(runtime, sleep=naps(2)))
        assert runtime.released is False, text
    assert audit.events == []


def test_the_file_appearing_later_is_picked_up(parts, tmp_path):
    """The loop reads the file again on every try."""
    runtime, audit, _, _ = parts
    path = tmp_path / "release.json"
    runtime.released, runtime.release_path = False, str(path)

    async def sleep(delay):
        with open(RELEASE, encoding="utf-8") as source:
            path.write_text(source.read(), encoding="utf-8")

    asyncio.run(api.record_release(runtime, sleep=sleep))
    assert runtime.released is True and len(audit.of_type("release.loaded")) == 1
