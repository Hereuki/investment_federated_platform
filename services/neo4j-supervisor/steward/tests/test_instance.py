"""The steward load sequence, the load stamp and the drain, at L1 (docs/test-plans/neo4j-supervisor.md:
the L1 halves of ONT-49 to ONT-52; the real sequence on Neo4j is the L2 of steward/l2). Neo4j is
the fake process and a fake driver whose graph answers the stamp check.
"""

from __future__ import annotations

import os
import threading
import time
import unittest

from support import ALLWALLS_ENV, FakeProcess, StampDriver, Supervisor, environment, write_copy


def graph_of(stamp: dict, role: str | None = None, **changes) -> StampDriver:
    row = {"role": role or stamp["role"], "loaded_at": stamp["loaded_at"], "batch": stamp["batch"],
           "recorded_up_to": stamp["recorded_up_to"]}
    row.update(changes)
    return StampDriver([row], dict(stamp["row_counts"]))


def use(sup, driver):
    sup.driver = driver
    sup.instance.driver_factory = lambda pw: driver


class LoadSequence(unittest.TestCase):
    def test_ont52_a_new_copy_is_loaded_in_order_and_served(self):
        with Supervisor() as sup:
            folder, stamp = write_copy(sup.copy_dir)
            use(sup, graph_of(stamp))
            sup.instance.step()
            snap = sup.instance.snapshot()
            self.assertEqual((snap["state"], snap["load_step"], snap["reason"]), ("ready", 7, None), snap)
            self.assertEqual(snap["load_stamp"], {k: stamp[k] for k in ("role", "loaded_at", "batch", "recorded_up_to")})
            self.assertEqual(sup.process.steps, ["wipe", "import", "password", "start_rw", "wait", "stop",
                                                 "start_ro", "wait"])
            self.assertTrue(sup.process.read_only, "served read-only (the second start)")
            labels = sorted(label for label, _ in sup.process.imported[1])
            self.assertEqual(labels, ["Fund", "Issuer", "LoadStamp"])
            self.assertEqual(sup.process.imported[2], [("SUPPLIES_TO", "rels_SUPPLIES_TO.csv")])
            texts = sup.driver.texts()
            self.assertTrue(any(t.startswith("CREATE INDEX steward_issuer_id") for t in texts))
            self.assertIn("CALL db.awaitIndexes(300)", texts)
            self.assertIn("MATCH (a)-[r]->(b) SET r._start = a.id, r._end = b.id", texts)
            self.assertTrue(os.path.isdir(folder), "the copy volume is read-only: the copy stays")
            sup.instance.step()
            self.assertEqual(sup.process.steps.count("import"), 1, "the same copy is not loaded twice")

    def test_ont50_a_copy_stamped_by_the_other_role_is_refused(self):
        with Supervisor() as sup:
            sup.make_ready(loaded_at="2026-12-25T11:00:00Z")
            write_copy(sup.copy_dir, role="steward_allwalls")
            sup.instance.step()
            snap = sup.instance.snapshot()
            self.assertEqual((snap["state"], snap["reason"], snap["load_stamp"]), ("failed", "copy_role_mismatch", None))
            self.assertNotIn("import", sup.process.steps, "nothing imported")
            self.assertFalse(sup.process.running, "the copy held before is not served either")
            self.assertEqual(sup.client.get("/readyz").status_code, 503)
            self.assertEqual(sup.query().status_code, 503)
            sup.instance.step()
            self.assertNotIn("import", sup.process.steps, "not tried again")
        with Supervisor(mode_env=ALLWALLS_ENV) as sup:
            write_copy(sup.copy_dir, role="steward_ro")
            sup.instance.step()
            self.assertEqual(sup.instance.snapshot()["reason"], "copy_role_mismatch")

    def test_the_graph_stamp_must_equal_the_file(self):
        for changes in ({"role": "steward_allwalls"}, {"batch": "bat_" + "2" * 32}, {"loaded_at": "2026-12-25T12:00:01Z"}):
            with self.subTest(changes), Supervisor() as sup:
                _, stamp = write_copy(sup.copy_dir)
                use(sup, graph_of(stamp, **changes))
                sup.instance.step()
                snap = sup.instance.snapshot()
                self.assertEqual((snap["state"], snap["reason"]), ("failed", "stamp_check_failed"))
                self.assertFalse(sup.process.running, "the half copy is not served")
                self.assertEqual(sup.process.steps[-1], "wipe")

    def test_the_row_counts_must_match(self):
        with Supervisor() as sup:
            _, stamp = write_copy(sup.copy_dir)
            driver = graph_of(stamp)
            driver.counts["Issuer"] = 3
            use(sup, driver)
            sup.instance.step()
            self.assertEqual(sup.instance.snapshot()["reason"], "stamp_check_failed")

    def test_an_unknown_file_in_the_copy_refuses_it(self):
        with Supervisor() as sup:
            write_copy(sup.copy_dir, extra_file="evil.sh")
            sup.instance.step()
            self.assertEqual(sup.instance.snapshot()["reason"], "stamp_check_failed")
            self.assertNotIn("import", sup.process.steps)

    def test_an_incomplete_copy_is_not_touched(self):
        with Supervisor() as sup:
            write_copy(sup.copy_dir, complete=False)
            sup.instance.step()
            self.assertEqual(sup.process.steps, [])
            self.assertEqual(sup.instance.snapshot()["state"], "idle")

    def test_a_failed_step_leaves_no_copy_and_the_next_copy_loads(self):
        with Supervisor(process=FakeProcess(fail_at="import")) as sup:
            write_copy(sup.copy_dir, loaded_at="2026-12-25T12:00:00Z")
            sup.instance.step()
            snap = sup.instance.snapshot()
            self.assertEqual((snap["state"], snap["reason"], snap["load_stamp"]), ("failed", "load_failed", None))
            sup.process.fail_at = None
            _, second = write_copy(sup.copy_dir, loaded_at="2026-12-25T13:00:00Z")
            use(sup, graph_of(second))
            sup.instance.step()
            self.assertEqual(sup.instance.snapshot()["state"], "ready")

    def test_an_older_copy_is_never_loaded_over_a_newer_one(self):
        with Supervisor() as sup:
            sup.make_ready(loaded_at="2026-12-25T13:00:00Z")
            write_copy(sup.copy_dir, loaded_at="2026-12-25T12:00:00Z")
            sup.instance.step()
            self.assertEqual(sup.process.steps, [])

    def test_a_dead_server_makes_the_instance_failed(self):
        with Supervisor() as sup:
            sup.make_ready()
            sup.process.running = False
            sup.instance.step()
            snap = sup.instance.snapshot()
            self.assertEqual((snap["state"], snap["reason"]), ("failed", "child_exited"))

    def test_the_stamp_is_checked_again_while_ready(self):
        with Supervisor() as sup:
            stamp = sup.make_ready()
            use(sup, StampDriver([], {}))            # the :LoadStamp is gone
            with sup.instance._lock:
                sup.instance.driver = sup.driver
            sup.instance._next_check = 0
            sup.instance.step()
            self.assertEqual(sup.instance.snapshot()["reason"], "stamp_check_failed")
            self.assertTrue(stamp)


