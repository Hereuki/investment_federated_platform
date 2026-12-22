"""The L2 cases that need the real database, the real anchor file or real processes.

They run only in the Compose project of compose.test.yaml (AUDIT_TEST_TARGET=l2); in the
"test" stage of the Dockerfile they are skipped. Case ids: docs/test-plans/db-audit.md
("DBA-NN"), docs/test-plans/audit-service.md ("AUD-NN").

A test that tampers holds the chain lock while it does so (no event can be appended in
between) and puts every row and every byte back before it lets go. The cases that need a
restart (DBA-02, DBA-03, audit-anchor down, a stopped audit-service) are in checks/l2.sh.
"""

import base64
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

import psycopg
import psycopg.rows
import pytest
from psycopg.types.json import Jsonb

import support
from support import ANSWER, CONTACT, MARKER, QUESTION

LOCK = 7801
EVENT_COLUMNS = ("seq, event_id, event_time, event_type, service, actor, session_id, run_id, turn_id, "
                 "conversation_id, wall_scope, build_id, operation, decision_id, outcome, reason_code, pair_of, "
                 "fields, payload_refs, prev_hash, hash")
WINDOW = {"window_id": "w-l2", "ticks_read": 1}


@contextlib.contextmanager
def frozen_chain(l2):
    """The superuser holds the chain lock: nothing is appended until the block ends. Inside,
    its triggers do not fire for this session, so rows can be changed and put back."""
    su = l2.superuser()
    su.execute("SELECT pg_advisory_lock(%s)", (LOCK,))
    su.execute("SET session_replication_role = replica")
    try:
        yield su
    finally:
        su.execute("SET session_replication_role = DEFAULT")
        su.execute("SELECT pg_advisory_unlock(%s)", (LOCK,))


def refused(connection, statement, params=()):
    """The error of a statement the database must refuse; the transaction is rolled back."""
    with pytest.raises(psycopg.Error) as error:
        with connection.transaction():
            connection.execute(statement, params)
    return error.value


def owner():
    return psycopg.connect(host=os.environ["AUDIT_DB_HOST"], dbname="audit", user="audit_owner",
                           password=os.environ["IFP_PW_AUDIT_OWNER"], autocommit=True, connect_timeout=10)


# ------------------------------------------------------------------ the server (DBA-01, 04, 05, 08)


