"""The steward load sequence, the load stamp and the drain (NSS-30 to NSS-41 in
docs/test-plans/neo4j-supervisor-steward.md). Neo4j is the fake process and a fake driver whose
graph answers the stamp check; the real sequence runs at L2 (steward/l2).
"""

from __future__ import annotations

import json
import os
import threading
import time
import unittest

from support import ALLWALLS_ENV, FakeProcess, StampDriver, Supervisor, environment, write_copy


def graph_of(stamp: dict, role: str | None = None) -> StampDriver:
    return StampDriver([{"role": role or stamp["role"], "load_id": stamp["load_id"], "loaded_at": stamp["loaded_at"]}],
                       stamp["node_count"], stamp["relationship_count"])


class LoadSequence(unittest.TestCase):
    def test_a_new_copy_is_loaded_in_order_and_served(self):  # NSS-30
        with Supervisor() as sup:
            folder, stamp = write_copy(sup.load_dir)
            sup.driver = graph_of(stamp)
            sup.instance.driver_factory = lambda pw: sup.driver
            sup.instance.step()
            snap = sup.instance.snapshot()
            self.assertEqual(snap["state"], "ready", snap)
            self.assertEqual(snap["load"]["load_id"], stamp["load_id"])
            self.assertEqual(sup.process.steps, ["wipe", "import", "password", "start_rw", "wait", "stop",
                                                 "start_ro", "wait"])
            self.assertTrue(sup.process.read_only, "served read-only (the second start)")
            texts = sup.driver.texts()
            self.assertTrue(any(t.startswith("CREATE INDEX steward_issuer_id") for t in texts))
            self.assertIn("CALL db.awaitIndexes(300)", texts)
            self.assertFalse(os.path.exists(folder), "the CSV files are deleted after the load")
            with open(os.path.join(sup.load_dir, "status.json"), encoding="utf-8") as handle:
                status = json.load(handle)
            self.assertEqual((status["state"], status["load"]["load_id"], status["instance"]), ("ready", stamp["load_id"], "a"))

    def test_a_copy_stamped_by_the_other_loader_is_refused(self):  # NSS-31
        with Supervisor() as sup:
            folder, stamp = write_copy(sup.load_dir, role="steward_allwalls")
            sup.instance.step()
            snap = sup.instance.snapshot()
            self.assertEqual((snap["state"], snap["reason"]), ("empty", "stamp_role_not_own"))
            self.assertEqual(sup.process.steps, [], "nothing imported")
            self.assertFalse(os.path.exists(folder))
            sup.instance.step()
            self.assertEqual(sup.process.steps, [], "not tried again")
        with Supervisor(mode_env=ALLWALLS_ENV) as sup:
            write_copy(sup.load_dir, role="steward_ro", target="b")
            sup.instance.step()
            self.assertEqual(sup.instance.snapshot()["reason"], "stamp_role_not_own")

    def test_the_graph_stamp_must_name_the_own_role(self):  # NSS-32
        with Supervisor() as sup:
            _, stamp = write_copy(sup.load_dir)
            sup.driver = graph_of(stamp, role="steward_allwalls")
            sup.instance.driver_factory = lambda pw: sup.driver
            sup.instance.step()
            snap = sup.instance.snapshot()
            self.assertEqual((snap["state"], snap["reason"]), ("failed", "graph_stamp_role"))
            self.assertIn("wipe", sup.process.steps[-1:], "the half copy is deleted")
            self.assertFalse(sup.process.running)

    def test_the_graph_counts_must_match(self):  # NSS-33
        with Supervisor() as sup:
            _, stamp = write_copy(sup.load_dir)
            sup.driver = StampDriver([{"role": "steward_ro", "load_id": stamp["load_id"], "loaded_at": stamp["loaded_at"]}],
                                     stamp["node_count"] + 1, stamp["relationship_count"])
            sup.instance.driver_factory = lambda pw: sup.driver
            sup.instance.step()
            self.assertEqual(sup.instance.snapshot()["reason"], "graph_counts")

    def test_stamp_file_checks(self):  # NSS-34
        cases = {
            "stamp_checksum": dict(tamper="n_issuer.csv"),
            "stamp_target": dict(target="b"),
            "stamp_cell": dict(cell="us"),
        }
        for rule, kwargs in cases.items():
            with self.subTest(rule), Supervisor() as sup:
                write_copy(sup.load_dir, **kwargs)
                sup.instance.step()
                self.assertEqual(sup.instance.snapshot()["reason"], rule)
                self.assertEqual(sup.process.steps, [])

    def test_an_incomplete_copy_is_not_touched(self):  # NSS-35
        with Supervisor() as sup:
            folder, _ = write_copy(sup.load_dir, complete=False)
            sup.instance.step()
            self.assertEqual(sup.process.steps, [])
            self.assertTrue(os.path.isdir(folder))

    def test_a_failed_step_leaves_no_copy_and_the_next_copy_loads(self):  # NSS-36
        with Supervisor(process=FakeProcess(fail_at="import")) as sup:
            folder, stamp = write_copy(sup.load_dir, load_id="ld_20261225T120000Z_0000000a")
            sup.instance.step()
            snap = sup.instance.snapshot()
            self.assertEqual((snap["state"], snap["reason"], snap["load"]), ("failed", "import", None))
            self.assertFalse(os.path.exists(folder))
            sup.process.fail_at = None
            _, second = write_copy(sup.load_dir, load_id="ld_20261225T130000Z_0000000b")
            sup.driver = graph_of(second)
            sup.instance.driver_factory = lambda pw: sup.driver
            sup.instance.step()
            self.assertEqual(sup.instance.snapshot()["state"], "ready")

    def test_an_older_copy_is_never_loaded_over_a_newer_one(self):  # NSS-37
        with Supervisor() as sup:
            _, stamp = write_copy(sup.load_dir, load_id="ld_20261225T130000Z_0000000b")
            sup.driver = graph_of(stamp)
            sup.instance.driver_factory = lambda pw: sup.driver
            sup.instance.step()
            steps = list(sup.process.steps)
            write_copy(sup.load_dir, load_id="ld_20261225T120000Z_0000000a")
            sup.instance.step()
            self.assertEqual(sup.process.steps, steps)
            self.assertEqual(sup.instance.snapshot()["load"]["load_id"], stamp["load_id"])

    def test_a_dead_server_makes_the_instance_failed(self):  # NSS-38
        with Supervisor() as sup:
            sup.make_ready()
            sup.process.running = False
            sup.instance.step()
            snap = sup.instance.snapshot()
            self.assertEqual((snap["state"], snap["reason"]), ("failed", "server_stopped"))


