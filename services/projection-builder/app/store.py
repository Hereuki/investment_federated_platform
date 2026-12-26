"""The databases of a build (api/projection-builder.md, 5 to 8; data-model.md, 2 and 3).

Plain psycopg, run in a worker thread. Three roles on serving-db and one on record-db:

    builder_reader   record-db   step 1 and the withheld count, in ONE read-only REPEATABLE READ
                                 transaction that first sets ifp.walls (row-level security)
    builder          serving-db  makes and fills the schema b_<hex>, locks it, drops it
    build_verifier   serving-db  the independent structural checks S1 to S4 (read only)
    r_<hex>          serving-db  S5 and S6, as the build's own new reader

Every identifier comes from a checked plan (app/generated.py) and is quoted by psycopg.sql; no
value is ever pasted into SQL text.
"""

from __future__ import annotations

import datetime
import json
import re
from dataclasses import dataclass, field

import psycopg
from psycopg import sql

from ifp_common.logging import log_event

from app.analysis import Data, node_class

BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")
WALL = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,39}$")
TAGS = ("walls", "residency", "valid_from", "valid_to", "known_at", "source")
TAG_DDL = ("walls text[] NOT NULL, residency text NOT NULL, valid_from date NOT NULL, valid_to date, "
           "known_at timestamptz NOT NULL, source text NOT NULL")
SQL_TYPES = {"text": "text", "numeric": "numeric", "bigint": "bigint", "integer": "integer",
             "boolean": "boolean", "date": "date", "timestamptz": "timestamptz"}
STAMP_TABLES = ("source_stamp", "build_identity", "manifest", "withheld_count")
CONNECT_TIMEOUT = 10
DIMENSIONS = 384


class DatabaseDown(Exception):
    """A database could not be reached or broke the connection."""

    def __init__(self, database: str):
        super().__init__(database)
        self.database = database


@dataclass
class Ctx:
    """What a build is: from the registry's claim, and the time pair the builder fixed."""

    build_id: str
    request_id: str
    projection: str
    wall_scope: str
    walls: list
    region: str
    kind: str
    time_mode: str
    as_of: datetime.date
    known_at: datetime.datetime
    cutoff: datetime.datetime
    requested_by: str = ""
    reason: str | None = None
    sources: list = field(default_factory=list)
    # Drawing 07: the pools the build is published to, from the claim (the agent's engine).
    engines: list = field(default_factory=lambda: ["ontop"])

    @property
    def reader(self) -> str:
        return "r_" + self.build_id[2:]

    def check(self) -> None:
        if not BUILD_ID.fullmatch(self.build_id):
            raise ValueError("a build id is b_ + 32 hex")
        for wall in self.walls:
            if not isinstance(wall, str) or not WALL.fullmatch(wall):
                raise ValueError("a wall id has an unexpected form")


def walls_literal(walls: list) -> str:
    """The text[] literal of a wall set: {M-EU-001} ('{}' for the scope behind no wall)."""
    for wall in walls:
        if not WALL.fullmatch(wall):
            raise ValueError("a wall id has an unexpected form")
    return "{" + ",".join(sorted(set(walls))) + "}"


def _ident(*parts: str) -> sql.Identifier:
    return sql.Identifier(*parts)


def _connect(settings, database: str, role: str, password: str, **kw):
    if database == "record":
        host, port, name = settings.record_db_host, settings.record_db_port, settings.record_db_name
    else:
        host, port, name = settings.serving_db_host, settings.serving_db_port, settings.serving_db_name
    try:
        return psycopg.connect(host=host, port=port, dbname=name, user=role, password=password,
                               connect_timeout=CONNECT_TIMEOUT, application_name="projection-builder", **kw)
    except psycopg.OperationalError:
        raise DatabaseDown(f"{database}_db") from None


def connect_serving(settings, role: str, password: str | None = None, **kw):
    secret = {"builder": settings.ifp_pw_builder, "build_verifier": settings.ifp_pw_build_verifier}
    if password is None:
        password = secret[role].get_secret_value()
    return _connect(settings, "serving", role, password, **kw)


