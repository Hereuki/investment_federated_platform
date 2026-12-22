"""Unit tests of the Ontop supervisor (skeleton). Standard library only:

    python -m unittest discover -s /opt/ifp/tests -v

The case numbers are those of TESTPLAN.md.
"""

import http.client
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile

sys.path.insert(0, "/opt/ifp")

from supervisor import assignment, log, server, settings  # noqa: E402

SLOT_ENV = {"IFP_SERVICE": "ontop-slot-03", "IFP_CELL": "eu", "ONTOP_MODE": "slot", "SLOT_NO": "03", "SLOT_DIR": "/run/ifp/slot"}
BUILD = "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class RunningSupervisor:
    def __init__(self, env=None):
        merged = dict(SLOT_ENV)
        merged.update(env or {})
        merged["ONTOP_SUPERVISOR_PORT"] = str(free_port())
        self.settings = settings.load(merged)
        self.log = io.StringIO()
        log.setup(self.settings.service, self.settings.cell, "info", stream=self.log)
        self.httpd = server.make_server(self.settings, host="127.0.0.1")
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.httpd.shutdown()
        self.httpd.server_close()
        log.setup("ontop", "", "info", stream=None)

    def call(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.settings.port, timeout=5)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        return response.status, dict((k.lower(), v) for k, v in response.getheaders()), raw


class HealthTests(unittest.TestCase):
    def test_01_healthz_answers_200_with_exactly_three_fields(self):
        with RunningSupervisor() as sup:
            status, headers, raw = sup.call("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw), {"status": "ok", "service": "ontop-slot-03", "cell": "eu"})
        self.assertEqual(headers["content-type"], "application/json")

    READY = {"status": "ready", "checks": {"assignment": True, "endpoint": True}}

    def write(self, folder, document):
        with open(os.path.join(folder, "assignment.json"), "w", encoding="utf-8") as handle:
            handle.write(document if isinstance(document, str) else json.dumps(document))

    def test_02_an_empty_slot_is_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            with RunningSupervisor({"SLOT_DIR": folder}) as sup:
                status, _, raw = sup.call("GET", "/readyz")
                self.assertEqual((status, json.loads(raw)), (200, self.READY))
                # An assignment file that says "idle" is an empty slot too.
                self.write(folder, {"version": 1, "generation": 18, "slot_no": 3, "state": "idle"})
                status, _, raw = sup.call("GET", "/readyz")
                self.assertEqual((status, json.loads(raw)), (200, self.READY))

    def test_02b_a_slot_with_a_broken_assignment_file_is_not_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            with RunningSupervisor({"SLOT_DIR": folder}) as sup:
                self.write(folder, "{not json")  # written after the start: seen all the same
                status, _, raw = sup.call("GET", "/readyz")
                self.assertEqual(status, 503)
                self.assertEqual(json.loads(raw), {"status": "not_ready", "checks": {"assignment": False, "endpoint": False}})
                status, _, raw = sup.call("POST", "/v1/sparql", body=b"")
                self.assertEqual((status, json.loads(raw)["error"]["code"]), (503, "slot_not_ready"))
                env = dict(os.environ, ONTOP_SUPERVISOR_PORT=str(sup.settings.port))
                self.assertEqual(subprocess.run([sys.executable, "/opt/ifp/supervisor/healthcheck.py"], env=env).returncode, 1)

    def test_02c_the_skeleton_cannot_serve_an_assigned_build(self):
        document = {"version": 1, "generation": 17, "slot_no": 3, "state": "assigned", "build_id": BUILD}
        with tempfile.TemporaryDirectory() as folder:
            self.write(folder, document)
            with RunningSupervisor({"SLOT_DIR": folder}) as sup:
                status, _, raw = sup.call("GET", "/readyz")
                self.assertEqual(status, 503)
                self.assertEqual(json.loads(raw), {"status": "not_ready", "checks": {"assignment": True, "endpoint": False}})
                status, _, raw = sup.call("GET", "/healthz")
                self.assertEqual(status, 200)  # the supervisor itself listens

    def test_03_healthy_in_steward_modes_too(self):
        for mode, service in (("steward", "ontop-steward"), ("steward-allwalls", "ontop-steward-allwalls")):
            env = {"ONTOP_MODE": mode, "IFP_SERVICE": service, "SLOT_NO": "", "SLOT_DIR": ""}
            with RunningSupervisor(env) as sup:
                status, _, raw = sup.call("GET", "/healthz")
                ready_status, _, ready_raw = sup.call("GET", "/readyz")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(raw)["service"], service)
            # No Ontop process runs, so no check is claimed: 200 with an empty list.
            self.assertEqual((ready_status, json.loads(ready_raw)), (200, {"status": "ready", "checks": {}}))

    def test_04_health_check_script_passes_and_fails(self):
        script = "/opt/ifp/supervisor/healthcheck.py"
        with RunningSupervisor() as sup:
            env = dict(os.environ, ONTOP_SUPERVISOR_PORT=str(sup.settings.port))
            self.assertEqual(subprocess.run([sys.executable, script], env=env).returncode, 0)
        env = dict(os.environ, ONTOP_SUPERVISOR_PORT=str(free_port()))
        self.assertEqual(subprocess.run([sys.executable, script], env=env).returncode, 1)

    def test_05_request_id_is_echoed_or_made(self):
        with RunningSupervisor() as sup:
            given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
            _, headers, _ = sup.call("GET", "/healthz", headers={"X-IFP-Request-Id": given})
            self.assertEqual(headers["x-ifp-request-id"], given)
            _, headers, _ = sup.call("GET", "/healthz", headers={"X-IFP-Request-Id": "not-an-id"})
            self.assertRegex(headers["x-ifp-request-id"], r"^[0-9a-f]{32}$")
            _, headers, _ = sup.call("GET", "/healthz")
            self.assertRegex(headers["x-ifp-request-id"], r"^[0-9a-f]{32}$")