class Drain(unittest.TestCase):
    def test_ont51_a_reload_waits_for_running_queries(self):
        with Supervisor() as sup:
            sup.make_ready(loaded_at="2026-12-25T11:00:00Z")
            order = []
            released = threading.Event()

            def query():
                with sup.instance.admitted() as held:
                    self.assertIsNotNone(held)
                    order.append("query started")
                    released.wait(5)
                    order.append("query ended")

            worker = threading.Thread(target=query)
            worker.start()
            time.sleep(0.2)
            seen = []
            threading.Timer(0.3, lambda: seen.append(sup.instance.snapshot()["state"])).start()
            threading.Timer(0.6, released.set).start()
            _, stamp = write_copy(sup.copy_dir)
            use(sup, graph_of(stamp))
            sup.instance.step()
            worker.join()
            self.assertEqual(order, ["query started", "query ended"])
            self.assertEqual(seen, ["draining"])
            self.assertEqual(sup.instance.snapshot()["state"], "ready")

    def test_no_new_query_while_draining(self):
        with Supervisor() as sup:
            sup.make_ready()
            with sup.instance._lock:
                sup.instance.state = "draining"
            with sup.instance.admitted() as held:
                self.assertIsNone(held)
            self.assertEqual(sup.query().json()["error"]["code"], "slot_not_ready")

    def test_the_drain_has_a_bound(self):
        with Supervisor({"QUERY_TIMEOUT_SECONDS": "1", "RUN_MARGIN_SECONDS": "1"}) as sup:
            sup.make_ready()
            with sup.instance._lock:
                sup.instance.in_flight = 1          # a query that never ends
            started = time.monotonic()
            sup.instance.drain()
            self.assertLess(time.monotonic() - started, 4)


class SettingsPairs(unittest.TestCase):
    def test_ont49_mode_role_and_identity_go_together(self):
        from ifp_common.settings import SettingsError, load
        from steward.settings import Settings

        base = {"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "neo4j-steward-a", "NEO4J_MODE": "steward",
                "STEWARD_COPY_ROLE": "steward_ro", "STEWARD_INSTANCE": "a"}
        for env in ({"STEWARD_COPY_ROLE": "steward_allwalls"}, {"IFP_SERVICE": "neo4j-slot-03"},
                    {"IFP_SERVICE": "neo4j-steward-allwalls-a"}, {"IFP_SERVICE": "neo4j-steward-b"},
                    {"STEWARD_INSTANCE": "c"}, {"NEO4J_MODE": "slot"}, {"IFP_CELL": "global", "IFP_REGION": "GLOBAL"},
                    {"QUERY_TIMEOUT_SECONDS": "61"}, {"STEWARD_ROW_LIMIT": "0"}):
            values = dict(base, **env)
            with self.subTest(env), environment(values):
                with self.assertRaises(SettingsError):
                    load(Settings)
        with environment({"IFP_CELL": "us", "IFP_REGION": "US", "IFP_SERVICE": "neo4j-steward-allwalls-b",
                          "NEO4J_MODE": "steward-allwalls", "STEWARD_COPY_ROLE": "steward_allwalls",
                          "STEWARD_INSTANCE": "b"}):
            settings = load(Settings)
            self.assertEqual((settings.role, settings.instance, settings.session_audience),
                             ("steward_allwalls", "b", "neo4j-steward-allwalls"))
            self.assertEqual((settings.copy_dir, settings.slot_data_dir, settings.neo4j_heap_mb,
                              settings.steward_tx_memory_mb), ("/run/ifp/copy", "/slot", 512, 256))

    def test_bad_settings_exit_2(self):
        from steward import __main__ as entry

        with environment({"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "neo4j-steward-a",
                          "NEO4J_MODE": "steward", "STEWARD_COPY_ROLE": "steward_allwalls", "STEWARD_INSTANCE": "a"}):
            self.assertEqual(entry.main(), 2)


