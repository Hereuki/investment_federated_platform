"""steward-loader L1 (docs/test-plans/steward-loader.md STL-01 to STL-06; api/jobs.md cases 40 to
47 as far as a faked database shows them). The record database is a fake that answers the
loader's few statements; the real record and row-level security are L2 (STL-07 to STL-10,
services/neo4j-supervisor/steward/l2).
"""

from __future__ import annotations

import contextlib
import csv
import datetime
import decimal
import json
import os

import pytest

from app import export, job
from app.config import Settings

UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 25, 12, 0, 0, 123456, tzinfo=UTC)
REC = datetime.datetime(2026, 12, 25, 11, 59, 0, tzinfo=UTC)
BATCH = "bat_" + "a" * 32


class FakeCursor:
    def __init__(self, db):
        self.db, self.itersize, self.rows = db, 0, []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql):
        self.db.statements.append(sql)
        view = sql.split('FROM stw."', 1)[1].split('"', 1)[0]
        if self.db.fail_on == view:
            raise RuntimeError("the server went away")
        self.rows = self.db.data[view]["rows"]

    def __iter__(self):
        return iter(self.rows)


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class FakeDB:
    """Views: name -> {"columns": [(name, data_type, udt)], "rows": [...] in SELECT order}."""

    def __init__(self, data, role="steward_ro", recorded=REC, batch=BATCH):
        self.data, self.role, self.recorded, self.batch = data, role, recorded, batch
        self.statements, self.closed, self.in_transaction, self.fail_on = [], False, False, None

    @contextlib.contextmanager
    def transaction(self):
        self.in_transaction = True
        try:
            yield
        finally:
            self.in_transaction = False

    def execute(self, sql, params=None):
        self.statements.append(sql)
        if sql.startswith("SELECT current_user"):
            return FakeResult([(self.role, NOW)])
        if "information_schema.tables" in sql:
            return FakeResult([(name,) for name in sorted(self.data)])
        if "information_schema.columns" in sql:
            return FakeResult(list(self.data[params[0]]["columns"]))
        if "DESC NULLS LAST LIMIT 1" in sql:
            return FakeResult([(self.recorded, self.batch)])
        raise AssertionError(sql)

    def cursor(self, name=None):
        assert name and self.in_transaction, "a server-side cursor inside the snapshot"
        return FakeCursor(self)

    def close(self):
        self.closed = True


TAGS = [("walls", "ARRAY", "_text"), ("residency", "text", "text"), ("valid_from", "date", "date"),
        ("known_at", "timestamp with time zone", "timestamptz"), ("source", "text", "text"),
        ("recorded_at", "timestamp with time zone", "timestamptz"), ("batch_id", "text", "text"),
        ("row_id", "bigint", "int8"), ("retracted", "boolean", "bool")]
D = datetime.date(2026, 1, 1)


def record() -> dict:
    tag = lambda: [[], "GLOBAL", D, NOW, "ref.issuers", REC, BATCH, 7, False]  # noqa: E731
    return {
        "issuer": {"columns": [("id", "text", "text"), ("name", "text", "text"), ("lei", "text", "text")] + TAGS,
                   "rows": [["ISS-1", "Acme, Inc.", None] + tag(), ["ISS-2", 'Beta "B"\nLtd', "LEI2"] + tag()]},
        "holding": {"columns": [("id", "text", "text"), ("weight_pct", "numeric", "numeric"), ("lots", "integer", "int4")] + TAGS,
                    "rows": [["H-1", decimal.Decimal("12.50000000"), 3] + tag()]},
        "rel_supplies_to": {"columns": [("src_id", "text", "text"), ("dst_id", "text", "text")] + TAGS,
                            "rows": [["ISS-1", "ISS-2"] + tag(), ["ISS-1", "ISS-9"] + tag()]},
    }


def settings(tmp_path, **extra) -> Settings:
    for instance in ("a", "b"):
        os.makedirs(tmp_path / instance, exist_ok=True)
    values = dict(ifp_cell="eu", ifp_region="EU", ifp_service="steward-loader-ro", steward_copy_role="steward_ro",
                  record_db_host="record-db-eu", record_db_user="steward_ro", ifp_pw_steward_ro="test-password-0001",
                  copy_dir=str(tmp_path))
    values.update(extra)
    return Settings(**values)


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def run(tmp_path, db, **extra):
    return job.run(settings(tmp_path, **extra), connector=lambda: db, plan_path=str(tmp_path / "no-plan.json"))


# ------------------------------------------------------------------ STL-01 the copy