class NoBuildTests(unittest.TestCase):
    EXPECTED = {"error": {"code": "slot_idle", "message": server.SLOT_IDLE_MESSAGE, "audit_ref": None}}

    NOT_BUILT = {"error": {"code": "not_implemented", "message": server.NOT_IMPLEMENTED_MESSAGE, "audit_ref": None}}

    def test_10_a_query_on_an_empty_slot_is_503_slot_idle(self):
        with RunningSupervisor() as sup:
            for path in ("/v1/sparql", "/v1/sparql?x=1"):
                status, headers, raw = sup.call("POST", path, body=b"")
                self.assertEqual(status, 503, path)
                self.assertEqual(json.loads(raw), self.EXPECTED, path)
                self.assertEqual(headers["content-type"], "application/json")

    def test_10b_a_query_on_a_steward_endpoint_is_503_slot_not_ready(self):
        env = {"ONTOP_MODE": "steward", "IFP_SERVICE": "ontop-steward", "SLOT_NO": "", "SLOT_DIR": ""}
        with RunningSupervisor(env) as sup:
            status, _, raw = sup.call("POST", "/v1/sparql", body=b"")
        self.assertEqual((status, json.loads(raw)["error"]["code"]), (503, "slot_not_ready"))

    def test_10c_every_other_path_is_501_not_implemented(self):
        with RunningSupervisor() as sup:
            for method, path in (
                ("GET", "/"),
                ("GET", "/sparql?query=SELECT%20*%20%7B%7D"),
                ("POST", "/sparql"),
                ("GET", "/v1/sparql"),
                ("PUT", "/v1/sparql"),
                ("POST", "/v1/sparql/extra"),
                ("GET", "/v1/status"),
                ("GET", "/v1/slot"),
                ("PUT", "/v1/assignment"),
                ("DELETE", "/v1/assignment"),
                ("PATCH", "/anything/else"),
                ("POST", "/healthz"),
                ("GET", "/healthz/extra"),
                ("GET", "/HEALTHZ"),
                ("GET", "/ontop/reformulate"),
            ):
                status, headers, raw = sup.call(method, path, body=b"" if method != "GET" else None)
                self.assertEqual(status, 501, f"{method} {path}")
                self.assertEqual(json.loads(raw), self.NOT_BUILT, f"{method} {path}")
                self.assertEqual(headers["content-type"], "application/json")

    def test_11_a_query_body_is_never_echoed_or_logged(self):
        secret = "SELECT ?s WHERE { ?s ?p 'WALLMARK-SECRET-TEXT' }"
        with RunningSupervisor() as sup:
            status, _, raw = sup.call(
                "POST", "/v1/sparql", body=secret.encode(), headers={"Content-Type": "application/sparql-query", "Authorization": "Bearer abc.def.ghi"}
            )
            # The log line is written after the answer was sent: wait for it.
            deadline = time.monotonic() + 5
            while "query.refused" not in sup.log.getvalue() and time.monotonic() < deadline:
                time.sleep(0.01)
            logged = sup.log.getvalue()
        self.assertEqual(status, 503)
        self.assertNotIn(b"WALLMARK", raw)
        self.assertNotIn("WALLMARK", logged)
        self.assertNotIn("abc.def.ghi", logged)
        self.assertNotIn("sparql", logged)
        line = json.loads(logged.strip().splitlines()[-1])
        self.assertEqual(line["event"], "query.refused")
        self.assertEqual(sorted(line), ["cell", "detail", "event", "ids", "level", "service", "time"])
        self.assertEqual(line["detail"], {"status": 503, "code": "slot_idle"})

    def test_12_a_large_body_still_gets_the_refusal(self):
        with RunningSupervisor() as sup:
            status, _, raw = sup.call("POST", "/v1/sparql", body=b"x" * (300 * 1024))
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw), self.EXPECTED)

    def test_13_head_has_no_body(self):
        with RunningSupervisor() as sup:
            status, _, raw = sup.call("HEAD", "/v1/sparql")
            self.assertEqual((status, raw), (501, b""))
            status, _, raw = sup.call("HEAD", "/healthz")
            self.assertEqual((status, raw), (200, b""))

    def test_14_an_unknown_method_is_405(self):
        with RunningSupervisor() as sup:
            status, _, raw = sup.call("BREW", "/v1/sparql")
        self.assertEqual(status, 405)
        self.assertEqual(json.loads(raw)["error"]["code"], "method_not_allowed")

    def test_15_garbage_instead_of_http_is_400_with_the_standard_body(self):
        with RunningSupervisor() as sup:
            with socket.create_connection(("127.0.0.1", sup.settings.port), timeout=5) as sock:
                sock.sendall(b"this is not http\r\n\r\n")
                data = b""
                while chunk := sock.recv(4096):
                    data += chunk
        self.assertIn(b" 400 ", data.split(b"\r\n", 1)[0])
        self.assertEqual(json.loads(data.split(b"\r\n\r\n", 1)[1])["error"]["code"], "validation_failed")

    def test_16_no_java_process_is_started(self):
        with RunningSupervisor() as sup:
            sup.call("POST", "/v1/sparql", body=b"SELECT * {}")
            time.sleep(0.2)
            commands = []
            for pid in filter(str.isdigit, os.listdir("/proc")):
                try:
                    with open(f"/proc/{pid}/cmdline", "rb") as handle:
                        commands.append(handle.read().replace(b"\0", b" ").decode("utf-8", "replace"))
                except OSError:
                    pass
        self.assertFalse([c for c in commands if "java" in c.split(" ")[0]], "a Java process is running")