def connect_record(settings, **kw):
    return _connect(settings, "record", "builder_reader", settings.ifp_pw_builder_reader.get_secret_value(), **kw)


# ------------------------------------------------------------------ step 1: select

_PIT = """
WITH known AS (
  SELECT DISTINCT ON ({key}, valid_from) *
  FROM {table}
  WHERE known_at <= %(known_at)s AND recorded_at <= %(cutoff)s AND source = ANY(%(sources)s){scope}
  ORDER BY {key}, valid_from, known_at DESC, recorded_at DESC, row_id DESC
)
SELECT DISTINCT ON ({key}) {columns}
FROM known
WHERE NOT retracted AND valid_from <= %(as_of)s AND (valid_to IS NULL OR valid_to > %(as_of)s)
ORDER BY {key}, valid_from DESC
"""

_OVERLAP = """
WITH known AS (
  SELECT DISTINCT ON ({key}, valid_from) *
  FROM {table}
  WHERE known_at <= %(known_at)s AND recorded_at <= %(cutoff)s AND source = ANY(%(sources)s){scope}
  ORDER BY {key}, valid_from, known_at DESC, recorded_at DESC, row_id DESC
)
SELECT count(*) FROM (
  SELECT {key} FROM known
  WHERE NOT retracted AND valid_from <= %(as_of)s AND (valid_to IS NULL OR valid_to > %(as_of)s)
  GROUP BY {key} HAVING count(*) > 1) AS overlapping
"""

_SERIES = """
WITH newest AS (
  SELECT series_id, max(ts) AS to_ts
  FROM ts.series_value
  WHERE kind = %(kind)s AND subject_class = %(subject_class)s AND subject_id = ANY(%(subjects)s)
    AND ts < ((%(as_of)s::date + 1)::timestamp AT TIME ZONE 'UTC')
    AND known_at <= %(known_at)s AND recorded_at <= %(cutoff)s AND source = ANY(%(sources)s){scope}
  GROUP BY series_id
)
SELECT DISTINCT ON (v.series_id, v.ts)
       v.series_id, v.subject_class, v.subject_id, v.kind, v.ts, v.value, v.unit,
       v.walls, v.residency, v.known_at, v.source
FROM ts.series_value v JOIN newest n ON n.series_id = v.series_id
WHERE v.ts >= n.to_ts - make_interval(days => %(window)s) AND v.ts <= n.to_ts
  AND v.kind = %(kind)s AND v.subject_class = %(subject_class)s AND v.subject_id = ANY(%(subjects)s)
  AND v.known_at <= %(known_at)s AND v.recorded_at <= %(cutoff)s AND v.source = ANY(%(sources)s){vscope}
ORDER BY v.series_id, v.ts, v.known_at DESC, v.recorded_at DESC
"""

# The builder's own filter. Row-level security is the second barrier behind it (data-model.md
# 2.5); BLD-03 switches this one off in a test and shows that the second one holds.
_SCOPE = " AND walls <@ %(walls)s::text[] AND residency IN ('GLOBAL', %(region)s)"
_VSCOPE = " AND v.walls <@ %(walls)s::text[] AND v.residency IN ('GLOBAL', %(region)s)"


def _class_local(cls: str) -> str:
    return cls.split(":", 1)[1]


@dataclass
class Selection:
    data: Data
    items_outside_view: int
    overlapping_versions: int