def test_stl01_jobs40_a_first_copy_into_a(tmp_path):
    db = FakeDB(record())
    assert run(tmp_path, db) == 0
    folder = tmp_path / "a" / "copy"
    stamp = json.loads((folder / "stamp.json").read_text())
    assert stamp == {"version": 1, "role": "steward_ro", "loaded_at": "2026-12-25T12:00:00Z", "batch": BATCH,
                     "recorded_up_to": "2026-12-25T11:59:00Z",
                     "row_counts": {"Issuer": 2, "Holding": 1, "SUPPLIES_TO": 1}}
    assert sorted(os.listdir(folder)) == ["nodes_Holding.csv", "nodes_Issuer.csv", "nodes_LoadStamp.csv",
                                          "rels_SUPPLIES_TO.csv", "stamp.json"]
    assert os.listdir(tmp_path / "b") == [] and not (tmp_path / "a" / "copy.tmp").exists()
    rows = read_csv(folder / "nodes_Issuer.csv")
    assert rows[0] == ["id:ID", "name", "lei", "walls:string[]", "residency", "validFrom:date", "knownAt:datetime",
                       "source", "recordedAt:datetime", "batchId"]
    assert rows[1][:3] == ["ISS-1", "Acme, Inc.", ""] and rows[2][1] == 'Beta "B"\nLtd'
    assert read_csv(folder / "rels_SUPPLIES_TO.csv")[1][:2] == ["ISS-1", "ISS-2"], "the dangling one is left out"
    assert read_csv(folder / "nodes_LoadStamp.csv") == [
        ["id:ID", "role", "loadedAt:datetime", "batch", "recordedUpTo:datetime"],
        ["load-stamp", "steward_ro", "2026-12-25T12:00:00Z", BATCH, "2026-12-25T11:59:00Z"]]
    assert any('ORDER BY "id"' in s for s in db.statements) and any('ORDER BY "src_id", "dst_id"' in s for s in db.statements)
    assert db.statements[0].startswith("SELECT current_user"), "the role is read first, in the snapshot"
    assert oct(os.stat(folder / "stamp.json").st_mode & 0o777) == "0o440"


@pytest.mark.xfail(reason="expected to fail until integration/phase-h: decimals as scaled integers need "
                          "generated/graph/steward.export.json (compiler, branch 43)", strict=True)
def test_stl01_decimals_as_scaled_integers_without_the_plan(tmp_path):
    run(tmp_path, FakeDB(record()))
    holding = read_csv(tmp_path / "a" / "copy" / "nodes_Holding.csv")
    assert holding[0][1] == "weightPct:long" and holding[1][1] == "125"


def test_stl01_with_the_compilers_plan_decimals_are_scaled(tmp_path):
    plan = {"version": 1, "nodes": [{"view": "stw.holding", "label": "Holding", "file": "nodes_Holding.csv",
                                     "order_by": ["id"], "columns": [{"column": "id", "header": "id:ID"},
                                                                     {"column": "weight_pct", "header": "weightPct:long",
                                                                      "scale": 1}]}],
            "relationships": [], "allwalls_only": []}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    assert job.run(settings(tmp_path), connector=lambda: FakeDB(record()), plan_path=str(tmp_path / "plan.json")) == 0
    holding = read_csv(tmp_path / "a" / "copy" / "nodes_Holding.csv")
    assert holding == [["id:ID", "weightPct:long"], ["H-1", "125"]]


def test_stl01_the_allwalls_copy_holds_the_quarantine(tmp_path):
    data = record()
    data["rejected_record"] = {"columns": [("reject_id", "bigint", "int8"), ("batch_id", "text", "text"),
                                           ("payload", "jsonb", "jsonb"),
                                           ("rejected_at", "timestamp with time zone", "timestamptz")],
                               "rows": [[5, BATCH, {"a": 1}, NOW]]}
    assert run(tmp_path, FakeDB(data, role="steward_allwalls"), ifp_service="steward-loader-allwalls",
               steward_copy_role="steward_allwalls", record_db_user="steward_allwalls", ifp_pw_steward_ro=None,
               ifp_pw_steward_allwalls="x-password-0001") == 0
    folder = tmp_path / "a" / "copy"
    assert read_csv(folder / "nodes_RejectedRecord.csv")[1][:2] == ["rejected:5", BATCH]
    assert json.loads((folder / "stamp.json").read_text())["row_counts"]["RejectedRecord"] == 1


# ------------------------------------------------------------------ STL-02, STL-03 one role


def test_stl02_jobs43_current_user_of_the_other_role(tmp_path):
    assert run(tmp_path, FakeDB(record(), role="steward_allwalls")) == 2
    assert os.listdir(tmp_path / "a") == [] and os.listdir(tmp_path / "b") == []


def test_stl03_jobs45_settings_that_do_not_go_together(tmp_path):
    from pydantic import ValidationError

    for extra in ({"record_db_user": "steward_allwalls"}, {"steward_copy_role": "steward_allwalls"},
                  {"ifp_pw_steward_allwalls": "other-password-0001"}, {"ifp_pw_steward_ro": None},
                  {"record_db_user": "record_owner"}):
        with pytest.raises(ValidationError):
            settings(tmp_path, **extra)