def test_dba_01_only_the_audit_roles_and_database_exist(l2):
    su = l2.superuser()
    roles = {row[0] for row in su.execute("SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'")}
    assert roles == {"postgres", "audit_owner", "audit_writer"}
    databases = {row[0] for row in su.execute("SELECT datname FROM pg_database WHERE NOT datistemplate")}
    assert databases == {"postgres", "audit"}
    flags = dict(su.execute("SELECT rolname, rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication "
                            "FROM pg_roles WHERE rolname IN ('audit_owner', 'audit_writer')").fetchall())
    assert flags == {"audit_owner": False, "audit_writer": False}
    tables = {row[0] for row in su.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'aud'")}
    assert tables == {"event", "payload", "payload_share", "subject_key", "anchor", "schema_migration"}


def test_dba_04_superuser_cannot_sign_in_over_the_network(l2):
    for password in (os.environ["AUDIT_TEST_PG_PASSWORD"], "", "postgres"):
        for database in ("postgres", "audit"):
            with pytest.raises(psycopg.OperationalError):
                psycopg.connect(host=os.environ["AUDIT_DB_HOST"], dbname=database, user="postgres",
                                password=password, connect_timeout=10).close()
    assert l2.sql("SELECT current_user")[0][0] == "audit_writer"  # the service's role can
    with pytest.raises(psycopg.OperationalError):  # each role only into its own database
        psycopg.connect(host=os.environ["AUDIT_DB_HOST"], dbname="postgres", user="audit_writer",
                        password=os.environ["IFP_PW_AUDIT_WRITER"], connect_timeout=10).close()


def test_dba_05_server_version_is_postgresql_18(l2):
    assert l2.sql("SHOW server_version_num")[0][0].startswith("18")


def test_dba_08_database_holds_no_chain_key_and_no_payload_master_key(l2):
    l2.turn()
    su = l2.superuser()
    parts = []
    for table in ("event", "payload", "payload_share", "subject_key", "anchor", "schema_migration"):
        for row in su.execute(f"SELECT * FROM aud.{table}"):  # noqa: S608 - fixed table names
            parts.append(b"|".join(bytes(value) if isinstance(value, (bytes, memoryview)) else repr(value).encode()
                                   for value in row))
    everything = b"|".join(parts)
    for catalog in ("SELECT name, setting FROM pg_settings", "SELECT setconfig::text FROM pg_db_role_setting",
                    "SELECT description FROM pg_description", "SELECT prosrc FROM pg_proc p JOIN pg_namespace n "
                    "ON n.oid = p.pronamespace WHERE n.nspname = 'aud'", "SELECT rolname, rolpassword FROM pg_authid",
                    "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'aud'"):
        everything += repr(su.execute(catalog).fetchall()).encode()
    assert len(everything) > 1000
    for name in ("chain", "payload-master", "content-hash"):
        with open(f"/run/ifp/keys/own/{name}.key", "rb") as handle:
            text = handle.read().strip()
        raw = base64.urlsafe_b64decode(text + b"=")
        assert len(raw) == 32
        for form in (text, raw, raw.hex().encode(), base64.b64encode(raw).rstrip(b"=")):
            assert form not in everything, name


# ------------------------------------------------------------------ the writer role (DBA-06, 07; AUD-04; case 3)


def test_dba_06_audit_writer_inserts_and_selects_an_event(l2):
    writer = l2.writer()
    with pytest.raises(RuntimeError, match="rolled back on purpose"):
        with writer.transaction():
            writer.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
            seq, last_hash = writer.execute("SELECT seq, hash FROM aud.event ORDER BY seq DESC LIMIT 1").fetchone()
            writer.execute(
                "INSERT INTO aud.event (seq, event_id, event_time, event_type, service, outcome, prev_hash, hash) "
                "VALUES (%s, %s, now(), 'tick.window', 'tick-ingest', 'ok', %s, %s)",
                (seq + 1, support.new_id("evt"), last_hash, bytes(32)))
            assert writer.execute("SELECT event_type FROM aud.event WHERE seq = %s", (seq + 1,)).fetchone() \
                == ("tick.window",)
            raise RuntimeError("rolled back on purpose")  # this row has no true hash: it must not stay
    stored = l2.stored("tick-ingest", "tick.window", fields=WINDOW)  # the same through the service
    assert l2.sql("SELECT service FROM aud.event WHERE event_id = %s", (stored["event_id"],)) == [("tick-ingest",)]


def test_database_refuses_an_event_that_does_not_continue_the_chain(l2):
    writer = l2.writer()
    seq, last_hash, event_id = l2.sql("SELECT seq, hash, event_id FROM aud.event ORDER BY seq DESC LIMIT 1")[0]
    insert = ("INSERT INTO aud.event (seq, event_id, event_time, event_type, service, outcome, prev_hash, hash) "
              "VALUES (%s, %s, now(), 'tick.window', 'tick-ingest', 'ok', %s, %s)")
    fork = refused(writer, insert, (seq, support.new_id("evt"), last_hash, bytes(32)))  # a second event at one seq
    assert "ifp:chain_link" in str(fork) or isinstance(fork, psycopg.errors.UniqueViolation)
    assert "ifp:chain_link" in str(refused(writer, insert, (seq + 5, support.new_id("evt"), last_hash, bytes(32))))
    assert "ifp:chain_link" in str(refused(writer, insert, (seq + 1, support.new_id("evt"), bytes(32), bytes(32))))
    # The same event id twice: refused, whatever else is right.
    with pytest.raises(psycopg.Error):
        with writer.transaction():
            writer.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
            seq, last_hash = writer.execute("SELECT seq, hash FROM aud.event ORDER BY seq DESC LIMIT 1").fetchone()
            writer.execute(insert, (seq + 1, event_id, last_hash, bytes(32)))


def test_dba_07_aud_04_case_03_update_delete_truncate_and_drop_are_refused(l2):
    turn = l2.turn()
    writer = l2.writer()
    count = l2.sql("SELECT count(*) FROM aud.event")[0][0]
    statements = {
        "event": ["UPDATE aud.event SET outcome = 'error' WHERE event_id = %s", "DELETE FROM aud.event WHERE event_id = %s"],
        "payload": ["UPDATE aud.payload SET kind = 'history' WHERE event_id = %s",
                    "DELETE FROM aud.payload WHERE event_id = %s"],
        "payload_share": ["UPDATE aud.payload_share SET nonce = ''::bytea WHERE payload_id <> %s",
                          "DELETE FROM aud.payload_share WHERE payload_id <> %s"],
        "anchor": ["UPDATE aud.anchor SET ack = %s", "DELETE FROM aud.anchor WHERE ack <> %s"],
    }
    l2.anchor()
    with owner() as as_owner:
        for table, changes in statements.items():
            for statement in changes:
                # audit_writer has no right to do it at all ...
                assert refused(writer, statement, (turn.answer_ref,)).sqlstate == "42501", statement
                # ... and the trigger refuses it even for the role that owns the table.
                assert "ifp:append_only" in str(refused(as_owner, statement, (turn.answer_ref,))), statement
            assert refused(writer, f"TRUNCATE aud.{table}").sqlstate == "42501"
            assert "ifp:append_only" in str(refused(as_owner, f"TRUNCATE aud.{table}"))
            assert refused(writer, f"DROP TABLE aud.{table}").sqlstate == "42501"
            assert refused(writer, f"ALTER TABLE aud.{table} DISABLE TRIGGER USER").sqlstate == "42501"
        assert "ifp:append_only" in str(refused(as_owner, "DELETE FROM aud.subject_key"))
        assert "ifp:key_destroy_only" in str(refused(as_owner, "UPDATE aud.subject_key SET created_at = now()"))
    assert refused(writer, "DELETE FROM aud.subject_key").sqlstate == "42501"
    assert refused(writer, "UPDATE aud.subject_key SET subject_id = 'person:x'").sqlstate == "42501"
    assert refused(writer, "UPDATE aud.subject_key SET created_at = now()").sqlstate == "42501"
    assert "ifp:key_destroy_only" in str(refused(writer, "UPDATE aud.subject_key SET wrapped_key = ''::bytea"))
    assert refused(writer, "SELECT * FROM aud.schema_migration").sqlstate == "42501"
    assert refused(writer, "CREATE TABLE aud.extra (x int)").sqlstate == "42501"
    assert l2.sql("SELECT count(*) FROM aud.event")[0][0] >= count
    l2.intact()


# ------------------------------------------------------------------ what is stored (DBA-09; AUD-06, AUD-07; case 16)


def test_dba_09_aud_06_aud_07_payload_rows_are_encrypted_and_hashes_are_keyed(l2):
    person = l2.person()
    turn = l2.turn(sub=person, subjects=(CONTACT,))
    events = (turn.question_ref, turn.opened_ref, turn.closed_ref, turn.answer_ref)
    rows = l2.sql("SELECT p.kind, p.ciphertext, p.nonce, p.content_hmac, p.byte_length, p.payload_id FROM aud.payload p "
                  "WHERE p.event_id = ANY(%s)", (list(events),))
    assert sorted(row[0] for row in rows) == ["answer", "envelope", "parameters", "question"]
    stored = b"".join(bytes(row[1]) + bytes(row[2]) + row[3].encode() for row in rows)
    stored += repr(l2.sql(f"SELECT {EVENT_COLUMNS} FROM aud.event WHERE event_id = ANY(%s)", (list(events),))).encode()
    for secret in (QUESTION, ANSWER, MARKER, "Cobalt", "0.045", "FND-GL-0001"):
        assert secret.encode() not in stored, secret
    for row in rows:
        assert len(bytes(row[1])) == row[4] + 16 and len(bytes(row[2])) == 12  # AES-GCM: the bytes and the tag
    # AUD-07: the plain hash of the short question is nowhere.
    for text in (QUESTION, ANSWER):
        digest = hashlib.sha256(text.encode()).digest()
        for form in (digest, digest.hex().encode(), base64.urlsafe_b64encode(digest).rstrip(b"="),
                     base64.b64encode(digest)):
            assert form not in stored
    # Case 16: the answer concerns the asker and the person the envelope names: two shares.
    answer_id = next(row[5] for row in rows if row[0] == "answer")
    shares = l2.sql("SELECT subject_id, octet_length(wrapped_share) FROM aud.payload_share WHERE payload_id = %s "
                    "ORDER BY subject_id", (answer_id,))
    assert shares == sorted([(CONTACT, 48), (person, 48)])
    keys = l2.sql("SELECT octet_length(wrapped_key), octet_length(nonce) FROM aud.subject_key WHERE subject_id = %s",
                  (person,))
    assert keys == [(48, 12)]


# ------------------------------------------------------------------ erasure in the database (DBA-10)


def test_dba_10_erasure_destroys_the_key_and_changes_no_event_and_no_payload(l2):
    person = l2.person()
    turn = l2.turn(sub=person, subjects=())
    before_events = l2.sql("SELECT seq, hash FROM aud.event WHERE seq <= %s ORDER BY seq", (turn.receipt["seq"],))
    before_payloads = l2.sql("SELECT payload_id, md5(ciphertext), content_hmac FROM aud.payload p JOIN aud.event e "
                             "USING (event_id) WHERE e.seq <= %s ORDER BY payload_id", (turn.receipt["seq"],))
    assert "42501" == refused(l2.writer(), "DELETE FROM aud.subject_key WHERE subject_id = %s", (person,)).sqlstate
    done = l2.erase(person)
    assert done.status_code == 200
    row = l2.sql("SELECT wrapped_key, nonce, destroyed_at IS NOT NULL, destroy_approval_id FROM aud.subject_key "
                 "WHERE subject_id = %s", (person,))
    assert row[0][0] is None and row[0][1] is None and row[0][2] is True and row[0][3].startswith("apr_")
    assert l2.sql("SELECT seq, hash FROM aud.event WHERE seq <= %s ORDER BY seq", (turn.receipt["seq"],)) == before_events
    assert l2.sql("SELECT payload_id, md5(ciphertext), content_hmac FROM aud.payload p JOIN aud.event e "
                  "USING (event_id) WHERE e.seq <= %s ORDER BY payload_id", (turn.receipt["seq"],)) == before_payloads
    assert l2.sql("SELECT event_type FROM aud.event WHERE event_id = %s", (done.json()["audit_ref"],)) == [("erasure.done",)]
    assert "ifp:key_destroy_only" in str(refused(  # a destroyed key cannot be put back
        l2.writer(), "UPDATE aud.subject_key SET wrapped_key = %s, nonce = %s, destroyed_at = NULL, "
        "destroy_approval_id = NULL WHERE subject_id = %s", (bytes(48), bytes(12), person)))
    code, findings, summary = l2.verify("--deep")
    assert (code, findings, summary["result"]) == (0, [], "intact")


# ------------------------------------------------------------------ erasure and the files of the server (review M1)

PIECE = 8 * 1024 * 1024


def files_holding(su, parts):
    """The files of the database server - the folder of the database and the write-ahead
    log - that hold one of these byte strings. Read in pieces that overlap."""
    folder = "base/%d" % su.execute("SELECT oid FROM pg_database WHERE datname = current_database()").fetchone()[0]
    names = [f"{folder}/{name}" for (name,) in su.execute("SELECT pg_ls_dir(%s)", (folder,)).fetchall()]
    names += [f"pg_wal/{name}" for (name,) in su.execute("SELECT name FROM pg_ls_waldir()").fetchall()]
    test = " OR ".join(["position(%s::bytea in piece) > 0"] * len(parts))
    found = []
    for name in names:
        size = su.execute("SELECT size FROM pg_stat_file(%s, true)", (name,)).fetchone()[0]
        for start in range(0, size or 0, PIECE):
            row = su.execute(f"SELECT {test} FROM (SELECT pg_read_binary_file(%s, %s, %s, true) AS piece) AS file",
                             (*parts, name, start, PIECE + 64)).fetchone()
            if row[0]:
                found.append(name)
                break
    return found


def test_m1_after_an_erasure_no_file_of_the_database_server_holds_the_key(l2):
    """Review finding M1: the key columns were set to NULL, and the wrapped key stayed in the
    table file (the old row version) and in the write-ahead log. With the payload master key
    every payload of the erased person could still be read from those files."""
    su = l2.superuser()
    assert su.execute("SHOW wal_recycle").fetchone()[0] == "off"   # deploy/db/audit/01_roles_and_databases.sql
    person = l2.person()
    turn = l2.turn(sub=person, subjects=())
    key = bytes(su.execute("SELECT wrapped_key FROM aud.subject_key WHERE subject_id = %s", (person,)).fetchone()[0])
    assert len(key) == 48
    parts = [key[:8], key[:16], key[16:32], key[32:]]
    su.execute("CHECKPOINT")
    before = files_holding(su, parts)   # the search finds the key while it is there
    assert any(name.startswith("base/") for name in before) and any(name.startswith("pg_wal/") for name in before), before
    assert l2.erase(person).status_code == 200
    # The service cleans the files right after the erasure. When another connection still
    # needed the old row version at that moment, it tries again every 30 seconds.
    deadline = time.monotonic() + 100
    left = files_holding(su, parts)
    while left and time.monotonic() < deadline:
        time.sleep(2)
        left = files_holding(su, parts)
    assert left == []
    assert l2.code(l2.release(turn.answer_ref, turn.token)) == (410, "payload_erased")
    l2.stored("tick-ingest", "tick.window", fields=WINDOW)   # the trail goes on
    code, findings, summary = l2.verify("--deep")
    assert (code, findings, summary["result"]) == (0, [], "intact")


def test_m2_a_key_row_deleted_or_emptied_by_hand_is_found_by_verify(l2):
    """Review finding M2: nothing but the row itself said that a key had been destroyed, so
    a key removed in the database made payloads unreadable and verify said "intact"."""
    person = l2.person()
    l2.turn(sub=person, subjects=())
    affected = sorted(row[0] for row in l2.sql("SELECT payload_id FROM aud.payload_share WHERE subject_id = %s", (person,)))
    assert len(affected) == 4   # question, parameters, envelope, answer
    columns = "subject_id, wrapped_key, nonce, created_at, destroyed_at, destroy_approval_id"
    with frozen_chain(l2) as su:
        saved = su.execute(f"SELECT {columns} FROM aud.subject_key WHERE subject_id = %s", (person,)).fetchone()
        su.execute("DELETE FROM aud.subject_key WHERE subject_id = %s", (person,))
        code_1, found_1, _ = l2.verify()
        su.execute(f"INSERT INTO aud.subject_key ({columns}) VALUES (%s, %s, %s, %s, %s, %s)", saved)
        su.execute("UPDATE aud.subject_key SET wrapped_key = NULL, nonce = NULL, destroyed_at = now(), "
                   "destroy_approval_id = %s WHERE subject_id = %s", (support.new_id("apr"), person))
        code_2, found_2, _ = l2.verify()
        su.execute("UPDATE aud.subject_key SET wrapped_key = %s, nonce = %s, destroyed_at = NULL, "
                   "destroy_approval_id = NULL WHERE subject_id = %s", (saved[1], saved[2], person))
    assert code_1 == 1 and {(finding["finding"], finding["missing"]) for finding in found_1} \
        == {("payload_missing", "subject_key")}
    assert sorted(finding["payload_id"] for finding in found_1) == affected
    assert code_2 == 1 and {(finding["finding"], finding["differs"]) for finding in found_2} \
        == {("payload_mismatch", "erasure_without_event")}
    assert sorted(finding["payload_id"] for finding in found_2) == affected
    code, findings, summary = l2.verify("--deep")
    assert (code, findings, summary["result"]) == (0, [], "intact")


# ------------------------------------------------------------------ tampering (AUD-02, AUD-03, AUD-19)


def test_aud_02_aud_19_changed_and_deleted_event_are_found_by_verify(l2):
    stored = [l2.stored("tick-ingest", "tick.window", fields=WINDOW) for _ in range(3)]
    target = stored[1]
    clean = l2.cli("verify")
    assert clean.returncode == 0 and '"findings": 0' in clean.stdout and '"result": "intact"' in clean.stdout
    with frozen_chain(l2) as su:
        su.execute("UPDATE aud.event SET fields = '{\"window_id\": \"w-forged\"}' WHERE seq = %s", (target["seq"],))
        code, found, summary = l2.verify()
        su.execute("UPDATE aud.event SET fields = %s WHERE seq = %s", (Jsonb(WINDOW), target["seq"]))
        assert (code, summary["result"], summary["findings"]) == (1, "broken", 1)
        assert found == [{"finding": "chain_broken", "seq": target["seq"], "event_id": target["event_id"]}]

        saved = su.execute(f"SELECT {EVENT_COLUMNS} FROM aud.event WHERE seq = %s", (target["seq"],)).fetchone()
        su.execute("DELETE FROM aud.event WHERE seq = %s", (target["seq"],))
        code, found, _ = l2.verify()
        values = [Jsonb(value) if isinstance(value, (dict, list)) else value for value in saved]
        su.execute(f"INSERT INTO aud.event ({EVENT_COLUMNS}) VALUES ({', '.join(['%s'] * len(saved))})", values)
        assert code == 1 and found == [{"finding": "seq_gap", "seq": target["seq"], "next_seq": target["seq"] + 1}]
    l2.intact()
    head = l2.cli("head")
    assert head.returncode == 0 and set(json.loads(head.stdout)) == {"seq", "hash", "anchor"}


def test_aud_03_a_rewritten_consistent_chain_is_a_mismatch_with_the_anchor(l2):
    from ifp_common import hashes, keys

    from app import verify

    l2.stored("tick-ingest", "tick.window", fields=WINDOW)
    l2.anchor()
    chain_key = keys.load_secret("chain", "/run/ifp/keys")
    with frozen_chain(l2) as su:
        anchored = su.execute("SELECT max(seq) FROM aud.anchor").fetchone()[0]
        su.row_factory = psycopg.rows.dict_row
        try:
            rows = su.execute(f"SELECT {EVENT_COLUMNS} FROM aud.event WHERE seq >= %s ORDER BY seq", (anchored - 1,)).fetchall()
        finally:
            su.row_factory = psycopg.rows.tuple_row
        originals = [(row["seq"], row["fields"], bytes(row["prev_hash"]), bytes(row["hash"])) for row in rows]
        anchor_hash = su.execute("SELECT hash FROM aud.anchor WHERE seq = %s", (anchored,)).fetchone()[0]
        # Somebody with the chain key changes the anchored event and recomputes every hash after it.
        rows[1]["fields"] = {"window_id": "w-forged"}
        for before, row in zip(rows, rows[1:]):
            row["prev_hash"] = bytes(before["hash"])
            row["hash"] = bytes.fromhex(hashes.chain_hash(chain_key, row["prev_hash"], verify.chain_event(row)))
            su.execute("UPDATE aud.event SET fields = %s, prev_hash = %s, hash = %s WHERE seq = %s",
                       (Jsonb(row["fields"]), row["prev_hash"], row["hash"], row["seq"]))
        code_1, found_1, _ = l2.verify()
        su.execute("UPDATE aud.anchor SET hash = %s WHERE seq = %s", (rows[1]["hash"], anchored))  # the table too
        code_2, found_2, _ = l2.verify()
        su.execute("UPDATE aud.anchor SET hash = %s WHERE seq = %s", (anchor_hash, anchored))
        for seq, fields, prev_hash, row_hash in originals:
            su.execute("UPDATE aud.event SET fields = %s, prev_hash = %s, hash = %s WHERE seq = %s",
                       (Jsonb(fields), prev_hash, row_hash, seq))
    assert code_1 == 1 and found_1 == [{"finding": "anchor_mismatch", "seq": anchored, "between": "anchor_table_and_events"}]
    assert code_2 == 1 and found_2 == [{"finding": "anchor_mismatch", "seq": anchored,
                                        "between": "anchor_table_and_anchor_log"}]
    l2.intact()


def test_tampered_and_truncated_anchor_file_is_found_by_verify(l2):
    path = os.environ["AUDIT_TEST_ANCHOR_FILE"]
    for _ in range(2):
        l2.stored("tick-ingest", "tick.window", fields=WINDOW)
        l2.anchor()
        time.sleep(2.5)
    with frozen_chain(l2):
        with open(path, "rb") as handle:
            original = handle.read()
        lines = original.decode("ascii").splitlines()
        assert len(lines) >= 2
        seq, line_hash, stamp = lines[-2].split(" ")
        last_seq = int(lines[-1].split(" ")[0])
        try:
            forged = "f" if line_hash[0] != "f" else "0"
            changed = lines[:-2] + [f"{seq} {forged}{line_hash[1:]} {stamp}", lines[-1]]
            with open(path, "wb") as handle:  # the test container can rewrite the file; audit-service cannot reach it
                handle.write(("\n".join(changed) + "\n").encode("ascii"))
            code_1, found_1, _ = l2.verify()
            with open(path, "wb") as handle:
                handle.write(("\n".join(lines[:-1]) + "\n").encode("ascii"))  # the last line cut off
            code_2, found_2, _ = l2.verify()
            head = l2.head(ask_anchor=True)
            # Review finding m2: the hash of every line is right, and the file is not what was acknowledged.
            variants = {
                "stamp": lines[:-2] + [f"{seq} {line_hash} 2001-01-01T00:00:00Z", lines[-1]],
                "order": lines[:-2] + [lines[-1], lines[-2]],
                "repeated": lines[:-1] + [lines[-2], lines[-1]],
            }
            found_3 = {}
            for name, changed in variants.items():
                with open(path, "wb") as handle:
                    handle.write(("\n".join(changed) + "\n").encode("ascii"))
                found_3[name] = l2.verify()[1]
        finally:
            with open(path, "wb") as handle:
                handle.write(original)
    assert code_1 == 1 and found_1 == [{"finding": "anchor_mismatch", "seq": int(seq),
                                        "between": "anchor_table_and_anchor_log"}]
    assert code_2 == 1 and found_2 == [{"finding": "anchor_missing", "seq": last_seq, "missing_in": "anchor_log"}]
    assert head["anchor"]["seq"] == last_seq and head["anchor_log"]["seq"] == int(seq)
    assert found_3 == {
        "stamp": [{"finding": "anchor_mismatch", "seq": int(seq), "between": "anchor_table_and_anchor_log"}],
        "order": [{"finding": "anchor_mismatch", "seq": int(seq), "between": "anchor_log_lines", "differs": "order"}],
        "repeated": [{"finding": "anchor_mismatch", "seq": int(seq), "between": "anchor_log_lines",
                      "differs": "repeated"}],
    }
    l2.intact()


# ------------------------------------------------------------------ concurrent writers (AUD-20, AUD-21; case 2)


def test_aud_20_case_02_writers_in_several_processes_on_two_instances_make_one_chain(l2):
    tag = "b_" + os.urandom(16).hex()
    urls = [os.environ["AUDIT_TEST_URL"], os.environ["AUDIT_TEST_URL_B"]]
    start_at = time.time() + 3.0
    writers = [subprocess.Popen([sys.executable, "/app/tests/l2_writer.py", urls[number % 2], "25", tag, str(start_at)],
                                cwd="/app", stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
               for number in range(6)]
    outputs = [writer.communicate(timeout=300) for writer in writers]
    assert [writer.returncode for writer in writers] == [0] * 6, outputs
    seqs = [int(seq) for out, _ in outputs for seq in out.split()]
    assert len(seqs) == 150 and len(set(seqs)) == 150  # every event got a place of its own
    in_db = l2.sql("SELECT seq, service FROM aud.event WHERE build_id = %s ORDER BY seq", (tag,))
    assert [row[0] for row in in_db] == sorted(seqs)
    # One order, no fork: seq has no gap, and every event names the hash of the one before it.
    count, top, bottom = l2.sql("SELECT count(*), max(seq), min(seq) FROM aud.event")[0]
    assert (bottom, count) == (1, top)
    assert l2.sql("SELECT count(*) FROM aud.event e JOIN aud.event p ON p.seq = e.seq - 1 "
                  "WHERE e.prev_hash <> p.hash")[0][0] == 0
    # The writers really ran at the same moment: the places of different processes overlap.
    spans = [(min(part), max(part)) for part in ([int(seq) for seq in out.split()] for out, _ in outputs)]
    overlapping = sum(1 for a in spans for b in spans if a is not b and a[0] < b[1] and b[0] < a[1])
    assert overlapping >= 6, spans
    assert {row[1] for row in in_db} == {"projection-builder", "registry-api"}
    l2.intact()


def test_aud_21_two_instances_started_together_applied_the_migrations_once(l2):
    su = l2.superuser()
    assert su.execute("SELECT version, name FROM aud.schema_migration ORDER BY version").fetchall() \
        == [("0001", "0001_trail.sql"), ("0002", "0002_erasure_scrub.sql")]
    starts = su.execute("SELECT count(*) FROM aud.event WHERE event_type = 'release.loaded' "
                        "AND service = 'audit-service'").fetchone()[0]
    assert starts >= 2  # both instances started and wrote their own release.loaded
    both = [l2, l2.other(os.environ["AUDIT_TEST_URL_B"])]
    for one in both:
        ready = one.request("GET", "/readyz")
        assert ready.status_code == 200 and ready.json()["checks"] == {"audit_db": True, "anchor": True, "chain_tail": True}
    stored = both[1].stored("tick-ingest", "tick.window", fields=WINDOW)
    assert both[0].seen(stored["event_id"])["seq"] == stored["seq"]  # written through one, read through the other
    both[1].close()


def test_m6_migrations_do_not_wait_for_the_chain_lock(l2):
    """Review finding m6: the migrations used the lock every append takes. An instance that
    started while others wrote without pause waited for it (measured by the review: 147 s)."""
    from app import service
    from app.config import load_settings

    settings = load_settings()
    applied = []
    with frozen_chain(l2):   # the chain lock is held, as by writers that never pause
        worker = threading.Thread(target=lambda: applied.append(service.migrate_database(settings)), daemon=True)
        worker.start()
        worker.join(30)
        finished = not worker.is_alive()
    worker.join(120)
    assert finished and applied == [[]]   # at once, and nothing was left to apply


# ------------------------------------------------------------------ memory (review M3)

MEGABYTE = 1024 * 1024


def post_body(l2, token, body: bytes, tries: int = 90):
    """POST /v1/events with these bytes; a 503 with Retry-After is tried again."""
    busy = 0
    for _ in range(tries):
        response = l2.call("ask-service", "POST", "/v1/events", content=body, session=token,
                           headers={"Content-Type": "application/json"})
        if response.status_code != 503:
            break
        assert l2.code(response) == (503, "audit_unavailable") and response.headers["retry-after"] == "1"
        busy += 1
        time.sleep(1)
    return response, busy


def test_m3_three_events_of_the_largest_size_at_once_do_not_end_the_service(l2):
    """Review finding M3: three events of the largest size at the same moment took more than
    the 160 MiB of the container; without swap the kernel ended it. Here the containers have
    no swap (compose.test.yaml); checks/l2.sh reads their memory counters after the tests."""
    def question(texts) -> bytes:
        return json.dumps({"event_type": "question.received",
                           "payloads": [{"kind": "question", "text": text} for text in texts]},
                          ensure_ascii=False).encode("utf-8")

    # 16 payloads of 1 MiB, each character written as an escape: the largest body the
    # service reads (32 MiB). Parsing one takes about 72 MiB.
    largest = question(["\n" * MEGABYTE] * 16)
    assert 32 * MEGABYTE < len(largest) < 33 * MEGABYTE
    results = []
    tokens = [l2.creds.session()[0] for _ in range(3)]
    assert l2.request("GET", "/healthz").status_code == 200

    def post(token):
        results.append(post_body(l2, token, largest))

    workers = [threading.Thread(target=post, args=(token,), daemon=True) for token in tokens]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(300)
    assert [response.status_code for response, _ in results] == [201, 201, 201], [r.text[:200] for r, _ in results]
    assert len({response.json()["event_id"] for response, _ in results}) == 3
    assert l2.request("GET", "/healthz").status_code == 200

    # Text outside the Basic Multilingual Plane takes four bytes per character in memory and
    # seven times the body while it is decoded: the largest event of such text does not fit
    # into the memory of this service and is refused; ten payloads of it fit.
    emoji = "\U0001F600" * (MEGABYTE // 4)                      # 1 MiB of bytes
    token = l2.creds.session()[0]
    refused, _ = post_body(l2, token, question([emoji] * 16))
    assert l2.code(refused) == (413, "payload_too_large")
    stored, _ = post_body(l2, token, question([emoji] * 10))
    assert stored.status_code == 201, stored.text[:200]
    assert l2.sql("SELECT count(*), sum(byte_length) FROM aud.payload WHERE event_id = %s",
                  (stored.json()["event_id"],)) == [(10, 10 * MEGABYTE)]
    # A body of very many values (2 MiB of empty objects, about 180 MiB to parse) is refused.
    dense = b'{"event_type": "question.received", "fields": {"more": [' + b"{}," * 700000 + b"{}]}}"
    refused, _ = post_body(l2, token, dense)
    assert l2.code(refused) == (413, "payload_too_large")
    for url in (os.environ["AUDIT_TEST_URL"], os.environ["AUDIT_TEST_URL_B"]):
        other = l2.other(url)
        assert other.request("GET", "/readyz").status_code == 200
        other.close()
    l2.intact()