def select(settings, plan: dict, ctx: Ctx, *, scope_filter: bool = True, set_scope: bool = True,
           declared_walls: list | None = None) -> Selection:
    """Step 1 and the withheld count of step 5, in one record transaction.

    The withheld count is read in the same REPEATABLE READ transaction as the rows, right after
    them: the same snapshot, so it matches the rows the build holds.

    Test hooks (never set by the service): `scope_filter=False` removes the builder's own
    filter (BLD-03); `set_scope=False` leaves ifp.walls unset (case 5); `declared_walls` is a
    wrong scope the builder believes in (BLD-04)."""
    walls = declared_walls if declared_walls is not None else ctx.walls
    params = {"known_at": ctx.known_at, "cutoff": ctx.cutoff, "as_of": ctx.as_of, "sources": list(ctx.sources),
              "walls": walls_literal(walls), "region": ctx.region}
    scope = sql.SQL(_SCOPE if scope_filter else "")
    data = Data()
    overlapping = 0
    conn = connect_record(settings)
    try:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        with conn.transaction(), conn.cursor() as cur:
            if set_scope:
                # Before anything else: the build's wall scope (SET LOCAL).
                cur.execute("SELECT set_config('ifp.walls', %s, true)", (walls_literal(walls),))
            for node in plan["nodes"]:
                schema, table = node["record_table"].split(".")
                columns = ["id"] + [c["name"] for c in node["columns"]] + list(TAGS)
                cur.execute(sql.SQL(_PIT).format(
                    table=_ident(schema, table), key=sql.SQL("id"), scope=scope,
                    columns=sql.SQL(", ").join(_ident(c) for c in columns)), params)
                data.nodes[node["build_table"]] = {row[0]: dict(zip(columns, row)) for row in cur.fetchall()}
                cur.execute(sql.SQL(_OVERLAP).format(table=_ident(schema, table), key=sql.SQL("id"), scope=scope),
                            params)
                overlapping += cur.fetchone()[0]
            for edge in plan["edges"]:
                schema, table = edge["record_table"].split(".")
                columns = ["src_id", "dst_id"] + [a["name"] for a in edge.get("attributes", [])] + list(TAGS)
                cur.execute(sql.SQL(_PIT).format(
                    table=_ident(schema, table), key=sql.SQL("src_id, dst_id"), scope=scope,
                    columns=sql.SQL(", ").join(_ident(c) for c in columns)), params)
                data.edges[edge["build_table"]] = {(row[0], row[1]): dict(zip(columns, row))
                                                   for row in cur.fetchall()}
                cur.execute(sql.SQL(_OVERLAP).format(table=_ident(schema, table), key=sql.SQL("src_id, dst_id"),
                                                     scope=scope), params)
                overlapping += cur.fetchone()[0]
            classes = {n["build_table"]: _class_local(n["class"]) for n in plan["nodes"]}
            for series in plan["series"]:
                subjects = sorted(data.nodes.get(series["subject_table"], {}))
                if not subjects:
                    continue
                cur.execute(sql.SQL(_SERIES).format(scope=scope, vscope=sql.SQL(_VSCOPE if scope_filter else "")),
                            dict(params, kind=series["kind"], subject_class=classes[series["subject_table"]],
                                 subjects=subjects, window=series["window_days"]))
                names = [d.name for d in cur.description]
                data.series.extend(dict(zip(names, row)) for row in cur.fetchall())
            tables = [n["record_table"] for n in plan["nodes"]] + [e["record_table"] for e in plan["edges"]]
            cur.execute("SELECT ctl.count_outside_scope(%s, %s::text[], %s, %s, %s)",
                        (tables, walls_literal(ctx.walls), ctx.as_of, ctx.known_at, ctx.cutoff))
            outside = int(cur.fetchone()[0])
    except psycopg.OperationalError:
        raise DatabaseDown("record_db") from None
    finally:
        conn.close()
    if overlapping:
        log_event("overlapping_versions", "warning", ids={"build_id": ctx.build_id}, count=overlapping)
    return Selection(data=data, items_outside_view=outside, overlapping_versions=overlapping)


# ------------------------------------------------------------------ DDL


def _check(walls: list) -> sql.Composed:
    return sql.SQL("CONSTRAINT walls_in_scope CHECK (walls <@ ARRAY[{}]::text[])").format(
        sql.SQL(", ").join(sql.Literal(w) for w in sorted(set(walls))))


def _columns(columns: list) -> sql.Composed:
    return sql.SQL("").join(sql.SQL(", {} {}").format(_ident(c["name"]), sql.SQL(SQL_TYPES[c["type"]]))
                            for c in columns)