def test_bad_settings_exit_2(monkeypatch):
    from app.__main__ import main

    monkeypatch.setenv("IFP_CELL", "eu")
    monkeypatch.setenv("IFP_REGION", "EU")
    monkeypatch.setenv("IFP_SERVICE", "steward-loader-ro")
    monkeypatch.setenv("STEWARD_COPY_ROLE", "steward_allwalls")
    monkeypatch.setenv("RECORD_DB_HOST", "record-db-eu")
    monkeypatch.setenv("RECORD_DB_USER", "steward_allwalls")
    monkeypatch.setenv("IFP_PW_STEWARD_ALLWALLS", "x-password-0001")
    assert main() == 2


def test_a_missing_sub_path_is_exit_2(tmp_path):
    s = settings(tmp_path)
    os.rmdir(tmp_path / "b")
    assert job.run(s, connector=lambda: FakeDB(record())) == 2


# ------------------------------------------------------------------ STL-04 the standby, STL-06 nothing new


def test_stl04_jobs42_the_standby(tmp_path):
    db = lambda **kw: FakeDB(record(), **kw)  # noqa: E731
    assert run(tmp_path, db()) == 0
    assert run(tmp_path, db(recorded=REC + datetime.timedelta(minutes=1))) == 0
    assert (tmp_path / "b" / "copy" / "stamp.json").exists(), "a new batch goes to b"
    # b now holds the newer copy: the next goes to a again (the older)
    stamp_a = tmp_path / "a" / "copy" / "stamp.json"
    stamp_b = json.loads((tmp_path / "b" / "copy" / "stamp.json").read_text())
    older = json.loads(stamp_a.read_text())
    os.chmod(stamp_a, 0o640)
    stamp_a.write_text(json.dumps(dict(older, loaded_at="2026-12-25T11:00:00Z")))
    assert run(tmp_path, db(recorded=REC + datetime.timedelta(minutes=2))) == 0
    assert json.loads(stamp_a.read_text())["recorded_up_to"] == "2026-12-25T12:01:00Z"
    assert json.loads((tmp_path / "b" / "copy" / "stamp.json").read_text()) == stamp_b
    import shutil
    shutil.rmtree(tmp_path / "b" / "copy")
    assert job.choose_target(str(tmp_path)) == "b", "an empty sub-path is the standby"


def test_stl06_jobs41_nothing_new_writes_nothing(tmp_path):
    assert run(tmp_path, FakeDB(record())) == 0
    before = (tmp_path / "a" / "copy" / "stamp.json").read_text()
    assert run(tmp_path, FakeDB(record())) == 0
    assert os.listdir(tmp_path / "b") == [] and (tmp_path / "a" / "copy" / "stamp.json").read_text() == before


def test_stl06_a_copy_of_an_earlier_day_is_renewed(tmp_path):
    assert run(tmp_path, FakeDB(record())) == 0
    stamp_a = tmp_path / "a" / "copy" / "stamp.json"
    old = json.loads(stamp_a.read_text())
    os.chmod(stamp_a, 0o640)
    stamp_a.write_text(json.dumps(dict(old, loaded_at="2026-12-24T12:00:00Z")))
    assert run(tmp_path, FakeDB(record())) == 0
    assert (tmp_path / "b" / "copy" / "stamp.json").exists(), "the current slice moved: a new copy"


# ------------------------------------------------------------------ STL-05 a crash, jobs 46 and 47


def test_stl05_a_crash_while_writing_leaves_only_the_temporary_folder(tmp_path):
    db = FakeDB(record())
    db.fail_on = "rel_supplies_to"
    assert run(tmp_path, db) == 0, "exit 0: copy_failed is logged"
    assert os.listdir(tmp_path / "a") == [], "no copy/ appears and copy.tmp/ is removed"
    os.makedirs(tmp_path / "a" / "copy.tmp")            # one left behind by a killed run
    assert run(tmp_path, FakeDB(record())) == 0
    assert sorted(os.listdir(tmp_path / "a")) == ["copy"]


def test_jobs46_record_db_down(tmp_path, capsys):
    def down():
        raise OSError("connection refused")

    assert job.run(settings(tmp_path), connector=down) == 0
    assert "copy_failed" in capsys.readouterr().out
    assert os.listdir(tmp_path / "a") == []


def test_jobs47_logs_hold_no_row_value_and_no_password(tmp_path, capsys):
    run(tmp_path, FakeDB(record()))
    out = capsys.readouterr().out
    assert "Acme" not in out and "test-password-0001" not in out and "copy_written" in out


def test_names_are_checked_before_they_reach_sql(tmp_path):
    data = record()
    data['issuer"; DROP'] = {"columns": [("id", "text", "text")], "rows": []}
    run(tmp_path, FakeDB(data))
    assert os.listdir(tmp_path / "a") == []
    with pytest.raises(export.LoadFailed):
        export.check_plan({"version": 1, "nodes": [{"view": "stw.x; drop", "file": "nodes_X.csv", "columns": []}]})


def test_an_array_element_with_the_delimiter_fails_the_copy(tmp_path):
    data = record()
    data["issuer"]["rows"][0][3] = ["W;1"]
    run(tmp_path, FakeDB(data))
    assert os.listdir(tmp_path / "a") == []