class Conf(unittest.TestCase):
    def test_the_steward_configuration(self):
        import tempfile

        from steward.neo4j_process import write_conf

        base = os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "deploy", "images", "neo4j-slot", "neo4j.conf")
        if not os.path.isfile(base):
            base = "/opt/ifp/neo4j-slot/neo4j.conf"
        with tempfile.TemporaryDirectory() as tmp:
            path = write_conf(base, os.path.join(tmp, "conf"), heap_mb=512, pagecache_mb=64, tx_memory_mb=256,
                              timeout_seconds=20, read_only=True, plugins_dir=os.path.join(tmp, "no-plugins"))
            with open(path, encoding="utf-8") as handle:
                lines = [line for line in handle.read().splitlines() if line and not line.startswith("#")]
        keys = [line.split("=", 1)[0] for line in lines if not line.startswith("server.jvm.additional")]
        self.assertEqual(len(keys), len(set(keys)), "no key twice (strict validation)")
        conf = dict(line.split("=", 1) for line in lines if not line.startswith("server.jvm.additional"))
        self.assertEqual(conf["server.databases.read_only"], "neo4j")
        self.assertEqual(conf["db.transaction.timeout"], "25s")
        self.assertEqual(conf["db.memory.transaction.max"], "256m")
        self.assertEqual(conf["db.logs.query.enabled"], "OFF")
        self.assertEqual(conf["db.logs.query.parameter_logging_enabled"], "false")
        self.assertEqual(conf["server.bolt.listen_address"], "127.0.0.1:7687")
        self.assertEqual(conf["server.http.enabled"], "false")
        self.assertEqual(conf["dbms.security.procedures.allowlist"], "ifp.none")
        self.assertNotIn("dbms.security.procedures.unrestricted", conf)
        self.assertTrue(conf["server.directories.plugins"].endswith("no-plugins"), "GDS is not loaded")
        self.assertNotIn("gds", " ".join(lines))


class SetPasswordTest(unittest.TestCase):
    def test_a_password_that_starts_with_a_dash_follows_the_end_of_options(self):
        """ONT-88 (steward half; the slot half: tests/test_supervisor.py, LoadSequence).
        token_urlsafe can start a password with "-": neo4j-admin would read it as an option
        (usage text, exit 64), so the password always follows "--" (found at the integration gate,
        on the slot supervisor's identical call)."""
        import subprocess
        import tempfile
        from unittest import mock

        from steward.neo4j_process import Neo4jProcess

        seen = []

        def fake_run(args, **kwargs):
            seen.append(args)
            return subprocess.CompletedProcess(args, 0)

        with tempfile.TemporaryDirectory() as folder, mock.patch("subprocess.run", fake_run):
            process = Neo4jProcess(folder, heap_mb=256, pagecache_mb=64, tx_memory_mb=64, timeout_seconds=20,
                                   import_heap_mb=256, admin_bin="neo4j-admin")
            process.set_password("-Abc_def")
        self.assertEqual(seen, [["neo4j-admin", "dbms", "set-initial-password", "--", "-Abc_def"]])


class DriverTest(unittest.TestCase):
    def test_the_driver_asks_for_no_server_notifications(self):
        """The branch 54 gate (JWL-08): the stamp check every NEO4J_CHECK_SECONDS names labels a copy
        may not hold, and the driver logged each server notification as a warning after the banner.
        The driver is opened as the slot's supervisor opens it: notifications off."""
        import sys
        import types
        from unittest import mock

        from steward import instance

        seen = {}

        def driver(uri, **kwargs):
            seen.update(kwargs, uri=uri)
            return object()

        fake = types.SimpleNamespace(GraphDatabase=types.SimpleNamespace(driver=driver))
        with mock.patch.dict(sys.modules, {"neo4j": fake}):
            instance.default_driver("pw")
        self.assertEqual(seen["notifications_min_severity"], "OFF")
        self.assertEqual(seen["uri"], "bolt://127.0.0.1:7687")


if __name__ == "__main__":
    unittest.main()