def ddl(plan: dict, build_id: str, walls: list) -> list[sql.Composed]:
    """CREATE SCHEMA and every table of data-model.md, 3.3 (without indexes on data)."""
    s = _ident(build_id)
    check = _check(walls)
    out = [sql.SQL("CREATE SCHEMA {}").format(s)]
    for node in plan["nodes"]:
        out.append(sql.SQL("CREATE TABLE {}.{} (id text PRIMARY KEY{}, {}, {})").format(
            s, _ident(node["build_table"]), _columns(node["columns"]), sql.SQL(TAG_DDL), check))
    for edge in plan["edges"]:
        out.append(sql.SQL(
            "CREATE TABLE {s}.{t} (src_id text NOT NULL REFERENCES {s}.{f} (id), dst_id text NOT NULL REFERENCES {s}.{to} (id)"
            "{cols}, weight double precision NOT NULL DEFAULT 1, {tags}, {check}, PRIMARY KEY (src_id, dst_id))").format(
            s=s, t=_ident(edge["build_table"]), f=_ident(edge["from"]), to=_ident(edge["to"]),
            cols=_columns(edge.get("attributes", [])), tags=sql.SQL(TAG_DDL), check=check))
    for item in plan["derived_edges"]:
        out.append(sql.SQL(
            "CREATE TABLE {s}.{t} (src_id text NOT NULL REFERENCES {s}.{n} (id), dst_id text NOT NULL REFERENCES {s}.{n} (id), "
            "score double precision NOT NULL, method text NOT NULL, walls text[] NOT NULL, residency text NOT NULL, "
            "{check}, PRIMARY KEY (src_id, dst_id))").format(
            s=s, t=_ident(item["table"]), n=_ident(item["between"]), check=check))
    out.append(sql.SQL(
        "CREATE TABLE {s}.score (metric text NOT NULL, node_class text NOT NULL, node_id text NOT NULL, "
        "value double precision NOT NULL, rank integer, walls text[] NOT NULL, {check}, "
        "PRIMARY KEY (metric, node_class, node_id))").format(s=s, check=check))
    for chain in plan["chains"]:
        out.append(sql.SQL(
            "CREATE TABLE {s}.{t} (src_id text NOT NULL, dst_id text NOT NULL, depth integer NOT NULL "
            "CHECK (depth BETWEEN 1 AND {d}), path_weight double precision NOT NULL, walls text[] NOT NULL, "
            "{check}, PRIMARY KEY (src_id, dst_id))").format(
            s=s, t=_ident(chain["table"]), d=sql.Literal(chain["depth"]), check=check))
    out.append(sql.SQL(
        "CREATE TABLE {s}.chunk (chunk_id text PRIMARY KEY, subject_class text NOT NULL, subject_id text NOT NULL, "
        "refs text[] NOT NULL, profile text NOT NULL, text text NOT NULL, embedding public.vector({dim}) NOT NULL, "
        "walls text[] NOT NULL, residency text NOT NULL, source text, valid_from date, known_at timestamptz, {check})"
    ).format(s=s, dim=sql.Literal(DIMENSIONS), check=check))
    out.append(sql.SQL(
        "CREATE TABLE {s}.tick_slice (series_id text NOT NULL, subject_class text NOT NULL, subject_id text NOT NULL, "
        "kind text NOT NULL, ts timestamptz NOT NULL, value numeric(20,8) NOT NULL, unit text, walls text[] NOT NULL, "
        "residency text NOT NULL, known_at timestamptz NOT NULL, source text NOT NULL, {check}, "
        "PRIMARY KEY (series_id, ts))").format(s=s, check=check))
    out.append(sql.SQL(
        "CREATE TABLE {s}.source_stamp (data_product text PRIMARY KEY, owner text NOT NULL, "
        "quality_score numeric(4,3), freshness_target_seconds integer NOT NULL, last_loaded_at timestamptz, "
        "freshness_ok boolean NOT NULL, synthetic boolean NOT NULL, records_availability boolean NOT NULL)"
    ).format(s=s))
    out.append(sql.SQL(
        "CREATE TABLE {s}.build_identity (one_row boolean PRIMARY KEY DEFAULT true CHECK (one_row), "
        "build_id text NOT NULL, projection text NOT NULL, wall_scope text NOT NULL, region text NOT NULL, "
        "as_of date NOT NULL, known_at timestamptz NOT NULL, cutoff timestamptz NOT NULL, synthetic boolean NOT NULL, "
        "resident boolean NOT NULL, manifest_sha256 text NOT NULL)").format(s=s))
    out.append(sql.SQL(
        "CREATE TABLE {s}.manifest (one_row boolean PRIMARY KEY DEFAULT true CHECK (one_row), "
        "document jsonb NOT NULL, sha256 text NOT NULL)").format(s=s))
    out.append(sql.SQL(
        "CREATE TABLE {s}.withheld_count (one_row boolean PRIMARY KEY DEFAULT true CHECK (one_row), "
        "items_outside_view bigint NOT NULL, computed_at timestamptz NOT NULL)").format(s=s))
    return out


