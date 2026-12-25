"""steward-loader L1 (SLD-01 to SLD-14 in services/steward-loader/TESTPLAN.md). The record database
is a fake that answers the loader's few statements; the real record and row-level security are
L2 (services/steward-loader/l2) and the stack (ONT-18 in its Neo4j form).
"""

from __future__ import annotations

import contextlib
import csv
import datetime
import decimal
import hashlib
import json
import os
import time

import pytest

from app import export, target
from app.config import Settings
from app.run import Loader

UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 25, 12, 0, 0, 123456, tzinfo=UTC)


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
        self.rows = self.db.data[view]["rows"]

    def __iter__(self):
        return iter(self.rows)


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0]


class FakeDB:
    """Views: name -> {"columns": [(name, data_type, udt)], "rows": [...]} in SELECT order."""

    def __init__(self, data, role="steward_ro"):
        self.data, self.role = data, role
        self.statements, self.closed, self.in_transaction = [], False, False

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
        raise AssertionError(sql)

    def cursor(self, name=None):
        assert name and self.in_transaction, "a server-side cursor inside the snapshot"
        return FakeCursor(self)

    def close(self):
        self.closed = True


TAGS = [("walls", "ARRAY", "_text"), ("residency", "text", "text"), ("valid_from", "date", "date"),
        ("valid_to", "date", "date"), ("known_at", "timestamp with time zone", "timestamptz"),
        ("source", "text", "text"), ("batch_id", "text", "text"), ("row_id", "bigint", "int8"),
        ("retracted", "boolean", "bool")]
D = datetime.date(2026, 1, 1)


def record() -> dict:
    tag = lambda: [[], "GLOBAL", D, None, NOW, "ref.issuers", "bat_1", 7, False]  # noqa: E731
    return {
        "issuer": {"columns": [("id", "text", "text"), ("name", "text", "text"), ("lei", "text", "text")] + TAGS,
                   "rows": [["ISS-1", "Acme, Inc.", None] + tag(), ["ISS-2", 'Beta "B"\nLtd', "LEI2"] + tag()]},
        "holding": {"columns": [("id", "text", "text"), ("quantity", "numeric", "numeric"), ("lots", "integer", "int4")] + TAGS,
                    "rows": [["H-1", decimal.Decimal("1200.50000000"), 3] + tag()]},
        "rel_supplies_to": {"columns": [("src_id", "text", "text"), ("dst_id", "text", "text"),
                                        ("weight", "double precision", "float8")] + TAGS,
                            "rows": [["ISS-1", "ISS-2", 0.5] + tag(), ["ISS-1", "ISS-9", 1.0] + tag()]},
    }


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


# ------------------------------------------------------------------ the copy


def test_a_copy_and_its_stamp(tmp_path):  # SLD-01
    db = FakeDB(record())
    stamp = export.make_copy(db, str(tmp_path), target="b", cell="eu", trigger="batch:bat_1")
    folder = tmp_path / "b" / "loads" / stamp["load_id"]
    assert stamp["load_id"] == "ld_20261225T120000Z_0001e240"
    assert (stamp["role"], stamp["loaded_at"], stamp["cell"], stamp["target"]) == ("steward_ro", "2026-12-25T12:00:00Z", "eu", "b")
    assert stamp["nodes"] == {"Issuer": {"file": "n_issuer.csv", "rows": 2}, "Holding": {"file": "n_holding.csv", "rows": 1},
                              "LoadStamp": {"file": "n_loadstamp.csv", "rows": 1}}
    assert stamp["relationships"] == {"SUPPLIES_TO": {"file": "e_supplies_to.csv", "rows": 1}}
    assert (stamp["node_count"], stamp["relationship_count"], stamp["dropped_relationships"]) == (4, 1, 1)
    for name, digest in stamp["sha256"].items():
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest
    assert json.loads((folder / "stamp.json").read_text()) == stamp


def test_the_stamp_records_current_user(tmp_path):  # SLD-02
    stamp = export.make_copy(FakeDB(record(), role="steward_allwalls"), str(tmp_path), target="a", cell="eu", trigger="t")
    folder = tmp_path / "a" / "loads" / stamp["load_id"]
    assert stamp["role"] == "steward_allwalls"
    assert read_csv(folder / "n_loadstamp.csv") == [["id:ID", "role", "load_id", "loaded_at:datetime"],
                                                    [f"load-stamp:{stamp['load_id']}", "steward_allwalls", stamp["load_id"],
                                                     "2026-12-25T12:00:00Z"]]


