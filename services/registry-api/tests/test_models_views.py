"""Small parts: times, cursors, answer shapes, the command line's tables."""

import datetime

import pytest

from app import cli, views

UTC = datetime.timezone.utc
T0 = datetime.datetime(2026, 12, 21, 8, 40, 11, tzinfo=UTC)


@pytest.mark.parametrize("text", [
    "2026-12-21T08:40:11", "2026-12-21 08:40:11Z", "2026-12-21T08:40:11+00:00", "2026-12-21T08:40:11.000Z",
    "2026-12-21T08:40Z", "2026-13-21T08:40:11Z", "2026-12-21T24:00:00Z", "now", "", None, 1798000000,
    "2026-12-21T08:40:11Z ", "2026-12-21T08:40:11Z\n",
])
def test_a_timestamp_is_the_form_of_the_contracts_and_nothing_else(text):
    with pytest.raises(ValueError):
        views.parse_timestamp(text)


def test_a_timestamp_of_the_contracts_is_read_as_utc():
    assert views.parse_timestamp("2026-12-21T08:40:11Z") == T0
    assert views.ts(T0) == "2026-12-21T08:40:11Z" and views.ts(None) is None


@pytest.mark.parametrize("text", ["2026-06-31", "30.06.2026", "2026-6-30", "20260630", "", None, "2026-06-30\n",
                                  "2026-06-30T00:00:00Z"])
def test_a_date_is_the_form_of_the_contracts_and_nothing_else(text):
    with pytest.raises(ValueError):
        views.parse_date(text)


def test_a_date_of_the_contracts_is_read():
    assert views.parse_date("2026-06-30") == datetime.date(2026, 6, 30)
    assert views.day(datetime.date(2026, 6, 30)) == "2026-06-30" and views.day(None) is None


def test_the_identity_of_a_slot_has_two_digits():
    assert [views.slot_identity(n) for n in (1, 9, 10)] == ["ontop-slot-01", "ontop-slot-09", "ontop-slot-10"]
    assert views.slot_identity(None) is None


def test_a_cursor_comes_back_as_it_was_made_to_the_microsecond():
    moment = datetime.datetime(2026, 12, 21, 8, 40, 11, 250001, tzinfo=UTC)
    cursor = views.make_cursor(moment, "b_" + "a" * 32)
    assert views.read_cursor(cursor) == (moment, "b_" + "a" * 32)


@pytest.mark.parametrize("text", ["", "x", "not a cursor", "e30", "W10", "WyIyMDI2LTEyLTIxIiwgImJfMSJd", "a" * 201,
                                  "WyIyMDI2LTEyLTIxVDA4OjQwOjExIiwgImJfYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhIl0"])
def test_a_text_that_is_no_cursor_is_refused(text):
    with pytest.raises(ValueError):
        views.read_cursor(text)


def test_restricted_entities_are_each_given_once():
    rows = [{"entities": [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Issuer", "id": "ISS-GL-0043"}]},
            {"entities": [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Client", "id": "ISS-GL-0042"}]}]
    assert views.restricted_entities(rows) == [
        {"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Issuer", "id": "ISS-GL-0043"},
        {"class": "ifp:Client", "id": "ISS-GL-0042"}]
    assert views.restricted_entities([]) == []


def test_the_command_line_prints_aligned_tables():
    slots = [{"slot_no": 1, "state": "assigned", "build_id": "b_" + "a" * 32, "generation": 5, "updated_at": T0},
             {"slot_no": 10, "state": "idle", "build_id": None, "generation": 0, "updated_at": T0}]
    lines = cli.slots_table(slots).split("\n")
    assert lines[0].split() == ["POOL", "SLOT", "IDENTITY", "STATE", "BUILD", "GENERATION", "UPDATED"]
    assert lines[1].split() == ["ontop", "1", "ontop-slot-01", "assigned", "b_" + "a" * 32, "5", "2026-12-21T08:40:11Z"]
    assert lines[2].split() == ["ontop", "10", "ontop-slot-10", "idle", "-", "0", "2026-12-21T08:40:11Z"]
    graph = cli.slots_table([{"pool": "neo4j", "slot_no": 2, "state": "idle", "build_id": None, "generation": 0,
                              "updated_at": T0}]).split("\n")
    assert graph[1].split()[:3] == ["neo4j", "2", "neo4j-slot-02"]  # drawing 07, from branch 44
    assert lines[1].index("ontop-slot") == lines[2].index("ontop-slot") == lines[0].index("IDENTITY")
    builds = [{"build_id": "b_" + "a" * 32, "projection": "risk", "wall_scope": "eu-m001", "kind": "standing",
               "status": "live", "slot_no": 1, "published_at": T0, "live_at": T0},
              {"build_id": "b_" + "b" * 32, "projection": "risk", "wall_scope": "eu-m001", "kind": "standing",
               "status": "previous", "slot_no": None, "published_at": T0, "live_at": T0}]
    assert len(cli.builds_table(builds, None).split("\n")) == 3
    only_live = cli.builds_table(builds, "live").split("\n")
    assert len(only_live) == 2 and only_live[1].split()[:5] == ["b_" + "a" * 32, "risk", "eu-m001", "standing", "live"]
    assert cli.queue_table([]).split() == ["REQUEST", "PROJECTION", "SCOPE", "KIND", "STATUS", "REASON", "REQUESTED",
                                           "BUILD"]


def test_the_command_line_has_no_command_that_changes_anything(capsys):
    for words in (["restrict"], ["retire", "b_1"], ["release", "3"], ["builds", "--status", "everything"], []):
        with pytest.raises(SystemExit) as stopped:
            cli.main(words)
        assert stopped.value.code == 2
    capsys.readouterr()


def test_the_command_line_says_one_sentence_when_the_database_cannot_be_read(env, monkeypatch, capsys):
    monkeypatch.setenv("PLATFORM_DB_HOST", "127.0.0.1")
    monkeypatch.setenv("PLATFORM_DB_PORT", "1")  # nothing listens there
    assert cli.main(["slots"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err == "registry-api: the registry database cannot be read at the moment.\n"
    assert "demo-eu-registry-app" not in err