def create_schema(settings, plan: dict, build_id: str, walls: list) -> None:
    """Step 1.3: as builder, the schema and its empty tables (committed: from here on a failure
    drops the schema)."""
    conn = connect_serving(settings, "builder")
    try:
        with conn.transaction(), conn.cursor() as cur:
            for statement in ddl(plan, build_id, walls):
                cur.execute(statement)
    except psycopg.OperationalError:
        raise DatabaseDown("serving_db") from None
    finally:
        conn.close()


# ------------------------------------------------------------------ step 5: write


def _vector(values: list) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


def _insert(cur, schema: str, table: str, columns: list, rows: list) -> None:
    if not rows:
        return
    statement = sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(
        _ident(schema), _ident(table), sql.SQL(", ").join(_ident(c) for c in columns),
        sql.SQL(", ").join(sql.Placeholder() * len(columns)))
    cur.executemany(statement, [[row.get(c) for c in columns] for row in rows])


@dataclass
class Contents:
    """Everything a build holds, computed before it is written."""

    data: Data
    reach: dict
    derived: dict
    scores: list
    chunks: list
    stamps: list
    identity: dict
    manifest: dict
    manifest_sha256: str
    items_outside_view: int


def row_counts(plan: dict, data: Data, reach: dict, derived: dict, scores: list, chunks: list,
               stamps: list) -> dict:
    counts = {}
    for node in plan["nodes"]:
        counts[node["build_table"]] = len(data.nodes.get(node["build_table"], {}))
    for edge in plan["edges"]:
        counts[edge["build_table"]] = len(data.edges.get(edge["build_table"], {}))
    for table, rows in sorted(derived.items()):
        counts[table] = len(rows)
    for table, rows in sorted(reach.items()):
        counts[table] = len(rows)
    counts["score"] = len(scores)
    counts["chunk"] = len(chunks)
    counts["tick_slice"] = len(data.series)
    counts["source_stamp"] = len(stamps)
    return dict(sorted(counts.items()))


def capped(counts: dict) -> int:
    """Rows that count towards the cap: n_, e_, d_, reach_, chunk, tick_slice."""
    return sum(v for k, v in counts.items()
               if k.startswith(("n_", "e_", "d_", "reach_")) or k in ("chunk", "tick_slice"))