def test_node_files_types_and_order(tmp_path):  # SLD-03
    db = FakeDB(record())
    stamp = export.make_copy(db, str(tmp_path), target="a", cell="eu", trigger="t")
    folder = tmp_path / "a" / "loads" / stamp["load_id"]
    rows = read_csv(folder / "n_issuer.csv")
    assert rows[0] == ["id:ID", "name", "lei", "walls:string[]", "residency", "valid_from:date", "valid_to:date",
                       "known_at:datetime", "source", "batch_id"]
    assert rows[1][:3] == ["ISS-1", "Acme, Inc.", ""]
    assert rows[2][1] == 'Beta "B"\nLtd'
    assert rows[1][7] == "2026-12-25T12:00:00.123456+00:00"
    holding = read_csv(folder / "n_holding.csv")
    assert holding[0][:3] == ["id:ID", "quantity", "lots:long"]
    assert holding[1][1] == "1200.50000000", "numeric keeps its exact text"
    assert any('ORDER BY "id"' in s for s in db.statements)
    assert any('ORDER BY "src_id", "dst_id"' in s for s in db.statements)
    assert not any("row_id" in s or "retracted" in s for s in db.statements if s.startswith("SELECT \"")), \
        "row_id and retracted are not read"


def test_relationships_carry_their_ends_and_dangling_ones_are_left_out(tmp_path):  # SLD-04
    stamp = export.make_copy(FakeDB(record()), str(tmp_path), target="a", cell="eu", trigger="t")
    rows = read_csv(tmp_path / "a" / "loads" / stamp["load_id"] / "e_supplies_to.csv")
    assert rows[0][:5] == [":START_ID", ":END_ID", "src", "dst", "weight:double"]
    assert rows[1:] and [r[:4] for r in rows[1:]] == [["ISS-1", "ISS-2", "ISS-1", "ISS-2"]]


def test_rejected_records_only_where_the_role_sees_them(tmp_path):  # SLD-05
    data = record()
    data["rejected_record"] = {"columns": [("reject_id", "bigint", "int8"), ("batch_id", "text", "text"),
                                           ("payload", "jsonb", "jsonb")],
                               "rows": [[5, "bat_1", {"a": 1}]]}
    stamp = export.make_copy(FakeDB(data, role="steward_allwalls"), str(tmp_path), target="a", cell="eu", trigger="t")
    rows = read_csv(tmp_path / "a" / "loads" / stamp["load_id"] / "n_rejected_record.csv")
    assert rows == [["id:ID", "reject_id", "batch_id", "payload"], ["rej:5", "5", "bat_1", '{"a": 1}']]
    assert stamp["nodes"]["RejectedRecord"]["rows"] == 1


def test_a_failed_copy_leaves_no_folder(tmp_path):  # SLD-06
    data = record()
    data["issuer"]["rows"][0][3] = ["W;1"]                       # an element with the delimiter
    with pytest.raises(export.LoadFailed) as failed:
        export.make_copy(FakeDB(data), str(tmp_path), target="a", cell="eu", trigger="t")
    assert failed.value.rule == "array_delimiter_in_value"
    assert os.listdir(tmp_path / "a" / "loads") == []
    data = record()
    data["holding"]["rows"][0][0] = "ISS-1"                       # one id in two classes
    with pytest.raises(export.LoadFailed) as failed:
        export.make_copy(FakeDB(data), str(tmp_path), target="a", cell="eu", trigger="t")
    assert failed.value.rule == "duplicate_id"


def test_names_are_checked_before_they_reach_sql(tmp_path):  # SLD-07
    data = record()
    data['issuer"; DROP'] = {"columns": [("id", "text", "text")], "rows": []}
    with pytest.raises(export.LoadFailed):
        export.make_copy(FakeDB(data), str(tmp_path), target="a", cell="eu", trigger="t")


# ------------------------------------------------------------------ the standby