class AssignmentTests(unittest.TestCase):
    def write(self, folder, document):
        with open(os.path.join(folder, "assignment.json"), "w", encoding="utf-8") as handle:
            handle.write(document if isinstance(document, str) else json.dumps(document))

    def test_20_no_file_means_idle(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(assignment.read_state(folder, 3), {"state": "idle", "generation": None, "build_id": None})

    def test_21_an_idle_file_means_idle(self):
        with tempfile.TemporaryDirectory() as folder:
            self.write(folder, {"version": 1, "generation": 18, "slot_no": 3, "state": "idle"})
            self.assertEqual(assignment.read_state(folder, 3), {"state": "idle", "generation": 18, "build_id": None})

    def test_22_an_assignment_is_recognised_and_its_password_is_not_returned(self):
        document = {
            "version": 1, "generation": 17, "slot_no": 3, "state": "assigned", "build_id": BUILD,
            "projection": "risk", "contract": "risk", "wall_scope": "eu-m001", "region": "EU", "mapping": "risk",
            "db": {"host": "serving-db-eu", "port": 5432, "name": "serving", "schema": BUILD,
                   "user": "r_" + BUILD[2:], "password": "not-to-be-seen"},
            "assigned_at": "2026-12-21T08:41:30Z",
        }
        with tempfile.TemporaryDirectory() as folder:
            self.write(folder, document)
            state = assignment.read_state(folder, 3)
        self.assertEqual(state, {"state": "assigned", "generation": 17, "build_id": BUILD})
        self.assertNotIn("not-to-be-seen", json.dumps(state))

    def test_23_broken_files_are_invalid_never_an_error(self):
        cases = [
            "{not json",
            "[]",
            {"version": 2, "generation": 1, "slot_no": 3, "state": "idle"},
            {"version": 1, "generation": "x", "slot_no": 3, "state": "idle"},
            {"version": 1, "generation": 1, "slot_no": 4, "state": "idle"},           # another slot's file
            {"version": 1, "generation": 1, "slot_no": 3, "state": "assigned"},       # no build id
            {"version": 1, "generation": 1, "slot_no": 3, "state": "assigned", "build_id": "b_XYZ"},
            {"version": 1, "generation": 1, "slot_no": 3, "state": "running"},
        ]
        for document in cases:
            with tempfile.TemporaryDirectory() as folder:
                self.write(folder, document)
                self.assertEqual(assignment.read_state(folder, 3)["state"], "assignment_invalid", document)

    def test_24_steward_modes_have_no_slot_folder(self):
        self.assertEqual(assignment.read_state(None, None)["state"], "idle")


class SettingsTests(unittest.TestCase):
    def test_30_slot_settings(self):
        loaded = settings.load(dict(SLOT_ENV))
        self.assertEqual((loaded.service, loaded.cell, loaded.mode, loaded.slot_no, loaded.slot_dir, loaded.port),
                         ("ontop-slot-03", "eu", "slot", 3, "/run/ifp/slot", 8000))

    def test_30b_the_slot_folder_has_the_default_of_the_contract(self):
        env = {key: value for key, value in SLOT_ENV.items() if key != "SLOT_DIR"}
        self.assertEqual(settings.load(env).slot_dir, "/run/ifp/slot")
        for mode, role in (("steward", "steward_ro"), ("steward-allwalls", "steward_allwalls")):
            loaded = settings.load({"IFP_SERVICE": "ontop-" + mode, "IFP_CELL": "eu", "ONTOP_MODE": mode, "RECORD_DB_USER": role})
            self.assertEqual(loaded.mode, mode)

    def test_31_steward_settings_need_no_slot(self):
        loaded = settings.load({"IFP_SERVICE": "ontop-steward", "IFP_CELL": "us", "ONTOP_MODE": "steward"})
        self.assertEqual((loaded.mode, loaded.slot_no, loaded.slot_dir), ("steward", None, None))

    def test_32_refuses_missing_or_wrong_settings(self):
        for change in (
            {"IFP_SERVICE": ""},
            {"IFP_CELL": ""},
            {"IFP_CELL": "mars"},
            {"ONTOP_MODE": ""},
            {"ONTOP_MODE": "turbo"},
            {"SLOT_NO": ""},
            {"SLOT_NO": "abc"},
            {"SLOT_NO": "0"},
            {"ONTOP_MODE": "steward", "IFP_SERVICE": "ontop-steward", "RECORD_DB_USER": "steward_allwalls"},
            {"ONTOP_MODE": "steward-allwalls", "IFP_SERVICE": "ontop-steward-allwalls", "RECORD_DB_USER": "steward_ro"},
        ):
            env = dict(SLOT_ENV)
            env.update(change)
            with self.assertRaises(settings.SettingsError, msg=str(change)):
                settings.load(env)

    def test_33_start_with_a_wrong_setting_exits_64_and_says_why(self):
        env = {"PATH": os.environ.get("PATH", ""), "IFP_SERVICE": "ontop-slot-01", "IFP_CELL": "eu", "ONTOP_MODE": "turbo"}
        result = subprocess.run([sys.executable, "-m", "supervisor"], cwd="/opt/ifp", env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 64)
        self.assertIn("ONTOP_MODE", result.stderr)


class WholeProcessTests(unittest.TestCase):
    def test_40_the_process_starts_serves_and_stops_on_sigterm(self):
        port = free_port()
        env = dict(SLOT_ENV, PATH=os.environ.get("PATH", ""), ONTOP_SUPERVISOR_PORT=str(port), SLOT_DIR=tempfile.mkdtemp())
        process = subprocess.Popen([sys.executable, "-m", "supervisor"], cwd="/opt/ifp", env=env, stdout=subprocess.PIPE, text=True)
        try:
            deadline = time.time() + 10
            while True:
                try:
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                    connection.request("GET", "/healthz")
                    response = connection.getresponse()
                    response.read()
                    connection.close()
                    self.assertEqual(response.status, 200)
                    break
                except OSError:
                    if time.time() > deadline:
                        raise
                    time.sleep(0.1)
            process.terminate()
            out, _ = process.communicate(timeout=10)
        finally:
            if process.poll() is None:
                process.kill()
        self.assertEqual(process.returncode, 0)
        events = [json.loads(line) for line in out.splitlines()]
        started = events[0]
        self.assertEqual(started["event"], "supervisor.started")
        self.assertEqual(started["detail"]["slot_state"], "idle")
        self.assertEqual(started["detail"]["java"], "not_started")
        self.assertEqual(events[-1]["event"], "supervisor.stopped")


class ImageTests(unittest.TestCase):
    """What the image must hold besides the supervisor."""

    def test_50_the_postgresql_driver_is_where_ontop_looks(self):
        jar = "/opt/ontop/jdbc/postgresql-42.7.15.jar"
        self.assertTrue(os.path.isfile(jar))
        with zipfile.ZipFile(jar) as archive:
            self.assertIn("org/postgresql/Driver.class", archive.namelist())
            manifest = archive.read("META-INF/MANIFEST.MF").decode()
        self.assertIn("42.7.15", manifest)
        self.assertEqual(os.listdir("/opt/ontop/jdbc"), ["postgresql-42.7.15.jar"])

    def test_51_ontop_itself_still_runs_as_this_user(self):
        result = subprocess.run(["/opt/ontop/ontop", "--version"], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-400:])
        self.assertIn("5.5.0", result.stdout + result.stderr)

    def test_52_runs_as_user_10001(self):
        self.assertEqual((os.getuid(), os.getgid()), (10001, 10001))

    def test_53_the_generated_folder_is_baked_in(self):
        self.assertTrue(os.path.isfile("/opt/ifp/generated/ontop/README.md"))

    def test_54_python_is_the_pinned_one(self):
        self.assertEqual(sys.version_info[:2], (3, 13))
        import hashlib, ssl, sqlite3  # noqa: F401,E401  the standard library is complete enough


if __name__ == "__main__":
    unittest.main(verbosity=2)