def write(settings, plan: dict, ctx: Ctx, contents: Contents) -> None:
    """Fill the build's tables in one transaction as builder; the index on the vectors last."""
    b = ctx.build_id
    data = contents.data
    conn = connect_serving(settings, "builder")
    try:
        with conn.transaction(), conn.cursor() as cur:
            for node in plan["nodes"]:
                columns = ["id"] + [c["name"] for c in node["columns"]] + list(TAGS)
                _insert(cur, b, node["build_table"], columns,
                        [data.nodes[node["build_table"]][k] for k in sorted(data.nodes.get(node["build_table"], {}))])
            for edge in plan["edges"]:
                columns = ["src_id", "dst_id"] + [a["name"] for a in edge.get("attributes", [])] + ["weight"] + list(TAGS)
                rows = data.edges.get(edge["build_table"], {})
                _insert(cur, b, edge["build_table"], columns, [rows[k] for k in sorted(rows)])
            for table, rows in contents.derived.items():
                _insert(cur, b, table, ["src_id", "dst_id", "score", "method", "walls", "residency"], rows)
            _insert(cur, b, "score", ["metric", "node_class", "node_id", "value", "rank", "walls"], contents.scores)
            for table, rows in contents.reach.items():
                _insert(cur, b, table, ["src_id", "dst_id", "depth", "path_weight", "walls"], rows)
            chunk_rows = [dict(c, embedding=_vector(c["embedding"])) for c in contents.chunks]
            _insert(cur, b, "chunk", ["chunk_id", "subject_class", "subject_id", "refs", "profile", "text",
                                      "embedding", "walls", "residency", "source", "valid_from", "known_at"],
                    chunk_rows)
            _insert(cur, b, "tick_slice", ["series_id", "subject_class", "subject_id", "kind", "ts", "value", "unit",
                                           "walls", "residency", "known_at", "source"], data.series)
            _insert(cur, b, "source_stamp", ["data_product", "owner", "quality_score", "freshness_target_seconds",
                                             "last_loaded_at", "freshness_ok", "synthetic", "records_availability"],
                    contents.stamps)
            _insert(cur, b, "build_identity", list(contents.identity), [contents.identity])
            cur.execute(sql.SQL("INSERT INTO {}.manifest (document, sha256) VALUES (%s::jsonb, %s)").format(_ident(b)),
                        (json.dumps(contents.manifest, sort_keys=True), contents.manifest_sha256))
            cur.execute(sql.SQL("INSERT INTO {}.withheld_count (items_outside_view, computed_at) VALUES (%s, %s)")
                        .format(_ident(b)), (contents.items_outside_view, ctx.cutoff))
            cur.execute(sql.SQL("CREATE INDEX chunk_embedding ON {}.chunk USING hnsw (embedding public.vector_cosine_ops)")
                        .format(_ident(b)))
            for edge in plan["edges"]:
                cur.execute(sql.SQL("CREATE INDEX {} ON {}.{} (dst_id)").format(
                    _ident(edge["build_table"] + "_dst"), _ident(b), _ident(edge["build_table"])))
    except psycopg.OperationalError:
        raise DatabaseDown("serving_db") from None
    finally:
        conn.close()


# ------------------------------------------------------------------ lock, drop, list


def lock(settings, build_id: str, password: str) -> None:
    conn = connect_serving(settings, "builder", autocommit=True)
    try:
        conn.execute("SELECT ctl.lock_build(%s, %s)", (build_id, password))
    except psycopg.OperationalError:
        raise DatabaseDown("serving_db") from None
    finally:
        conn.close()


def list_builds(settings) -> list[dict]:
    conn = connect_serving(settings, "builder", autocommit=True)
    try:
        rows = conn.execute("SELECT build_id, locked, reader_exists FROM ctl.list_builds()").fetchall()
    except psycopg.OperationalError:
        raise DatabaseDown("serving_db") from None
    finally:
        conn.close()
    return [{"build_id": r[0], "locked": r[1], "reader_exists": r[2]} for r in rows]


def drop(settings, build_id: str) -> bool:
    """Drop a build whatever state it is in: ctl.drop_build when it is locked (schema, vectors
    and reader role), DROP SCHEMA as builder when it is not. Safe to repeat. True if something
    was there."""
    if not BUILD_ID.fullmatch(build_id):
        raise ValueError("a build id is b_ + 32 hex")
    conn = connect_serving(settings, "builder", autocommit=True)
    try:
        row = conn.execute("SELECT locked, reader_exists FROM ctl.list_builds() WHERE build_id = %s",
                           (build_id,)).fetchone()
        reader = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", ("r_" + build_id[2:],)).fetchone()
        if row is None and reader is None:
            return False
        if (row is not None and row[0]) or reader is not None:
            conn.execute("SELECT ctl.drop_build(%s)", (build_id,))
        else:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(_ident(build_id)))
        return True
    except psycopg.OperationalError:
        raise DatabaseDown("serving_db") from None
    finally:
        conn.close()


