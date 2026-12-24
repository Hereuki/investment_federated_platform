"""The search of every store and every log for the planted markers (design risk 1, demo-world.md
7.3 and 7.4, docs/test-plans/README.md rules 3 and 5), and the two serving-db cases.

    dbs <cell>        in a container on <cell>-serving-db with the volume <cell>-build-creds mounted
                      read-only: DBS-17 (every build's own reader is refused on every other build's
                      schema, and reads its own) and DBS-18 (no build holds a marker of a wall outside
                      its scope, as build_verifier, which reads every build)
    store-sql         prints the SQL that psql runs as the local superuser of a database container, in
                      a read-only transaction: for every table, which marker values its rows hold
    judge-store <location> <cell> <database>
                      reads those lines and says whether each value may be there (app/markers.py)
    log-patterns      prints the fixed strings the host greps every container log for
    judge-logs        reads "<container>\\t<line>" (the grep hits) and "#searched <container> <lines>"
                      and prints one line per log case: ART-13, ASK-24, AUD-22, CAT-15, LLM-33, PRT-22,
                      QRY-30, TIN-15, XRB-11, B2 and the whole platform (rule 5)

Nothing is written anywhere: every database session is read-only, and the volume is mounted
read-only.
"""

from __future__ import annotations

import fnmatch
import glob
import json
import os
import re
import sys

from app import markers
from app.report import Report

BUILD = re.compile(r"^b_[0-9a-f]{32}$")


def _connect(cell: str, user: str, password: str):
    import psycopg

    return psycopg.connect(host=f"serving-db-{cell}", port=5432, dbname="serving", user=user, password=password,
                           connect_timeout=10, autocommit=True, options="-c default_transaction_read_only=on")


def dbs(report: Report, cell: str, creds_dir: str = "/run/ifp/build-creds") -> None:
    import psycopg

    creds = {}
    for path in sorted(glob.glob(os.path.join(creds_dir, "b_*.json"))):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        creds[os.path.basename(path)[:-5]] = data["db"]
    refused, wrong, own_ok = 0, [], 0
    for build_id, db in creds.items():
        try:
            with _connect(cell, db["user"], db["password"]) as conn:
                conn.execute(f'SELECT count(*) FROM "{build_id}".build_identity').fetchone()
                own_ok += 1
                for other in creds:
                    if other == build_id:
                        continue
                    for table in ("build_identity", "chunk"):
                        try:
                            conn.execute(f'SELECT 1 FROM "{other}"."{table}" LIMIT 1').fetchall()
                            wrong.append(f"{db['user']} reads {other}.{table}")
                        except psycopg.errors.InsufficientPrivilege:
                            refused += 1
                        except psycopg.errors.UndefinedTable:
                            refused += 1  # the build has no such table (no chunk profile): nothing to read
        except psycopg.Error as exc:
            wrong.append(f"{build_id}: {type(exc).__name__}")
    report.check(f"DBS-17 every reader is refused on every other build ({cell})",
                 len(creds) >= 2 and not wrong and own_ok == len(creds),
                 f"{len(creds)} live builds, each reader reads its own build ({own_ok}) and is refused {refused} times "
                 "on the other builds' build_identity and chunk" + ("; " + "; ".join(wrong[:6]) if wrong else ""))

    password = os.environ.get("IFP_PW_BUILD_VERIFIER", "")
    found_foreign, searched, tables = [], 0, 0
    with _connect(cell, "build_verifier", password) as conn:
        schemas = [r[0] for r in conn.execute("SELECT nspname FROM pg_namespace ORDER BY 1").fetchall() if BUILD.match(r[0])]
        pattern = markers.postgres_pattern()
        values = markers.by_value()
        for schema in schemas:
            row = conn.execute(f'SELECT wall_scope FROM "{schema}".build_identity').fetchone()
            scope = row[0] if row else None
            searched += 1
            names = [r[0] for r in conn.execute(
                "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = %s AND c.relkind = 'r' ORDER BY 1", (schema,)).fetchall()]
            for table in names:
                tables += 1
                hits = conn.execute(f'SELECT m[1], count(*) FROM "{schema}"."{table}" t, '
                                    f'regexp_matches(t::text, %s, \'g\') AS m GROUP BY 1', (pattern,)).fetchall()
                for value, count in hits:
                    marker = values.get(value)
                    if marker and not markers.allowed("serving-build", cell, marker, scope):
                        found_foreign.append(f"{schema} ({scope}) {table}: {marker.label} x{count}")
    report.check(f"DBS-18 no marker outside any build's scope ({cell})", searched >= 2 and not found_foreign,
                 f"{searched} build schemas, {tables} tables and their chunk text, rows read whole" +
                 ("; " + "; ".join(found_foreign[:6]) if found_foreign else ": no marker of a wall outside the build's "
                                                                            "scope, none of the other cell"))


def store_sql() -> str:
    pattern = markers.postgres_pattern().replace("'", "''")
    return (
        "SET default_transaction_read_only = on;\n"
        "SET statement_timeout = '600s';\n"
        "SELECT format('SELECT %L || ''|'' || m[1] || ''|'' || count(*) FROM %I.%I t, "
        "regexp_matches(t::text, %L, ''g'') AS m GROUP BY m[1]', n.nspname || '.' || c.relname, n.nspname, c.relname, "
        f"'{pattern}')\n"
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace\n"
        "WHERE c.relkind IN ('r', 'm') AND n.nspname NOT IN ('pg_catalog', 'information_schema')\n"
        "  AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp%'\n"
        "ORDER BY 1 \\gexec\n"
        "SELECT '#tables|' || count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace\n"
        "WHERE c.relkind IN ('r', 'm') AND n.nspname NOT IN ('pg_catalog', 'information_schema')\n"
        "  AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp%';\n"
    )


