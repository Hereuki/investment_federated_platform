"""A stand-in for the Ontop child in the unit tests (api/ontop-supervisor.md, section 9: "the child
is replaced by a stub that answers on a loopback port"). No Java.

Started by the supervisor exactly as Ontop would be:
    fake_ontop.py endpoint --mapping=<f> --ontology=<f> --properties=<f> --port=<n> --lazy ...

What it does is steered by the password in its ontop.properties (test values only):
    ...probefalse...     the identity probe answers false
    ...probeerror...     every query answers 500 (as when the database refuses the role)
    ...dieafterstart...  exits with code 3 half a second after it starts
    ...neverlisten...    never opens its port
otherwise the probe answers true. A SELECT answers one row whose value is the build schema
named in the mapping it was given (so a test sees the substituted mapping), or:
    SLOW -> waits 3 s;  BIGRESULT -> a large result;  ERROR500 -> 500;  BADQUERY -> 400;
    TURTLE -> a non-SPARQL-JSON answer.
GET /requests answers how many queries other than probes reached it.
"""

import http.server
import json
import os
import re
import sys
import threading
import time

ARGS = dict(a[2:].split("=", 1) for a in sys.argv[2:] if a.startswith("--") and "=" in a)
with open(ARGS["properties"], encoding="utf-8") as handle:
    PROPS = dict(line.split("=", 1) for line in handle.read().splitlines() if "=" in line)
with open(ARGS["mapping"], encoding="utf-8") as handle:
    MAPPING = handle.read()
PASSWORD = PROPS.get("jdbc.password", "")
SCHEMA = (re.findall(r"b_[0-9a-f]{32}", MAPPING) or ["no-schema"])[0]
COUNT = {"queries": 0}
RESULTS = "application/sparql-results+json"

# What the test may want to see: the arguments and properties the child got (no password).
with open(os.path.join(os.getcwd(), "fake-start.json"), "w", encoding="utf-8") as handle:
    json.dump({"argv": sys.argv[1:], "env": {k: os.environ[k] for k in sorted(os.environ)},
               "props": {k: v for k, v in PROPS.items() if k != "jdbc.password"}}, handle)

if "dieafterstart" in PASSWORD:
    threading.Timer(0.5, lambda: os._exit(3)).start()
if "neverlisten" in PASSWORD:
    while True:
        time.sleep(1)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, status, body, ctype=RESULTS):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/requests":
            self.answer(200, COUNT, "application/json")
        else:
            self.answer(404, b"no", "text/plain")

    def do_POST(self):
        query = self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode()
        if self.path != "/sparql":
            self.answer(404, b"no", "text/plain")
            return
        if "probeerror" in PASSWORD:
            self.answer(500, b"database refused", "text/plain")
            return
        if query.lstrip().startswith("PREFIX ifp: <https://ifp.example/ontology#>\nASK") or query == "ASK { ?s ?p ?o }":
            self.answer(200, {"head": {}, "boolean": "probefalse" not in PASSWORD})
            return
        COUNT["queries"] += 1
        if "SLOW" in query:
            time.sleep(3)
        if "ERROR500" in query:
            self.answer(500, b"boom", "text/plain")
        elif "BADQUERY" in query:
            self.answer(400, b"cannot parse", "text/plain")
        elif "TURTLE" in query:
            self.answer(200, b"<a> <b> <c> .", "text/turtle")
        elif "BIGRESULT" in query:
            self.answer(200, {"head": {"vars": ["x"]}, "results": {"bindings": [
                {"x": {"type": "literal", "value": "y" * 1000}} for _ in range(200)]}})
        elif query.lstrip().upper().startswith("ASK") or "\nASK" in query:
            self.answer(200, {"head": {}, "boolean": True})
        else:
            self.answer(200, {"head": {"vars": ["schema"]}, "results": {"bindings": [
                {"schema": {"type": "literal", "value": SCHEMA}}]}})


server = http.server.ThreadingHTTPServer(("127.0.0.1", int(ARGS["port"])), Handler)
server.serve_forever()