# ------------------------------------------------------------------ drawing 07: the export to a Neo4j slot


def export_rows(settings, tables: dict, ctx: Ctx, reader_password: str) -> tuple[dict, dict]:
    """After the lock (5n): the rows of the tables the export plan names ({table: [columns]},
    n_ and e_ tables only) and the build_identity row, read as the build's own reader r_<hex>
    in one read-only REPEATABLE READ transaction, ordered by each table's primary key
    (data-model.md 3.5). The builder has no right left on the schema after the lock."""
    b = ctx.build_id
    out: dict = {}
    conn = connect_serving(settings, ctx.reader, reader_password)
    try:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        with conn.transaction(), conn.cursor() as cur:
            for table, columns in tables.items():
                if not table.startswith(("n_", "e_")):
                    raise ValueError("only n_ and e_ tables are exported")
                order = ["id"] if table.startswith("n_") else ["src_id", "dst_id"]
                cur.execute(sql.SQL("SELECT {} FROM {}.{} ORDER BY {}").format(
                    sql.SQL(", ").join(_ident(c) for c in columns), _ident(b), _ident(table),
                    sql.SQL(", ").join(_ident(c) for c in order)))
                out[table] = [dict(zip(columns, row)) for row in cur.fetchall()]
            cur.execute(sql.SQL("SELECT build_id, projection, wall_scope, region, as_of, known_at, cutoff, "
                                "manifest_sha256 FROM {}.build_identity").format(_ident(b)))
            names = [d.name for d in cur.description]
            rows = cur.fetchall()
    except psycopg.OperationalError:
        raise DatabaseDown("serving_db") from None
    finally:
        conn.close()
    if len(rows) != 1:
        raise ValueError("a build has exactly one build_identity row")
    return out, dict(zip(names, rows[0]))


# ------------------------------------------------------------------ structural tests S1 to S6

_WALL_LITERAL = re.compile(r"'((?:[^']|'')*)'")


def constraint_walls(definition: str) -> set[str]:
    """The wall ids named in a constraint definition such as
    CHECK ((walls <@ ARRAY['M-EU-001'::text])) or CHECK ((walls <@ ARRAY[]::text[]))."""
    return {m.group(1).replace("''", "'") for m in _WALL_LITERAL.finditer(definition)}


def walled_tables(cur, build_id: str) -> list[str]:
    cur.execute("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'walls' AND NOT a.attisdropped "
                "WHERE n.nspname = %s AND c.relkind IN ('r', 'p') ORDER BY c.relname", (build_id,))
    return [r[0] for r in cur.fetchall()]