CASE_OF_LOCATION = {
    "record": "DBR stores: record-db holds only its own cell's markers",
    "live": "DBL stores: live-db holds no marker but the M-<R>-001 mark value",
    "serving": "DBS stores: serving-db, outside the build schemas, holds no marker; no build holds the other cell's",
    "audit": "DBA-09 / AUD-06 stores: audit-db holds no marker in clear",
    "platform": "DBP-10 stores: platform-db holds no marker",
    "portal": "DBO-08 / B2 stores: portal-db holds no marker",
    "identity": "stores: identity-db holds no marker",
}


def judge_store(report: Report, location: str, cell: str, database: str, lines) -> None:
    values = markers.by_value()
    wrong, tables, seen = [], None, 0
    for line in lines:
        line = line.strip()
        if not line or "|" not in line:
            continue
        if line.startswith("#tables|"):
            tables = line.split("|", 1)[1]
            continue
        where, value, count = line.rsplit("|", 2)
        marker = values.get(value)
        if marker is None:
            continue
        seen += int(count)
        if location == "serving":
            schema = where.split(".", 1)[0]
            ok = (BUILD.match(schema) and marker.cell == cell)  # inside a build: DBS-18 judges the scope
        else:
            ok = markers.allowed(location, cell, marker)
        if not ok:
            wrong.append(f"{where}: {marker.label} ({marker.cell}) x{count}")
    case = CASE_OF_LOCATION[location].replace("<R>", cell.upper())
    report.check(f"{case} ({cell}, database {database})", tables is not None and not wrong,
                 f"{tables or '?'} tables searched whole, {seen} marker hits where they belong"
                 + ("; NOT allowed: " + "; ".join(wrong[:8]) if wrong else "" if tables is not None else
                    "; the search did not complete"))


# Which containers each log case covers (service names, fnmatch).
LOG_CASES = [
    ("ART-13 agent containers' logs", ["agent-*"]),
    ("ASK-24 ask-service's logs", ["ask-service-*"]),
    ("AUD-22 audit-service's logs", ["audit-service-*"]),
    ("CAT-15 catalog-api's logs", ["catalog-api-*"]),
    ("LLM-33 llm-gateway's logs", ["llm-gateway-*"]),
    ("PRT-22 the portal's logs", ["portal-eu", "portal-us"]),
    ("QRY-30 the four query instances' logs", ["query-api-*", "steward-query-*", "systems-query-*", "xregion-query-*"]),
    ("TIN-15 tick-ingest's logs", ["tick-ingest-*"]),
    ("XRB-11 xregion-broker's logs", ["xregion-broker"]),
    ("rule 5: every container's log", ["*"]),
]


def judge_logs(report: Report, lines, project: str) -> None:
    questions = markers.questions()
    searched: dict[str, int] = {}
    hits: dict[str, set[str]] = {}
    for raw in lines:
        raw = raw.rstrip("\n")
        if raw.startswith("#searched "):
            _, container, count = raw.split(" ", 2)
            searched[_service(container, project)] = searched.get(_service(container, project), 0) + int(count or 0)
            continue
        if "\t" not in raw:
            continue
        container, text = raw.split("\t", 1)
        service = _service(container, project)
        found = {markers.by_value()[v].label for v in markers.find(text)}
        found |= {"a test question" for q in questions if q in text}
        if found:
            hits.setdefault(service, set()).update(found)
    for case, patterns in LOG_CASES:
        covered = sorted(s for s in searched if any(fnmatch.fnmatchcase(s, p) for p in patterns))
        leaks = [f"{s}: {', '.join(sorted(hits[s]))}" for s in covered if s in hits]
        report.check(case, bool(covered) and not leaks,
                     f"{len(covered)} containers, {sum(searched[s] for s in covered)} log lines searched for "
                     f"{len(markers.all_markers())} marker values and {len(questions)} test questions"
                     + ("; FOUND " + "; ".join(leaks[:8]) if leaks else ": none found" if covered else
                        "; no container of this case was searched"))


def _service(container: str, project: str) -> str:
    name = container.lstrip("/")
    if name.startswith(project + "-"):
        name = name[len(project) + 1:]
    return re.sub(r"-\d+$", "", name)


def main(mode: str, argv: list[str]) -> int:
    if mode == "dbs":
        report = Report(f"serving-db builds ({argv[0]})")
        dbs(report, argv[0])
        return report.finish()
    if mode == "store-sql":
        sys.stdout.write(store_sql())
        return 0
    if mode == "judge-store":
        location, cell, database = argv[:3]
        report = Report(f"stores {location} {cell} {database}")
        judge_store(report, location, cell, database, sys.stdin)
        return report.finish()
    if mode == "log-patterns":
        sys.stdout.write("\n".join(markers.fixed_strings()) + "\n")
        return 0
    if mode == "judge-logs":
        report = Report("logs")
        judge_logs(report, sys.stdin, argv[0] if argv else "ifp")
        return report.finish()
    raise SystemExit(f"unknown mode {mode}")