class Drain(unittest.TestCase):
    def test_a_reload_waits_for_running_queries(self):  # NSS-39
        with Supervisor() as sup:
            sup.make_ready()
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
            closer = threading.Timer(0.5, released.set)
            closer.start()
            sup.instance.drain()
            order.append("drained")
            worker.join()
            self.assertEqual(order, ["query started", "query ended", "drained"])
            with sup.instance.admitted() as held:
                self.assertIsNone(held, "no new query while draining")

    def test_the_drain_has_a_bound(self):  # NSS-40
        with Supervisor({"STEWARD_DRAIN_SECONDS": "1"}) as sup:
            sup.make_ready()
            with sup.instance._lock:
                sup.instance.in_flight = 1          # a query that never ends
            started = time.monotonic()
            sup.instance.drain()
            self.assertLess(time.monotonic() - started, 3)


class SettingsPairs(unittest.TestCase):
    def test_mode_and_identity_go_together(self):  # NSS-41
        from ifp_common.settings import SettingsError, load
        from steward.settings import Settings

        for env in ({"IFP_SERVICE": "neo4j-steward-allwalls-a"},                       # wrong mode
                    {"IFP_SERVICE": "neo4j-steward-c"}, {"IFP_SERVICE": "ontop-steward"},
                    {"SUPERVISOR_MODE": "slot"}, {"IFP_CELL": "global", "IFP_REGION": "GLOBAL"},
                    {"STEWARD_QUERY_TIMEOUT_SECONDS": "61"}, {"STEWARD_ROW_CAP": "0"}):
            values = {"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "neo4j-steward-a", "SUPERVISOR_MODE": "steward"}
            values.update(env)
            with self.subTest(env), environment(values):
                with self.assertRaises(SettingsError):
                    load(Settings)
        with environment({"IFP_CELL": "us", "IFP_REGION": "US", "IFP_SERVICE": "neo4j-steward-allwalls-b",
                          "SUPERVISOR_MODE": "steward-allwalls"}):
            settings = load(Settings)
            self.assertEqual((settings.role, settings.instance), ("steward_allwalls", "b"))
            self.assertEqual(settings.session_audiences, ("neo4j-steward-allwalls", "ontop-steward-allwalls"))


class Conf(unittest.TestCase):
    def test_the_steward_configuration(self):  # NSS-42
        import tempfile

        from steward.neo4j_process import write_conf

        base = os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "deploy", "images", "neo4j-slot", "neo4j.conf")
        if not os.path.isfile(base):
            base = "/opt/ifp/neo4j-slot/neo4j.conf"
        with tempfile.TemporaryDirectory() as tmp:
            path = write_conf(base, os.path.join(tmp, "conf"), heap_mb=512, pagecache_mb=64, tx_memory_mb=128,
                              timeout_seconds=20, read_only=True, plugins_dir=os.path.join(tmp, "no-plugins"))
            with open(path, encoding="utf-8") as handle:
                lines = [line for line in handle.read().splitlines() if line and not line.startswith("#")]
        keys = [line.split("=", 1)[0] for line in lines if not line.startswith("server.jvm.additional")]
        self.assertEqual(len(keys), len(set(keys)), "no key twice (strict validation)")
        conf = dict(line.split("=", 1) for line in lines if not line.startswith("server.jvm.additional"))
        self.assertEqual(conf["server.databases.read_only"], "neo4j")
        self.assertEqual(conf["db.transaction.timeout"], "25s")
        self.assertEqual(conf["db.memory.transaction.max"], "128m")
        self.assertEqual(conf["db.logs.query.enabled"], "OFF")
        self.assertEqual(conf["db.logs.query.parameter_logging_enabled"], "false")
        self.assertEqual(conf["server.bolt.listen_address"], "127.0.0.1:7687")
        self.assertEqual(conf["server.http.enabled"], "false")
        self.assertEqual(conf["dbms.security.procedures.allowlist"], "ifp.none")
        self.assertNotIn("dbms.security.procedures.unrestricted", conf)
        self.assertTrue(conf["server.directories.plugins"].endswith("no-plugins"))
        self.assertNotIn("gds", " ".join(lines))


if __name__ == "__main__":
    unittest.main()