def write_status(root, instance, state, load_id=None, age=0):
    os.makedirs(os.path.join(root, instance), exist_ok=True)
    updated = (datetime.datetime.now(UTC) - datetime.timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(os.path.join(root, instance, "status.json"), "w") as handle:
        json.dump({"state": state, "load": {"load_id": load_id} if load_id else None, "updated_at": updated}, handle)


def test_the_standby(tmp_path):  # SLD-08
    root = str(tmp_path)
    assert target.choose(root) == ("a", "serves_no_copy")
    write_status(root, "a", "ready", "ld_20261225T120000Z_00000001")
    assert target.choose(root) == ("b", "serves_no_copy")
    write_status(root, "b", "ready", "ld_20261225T130000Z_00000002")
    assert target.choose(root) == ("a", "older_copy")
    write_status(root, "a", "failed")
    assert target.choose(root) == ("a", "serves_no_copy"), "never the only ready instance"


def test_the_load_waits_while_an_instance_loads_or_has_a_copy_to_take(tmp_path):  # SLD-09
    root = str(tmp_path)
    write_status(root, "a", "loading")
    write_status(root, "b", "ready", "ld_20261225T130000Z_00000002")
    assert target.choose(root) == (None, "a_loading")
    write_status(root, "a", "loading", age=3600)
    assert target.choose(root) == ("a", "serves_no_copy"), "a load that never ended does not block for ever"
    write_status(root, "a", "ready", "ld_20261225T120000Z_00000001")
    pending = os.path.join(root, "a", "loads", "ld_20261225T140000Z_00000003")
    os.makedirs(pending)
    open(os.path.join(pending, "stamp.json"), "w").close()
    assert target.choose(root) == (None, "a_copy_pending")
    old = time.time() - 3600
    os.utime(os.path.join(pending, "stamp.json"), (old, old))
    assert target.choose(root) == ("a", "older_copy")
    assert not os.path.exists(pending), "a copy nobody took is deleted"


# ------------------------------------------------------------------ the loop


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def settings(**extra):
    values = dict(ifp_cell="eu", ifp_region="EU", ifp_service="steward-loader-ro", steward_loader_role="steward_ro",
                  record_db_host="record-db-eu", ifp_pw_steward_ro="test-password-0001", steward_load_dir="/x")
    values.update(extra)
    return Settings(**values)


def test_a_copy_at_start_then_once_after_a_run_of_batches(tmp_path):  # SLD-10
    clock = Clock()
    made = []
    loader = Loader(settings(steward_load_dir=str(tmp_path)), connector=lambda autocommit: FakeDB(record()), clock=clock)
    loader.copy_once = lambda trigger: made.append(trigger) or {"load_id": "x"}
    loader.round()
    assert made == ["start"]
    for batch in ("bat_1", "bat_2", "bat_3"):
        loader.notice(batch)
        clock.t += 2
        loader.round()
    assert made == ["start"], "quiet: no copy while batches keep coming"
    clock.t += 10
    loader.round()
    assert made == ["start", "batch:bat_3"]
    loader.round()
    assert len(made) == 2


def test_the_copy_is_renewed_at_its_max_age(tmp_path):  # SLD-11
    clock = Clock()
    loader = Loader(settings(steward_load_dir=str(tmp_path), steward_max_age_seconds=100), connector=None, clock=clock)
    made = []

    def copy_once(trigger):
        made.append(trigger)
        loader.last_copy = clock()
        return {"load_id": "x"}

    loader.copy_once = copy_once
    loader.round()
    clock.t += 101
    loader.round()
    assert made == ["start", "max_age"]


def test_a_waiting_load_is_tried_again(tmp_path):  # SLD-12
    clock = Clock()
    write_status(str(tmp_path), "a", "loading")
    write_status(str(tmp_path), "b", "ready", "ld_20261225T130000Z_00000002")
    dbs = []
    loader = Loader(settings(steward_load_dir=str(tmp_path), steward_retry_seconds=5, steward_quiet_seconds=10),
                    connector=lambda autocommit: dbs.append(1) or FakeDB(record()), clock=clock)
    loader.round()
    assert dbs == [], "nothing read while the standby is busy"
    write_status(str(tmp_path), "a", "ready", "ld_20261225T120000Z_00000001")
    clock.t += 5
    loader.round()
    assert dbs == [1]
    assert os.listdir(tmp_path / "a" / "loads")


def test_one_credential_per_loader():  # SLD-13
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        settings(ifp_pw_steward_allwalls="other-password-0001")
    with pytest.raises(ValidationError):
        settings(ifp_service="steward-loader-allwalls")
    with pytest.raises(ValidationError):
        settings(steward_loader_role="record_owner")
    with pytest.raises(ValidationError):
        Settings(ifp_cell="eu", ifp_region="EU", ifp_service="steward-loader-allwalls", steward_loader_role="steward_allwalls",
                 record_db_host="record-db-eu", ifp_pw_steward_ro="x-password-0001")
    good = Settings(ifp_cell="eu", ifp_region="EU", ifp_service="steward-loader-allwalls",
                    steward_loader_role="steward_allwalls", record_db_host="record-db-eu",
                    ifp_pw_steward_allwalls="x-password-0001")
    assert good.password() == "x-password-0001"


def test_the_copy_reads_one_snapshot(tmp_path):  # SLD-14
    db = FakeDB(record())
    export.make_copy(db, str(tmp_path), target="a", cell="eu", trigger="t")
    assert db.statements[0].startswith("SELECT current_user, now()")
    assert not db.in_transaction