def structural_db(settings, ctx: Ctx, registry_walls: list, manifest_counts: dict, reader_password: str) -> list[str]:
    """S1 to S4 as build_verifier, S5 and S6 as the build's new reader. Returns the ids of the
    failed tests; [] when all passed."""
    failed: list[str] = []
    b = ctx.build_id
    want = set(registry_walls)
    conn = connect_serving(settings, "build_verifier", autocommit=True)
    try:
        cur = conn.cursor()
        tables = walled_tables(cur, b)
        # S1: walls_in_scope on every table with walls, validated, naming exactly the walls.
        s1 = bool(tables)
        for table in tables:
            cur.execute("SELECT convalidated, pg_get_constraintdef(c.oid) FROM pg_constraint c "
                        "JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace "
                        "WHERE n.nspname = %s AND t.relname = %s AND c.conname = 'walls_in_scope' AND c.contype = 'c'",
                        (b, table))
            row = cur.fetchone()
            if row is None or not row[0] or "walls <@ ARRAY[" not in row[1] or constraint_walls(row[1]) != want:
                s1 = False
        if not s1:
            failed.append("S1")
        # S2: an independent recount of rows with a wall outside the scope.
        outside = 0
        for table in tables:
            cur.execute(sql.SQL("SELECT count(*) FROM {}.{} WHERE NOT (walls <@ %s::text[])").format(
                _ident(b), _ident(table)), (walls_literal(registry_walls),))
            outside += cur.fetchone()[0]
        if outside:
            failed.append("S2")
        # S3: identity row, manifest hash, row counts.
        s3 = True
        cur.execute(sql.SQL("SELECT build_id, projection, wall_scope, region, manifest_sha256 FROM {}.build_identity")
                    .format(_ident(b)))
        identity = cur.fetchall()
        cur.execute(sql.SQL("SELECT document, sha256 FROM {}.manifest").format(_ident(b)))
        manifest = cur.fetchall()
        if (len(identity) != 1 or identity[0][:4] != (b, ctx.projection, ctx.wall_scope, ctx.region)
                or len(manifest) != 1):
            s3 = False
        else:
            from app.manifest import sha256_of  # noqa: PLC0415 (one place computes the hash)
            document, stored = manifest[0]
            if not (stored == identity[0][4] == sha256_of(document)):
                s3 = False
            for table, count in (manifest_counts or {}).items():
                cur.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(_ident(b), _ident(table)))
                if cur.fetchone()[0] != count:
                    s3 = False
        if not s3:
            failed.append("S3")
        # S4: build_owner owns everything; builder holds no right.
        cur.execute("SELECT r.rolname FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner WHERE n.nspname = %s",
                    (b,))
        owner = cur.fetchone()
        cur.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = %s AND c.relowner <> 'build_owner'::regrole", (b,))
        foreign = cur.fetchone()[0]
        cur.execute("SELECT bool_or(has_table_privilege('builder', c.oid, "
                    "'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')) "
                    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm')", (b,))
        table_rights = cur.fetchone()[0]
        cur.execute("SELECT has_schema_privilege('builder', %s, 'CREATE') OR has_schema_privilege('builder', %s, 'USAGE')",
                    (b, b))
        schema_rights = cur.fetchone()[0]
        if owner is None or owner[0] != "build_owner" or foreign or table_rights or schema_rights:
            failed.append("S4")
        cur.execute("SELECT nspname FROM pg_namespace WHERE nspname ~ '^b_[0-9a-f]{32}$' AND nspname <> %s "
                    "ORDER BY nspname", (b,))
        others = [r[0] for r in cur.fetchall()]
    except psycopg.OperationalError:
        raise DatabaseDown("serving_db") from None
    finally:
        conn.close()
    failed.extend(reader_checks(settings, ctx, others, reader_password))
    return failed


def reader_checks(settings, ctx: Ctx, others: list[str], password: str) -> list[str]:
    """S5: the new reader is refused on a table of every other build. S6: it can read its own
    tables and cannot write them."""
    failed = []
    conn = connect_serving(settings, ctx.reader, password, autocommit=True)
    try:
        s5 = True
        for other in others:
            try:
                conn.execute(sql.SQL("SELECT 1 FROM {}.build_identity LIMIT 1").format(_ident(other)))
                s5 = False
            except psycopg.errors.InsufficientPrivilege:
                pass
            except psycopg.errors.UndefinedTable:
                pass  # dropped meanwhile
        if not s5:
            failed.append("S5")
        s6 = True
        try:
            if conn.execute("SELECT count(*) FROM build_identity").fetchone()[0] != 1:
                s6 = False
        except psycopg.Error:
            s6 = False
        try:
            conn.execute("INSERT INTO build_identity (build_id, projection, wall_scope, region, as_of, known_at, "
                         "cutoff, synthetic, resident, manifest_sha256) VALUES ('x', 'x', 'x', 'x', now(), now(), "
                         "now(), true, true, 'x')")
            s6 = False
        except (psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction):
            pass  # refused, as it must be
        if not s6:
            failed.append("S6")
    except psycopg.OperationalError:
        raise DatabaseDown("serving_db") from None
    finally:
        conn.close()
    return failed


def class_of_table(table: str) -> str:
    return node_class(table)
