"""A stand-in for Neo4j's two programs in the unit tests: `neo4j-admin` (the import) and `neo4j`
(the server's console launcher). No Java. The supervisor starts them exactly as it would start
Neo4j (neo4j_process.py), so the tests see the real command lines, environments, files and
process handling.

    fake_neo4j.py neo4j-admin database import full neo4j --threads=1 ... --nodes=Label=f ...
    fake_neo4j.py neo4j console

What it does is steered by control.json next to this program's wrapper (test values only):
    {"import_exit": 0}      the import's exit code
    {"die_after": 0.5}      the server exits with code 3 that many seconds after it starts
Every run appends one line to runs.jsonl next to the wrapper: the program, its argv, its
environment, and for the server the configuration file it was given.
"""

import json
import os
import sys
import time

BIN = os.path.dirname(os.path.abspath(sys.argv[1]))
PROGRAM = os.path.basename(sys.argv[1])
ARGS = sys.argv[2:]
try:
    with open(os.path.join(BIN, "control.json"), encoding="utf-8") as handle:
        CONTROL = json.load(handle)
except OSError:
    CONTROL = {}

record = {"program": PROGRAM, "argv": ARGS, "env": dict(os.environ)}
conf_dir = os.environ.get("NEO4J_CONF", "")
if PROGRAM == "neo4j":
    with open(os.path.join(conf_dir, "neo4j.conf"), encoding="utf-8") as handle:
        record["conf"] = handle.read()
with open(os.path.join(BIN, "runs.jsonl"), "a", encoding="utf-8") as handle:
    handle.write(json.dumps(record) + "\n")

if PROGRAM == "neo4j-admin":
    # The import writes the store (here: an empty folder), the report and its output.
    code = int(CONTROL.get("import_exit", 0))
    data = None
    with open(os.path.join(conf_dir, "neo4j.conf"), encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("server.directories.data="):
                data = line.split("=", 1)[1].strip()
    if code == 0:
        os.makedirs(os.path.join(data, "databases", "neo4j"), exist_ok=True)
        os.makedirs(os.path.join(data, "transactions", "neo4j"), exist_ok=True)
        with open(os.path.join(data, "transactions", "neo4j", "neostore.transaction.db.0"), "w") as handle:
            handle.write("fake transaction log\n")
    for arg in ARGS:
        if arg.startswith("--report-file="):
            with open(arg.split("=", 1)[1], "w") as handle:
                handle.write("bad row: a value of a row\n")
    print("IMPORT DONE: a value of a row")
    sys.exit(code)

if PROGRAM == "neo4j" and ARGS[:1] == ["console"]:
    print("Started.", flush=True)
    end = time.time() + float(CONTROL["die_after"]) if "die_after" in CONTROL else None
    while True:
        if end is not None and time.time() > end:
            os._exit(3)
        time.sleep(0.1)

sys.exit(64)
