"""The translator of `python -m compiler build --translate` (api/ontop-supervisor.md, 10.2;
generated-layout.md, 7.5). Runs in the image compiler/translator/Dockerfile (ifp/ontop with this
file), next to an empty PostgreSQL, on a network of its own; never part of the platform.

    GET  /healthz          200 once the server listens
    POST /v1/translate     {"ddl": [sql, ...], "mapping": text, "ontology": text,
                            "queries": {name: sparql, ...}}
                       ->  {"ontop_version": "5.5.0", "reformulated": {name: text},
                            "refused": {name: "<status> <first line>"}}

For one request it runs the DDL on the database (the compiler sends the statements that make an
empty build schema named "__BUILD_SCHEMA__"), starts Ontop in development mode (`--dev`, which
adds the path /ontop/reformulate) over the mapping and ontology it was sent, asks
/ontop/reformulate for each query, and stops Ontop again. The answer is Ontop's text unchanged;
the compiler makes the stored SQL of it. One request at a time. Nothing is kept.
"""

from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ONTOP = "/opt/ontop/ontop"
WORK = "/tmp/translate"
PORT = 8000
ONTOP_PORT = 8080
START_SECONDS = 300
QUERY_SECONDS = 120
LOCK = threading.Lock()


def ontop_version() -> str:
    for path in glob.glob("/opt/ontop/lib/ontop-cli-*.jar"):
        match = re.search(r"ontop-cli-(.+)\.jar$", path)
        if match:
            return match.group(1)
    return "unknown"


def run_ddl(statements: list[str]) -> None:
    import psycopg

    with psycopg.connect(host=os.environ["TRANSLATE_DB_HOST"], dbname="postgres", user="postgres",
                         password=os.environ["TRANSLATE_DB_PASSWORD"], autocommit=True, connect_timeout=10) as db:
        for statement in statements:
            db.execute(statement)


def ask(path: str, timeout: float) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{ONTOP_PORT}{path}", timeout=timeout) as answer:
            return answer.status, answer.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")


def translate(request: dict) -> dict:
    run_ddl(request["ddl"])
    os.makedirs(WORK, exist_ok=True)
    with open(f"{WORK}/mapping.obda", "w", encoding="utf-8") as handle:
        handle.write(request["mapping"])
    with open(f"{WORK}/ontology.ttl", "w", encoding="utf-8") as handle:
        handle.write(request["ontology"])
    old = os.umask(0o077)
    with open(f"{WORK}/ontop.properties", "w", encoding="utf-8") as handle:
        handle.write(f"jdbc.url=jdbc:postgresql://{os.environ['TRANSLATE_DB_HOST']}:5432/postgres"
                     "?ApplicationName=ontop-translate\n"
                     "jdbc.user=postgres\n"
                     f"jdbc.password={os.environ['TRANSLATE_DB_PASSWORD']}\n"
                     "jdbc.driver=org.postgresql.Driver\n")
    os.umask(old)
    log = open(f"{WORK}/ontop.log", "w", encoding="utf-8")
    child = subprocess.Popen(
        [ONTOP, "endpoint", f"--mapping={WORK}/mapping.obda", f"--ontology={WORK}/ontology.ttl",
         f"--properties={WORK}/ontop.properties", f"--port={ONTOP_PORT}", "--dev", "--disable-portal-page"],
        stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, ONTOP_JAVA_ARGS="-Xmx384m"))
    try:
        deadline = time.monotonic() + START_SECONDS
        while True:
            if child.poll() is not None:
                raise RuntimeError("Ontop stopped while starting: " + tail(f"{WORK}/ontop.log"))
            try:
                status, _ = ask("/ontop/reformulate?query=" + urllib.parse.quote("ASK {}"), 5)
                if status == 200:
                    break
            except (urllib.error.URLError, OSError):
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("Ontop did not start in time: " + tail(f"{WORK}/ontop.log"))
            time.sleep(1)
        reformulated, refused = {}, {}
        for name, query in sorted(request["queries"].items()):
            status, text = ask("/ontop/reformulate?query=" + urllib.parse.quote(query), QUERY_SECONDS)
            if status == 200:
                reformulated[name] = text
            else:
                refused[name] = f"{status} {text.strip().splitlines()[0][:300] if text.strip() else ''}"
        return {"ontop_version": ontop_version(), "reformulated": reformulated, "refused": refused}
    finally:
        child.terminate()
        try:
            child.wait(30)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        log.close()


def tail(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return " | ".join(line.strip() for line in handle.readlines()[-5:])
    except OSError:
        return ""


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, document: dict) -> None:
        data = json.dumps(document).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        if self.path == "/healthz":
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self):  # noqa: N802
        if self.path != "/v1/translate":
            self._send(404, {"error": "not_found"})
            return
        try:
            request = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8"))
            with LOCK:
                answer = translate(request)
        except Exception as exc:  # noqa: BLE001 - reported to the compiler, which stops
            self._send(500, {"error": f"{type(exc).__name__}: {exc}"[:2000]})
            return
        self._send(200, answer)

    def log_message(self, *args):  # quiet
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
