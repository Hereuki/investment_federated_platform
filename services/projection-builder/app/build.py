"""The five build steps (projection-builder.md, section 5), the lock and the drop.

Runs in a worker thread: plain psycopg and httpx, no event loop. Every read of one build is
done in ONE read-only REPEATABLE READ transaction on record-db as builder_reader, opened with
SET LOCAL ifp.walls (row-level security, data-model.md 2.5). Everything written to serving-db
is written in ONE transaction as builder, so a failure leaves no half-made schema.
"""

import datetime
import decimal
import hashlib
import re
import secrets
import time
from dataclasses import dataclass, field

import httpx
import psycopg
from psycopg import sql

from ifp_common import clock
from ifp_common.envelope import canonical_json
from ifp_common.logging import log_event

from app.questions import fixed

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384
_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")
_IDENT = re.compile(r"^[a-z][a-z0-9_]*$")
_REC_TABLE = re.compile(r"^rec\.[a-z][a-z0-9_]*$")
_WALL = re.compile(r"^[A-Z0-9-]{1,40}$")
_SQL_TYPES = {"text", "numeric", "bigint", "boolean", "date", "timestamptz"}
_TAGS = ("walls", "residency", "valid_from", "valid_to", "known_at", "source")
_PLACEHOLDER = re.compile(r"\{([A-Za-z][A-Za-z0-9]*)(?:\.([A-Za-z][A-Za-z0-9]*))?\}")


class BuildFailed(Exception):
    """The build fails with a registry failure code; never tried again."""

    def __init__(self, code: str, step: str):
        super().__init__(code)
        self.code = code
        self.step = step


class DependencyDown(Exception):
    """A dependency did not answer: the request is tried again (at most BUILDER_MAX_ATTEMPTS)."""

    def __init__(self, dependency: str, step: str):
        super().__init__(dependency)
        self.dependency = dependency
        self.step = step


@dataclass
class Job:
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
    publish_tests_mode: str = "full"
    tests_planned: int = 0
    # filled by the build
    manifest: dict = field(default_factory=dict)
    manifest_sha256: str = ""
    row_counts: dict = field(default_factory=dict)
    password: str = ""
    locked: bool = False


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def walls_literal(walls: list) -> str:
    for wall in walls:
        if not _WALL.fullmatch(wall):
            raise ValueError("a wall id has an unexpected form")
    return "{" + ",".join(sorted(walls)) + "}"


def _ident(name: str) -> str:
    if not _IDENT.fullmatch(name):
        raise ValueError("an identifier of the plan has an unexpected form")
    return name


def _record_conninfo(settings) -> dict:
    return dict(host=settings.record_db_host, port=settings.record_db_port, dbname=settings.record_db_name,
                user="builder_reader", password=settings.ifp_pw_builder_reader.get_secret_value(),
                connect_timeout=10, application_name="projection-builder")


def serving_conninfo(settings, role: str, password: str | None = None) -> dict:
    secret = {"builder": settings.ifp_pw_builder, "build_verifier": settings.ifp_pw_build_verifier}.get(role)
    return dict(host=settings.serving_db_host, port=settings.serving_db_port, dbname=settings.serving_db_name,
                user=role, password=password if password is not None else secret.get_secret_value(),
                connect_timeout=10, application_name="projection-builder")


# ---------------------------------------------------------------------------- step 1: select

_NODE_SQL = """
WITH known AS (
  SELECT DISTINCT ON ({key}, valid_from) *
  FROM {table}
  WHERE known_at <= %(known_at)s AND recorded_at <= %(cutoff)s AND source = ANY(%(sources)s)
    AND walls <@ %(walls)s::text[] AND residency IN ('GLOBAL', %(region)s)
  ORDER BY {key}, valid_from, known_at DESC, recorded_at DESC, row_id DESC
)
SELECT DISTINCT ON ({key}) {columns}
FROM known
WHERE NOT retracted AND valid_from <= %(as_of)s AND (valid_to IS NULL OR valid_to > %(as_of)s)
ORDER BY {key}, valid_from DESC
"""


def _select(cur, record_table: str, key: list[str], columns: list[str], params: dict) -> list[dict]:
    if not _REC_TABLE.fullmatch(record_table):
        raise ValueError("a record table of the plan has an unexpected form")
    schema, table = record_table.split(".")
    query = sql.SQL(_NODE_SQL).format(
        table=sql.Identifier(schema, table),
        key=sql.SQL(", ").join(sql.Identifier(k) for k in key),
        columns=sql.SQL(", ").join(sql.Identifier(c) for c in key + columns + list(_TAGS)),
    )
    cur.execute(query, params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def select(settings, plan: dict, job: Job) -> dict:
    """Step 1 and the withheld count of step 5, in one record transaction."""
    params = {"known_at": job.known_at, "cutoff": job.cutoff, "as_of": job.as_of,
              "sources": list(plan["sources"]), "walls": walls_literal(job.walls), "region": job.region}
    try:
        conn = psycopg.connect(**_record_conninfo(settings))
    except psycopg.OperationalError:
        raise DependencyDown("record_db", "select") from None
    try:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        with conn.transaction(), conn.cursor() as cur:
            # Before anything else: the build's wall scope. Row-level security does the rest.
            cur.execute("SELECT set_config('ifp.walls', %s, true)", (walls_literal(job.walls),))
            cur.execute("SELECT product_id, synthetic, records_availability FROM ctl.data_product"
                        " WHERE product_id = ANY(%s)", (list(plan["sources"]),))
            products = {row[0]: {"synthetic": row[1], "records_availability": row[2]} for row in cur.fetchall()}
            missing = sorted(set(plan["sources"]) - set(products))
            if missing:
                log_event("source_not_registered", "error", ids={"build_id": job.build_id}, count=len(missing))
                raise BuildFailed("source_not_registered", "select")
            nodes: dict[str, dict] = {}
            for node in plan["nodes"]:
                columns = [_ident(c["name"]) for c in node["columns"]]
                rows = _select(cur, node["record_table"], ["id"], columns, params)
                nodes[node["build_table"]] = {row["id"]: row for row in rows}
            edges: dict[str, list] = {}
            left_out = 0
            for edge in plan["edges"]:
                columns = [_ident(a["name"]) for a in edge.get("attributes", [])]
                rows = _select(cur, edge["record_table"], ["src_id", "dst_id"], columns, params)
                kept = [r for r in rows if r["src_id"] in nodes[edge["from"]] and r["dst_id"] in nodes[edge["to"]]]
                left_out += len(rows) - len(kept)
                edges[edge["build_table"]] = kept
            tables = [n["record_table"] for n in plan["nodes"]] + [e["record_table"] for e in plan["edges"]]
            cur.execute("SELECT ctl.count_outside_scope(%s, %s::text[], %s, %s, %s)",
                        (tables, walls_literal(job.walls), job.as_of, job.known_at, job.cutoff))
            outside = int(cur.fetchone()[0])
    except psycopg.OperationalError:
        raise DependencyDown("record_db", "select") from None
    finally:
        conn.close()
    log_event("selected", ids={"build_id": job.build_id}, nodes=sum(len(v) for v in nodes.values()),
              edges=sum(len(v) for v in edges.values()), edges_left_out=left_out)
    return {"products": products, "nodes": nodes, "edges": edges, "items_outside_view": outside}


# ---------------------------------------------------------------------------- step 2: weight

def weigh(plan: dict, data: dict) -> None:
    for edge in plan["edges"]:
        rule = edge.get("weight") or {}
        for row in data["edges"][edge["build_table"]]:
            value = None
            if rule.get("kind") == "constant":
                value = decimal.Decimal(str(rule["value"]))
            elif rule.get("kind") == "attribute":
                if rule["table"] == edge["build_table"]:
                    source = row
                elif rule["table"] == edge["from"]:
                    source = data["nodes"][edge["from"]][row["src_id"]]
                else:
                    source = data["nodes"][edge["to"]][row["dst_id"]]
                raw = source.get(rule["column"])
                if raw is not None:
                    value = decimal.Decimal(str(raw)) * decimal.Decimal(str(rule["scale"]))
            row["weight"] = float(value) if value is not None else 1.0


# ---------------------------------------------------------------------------- step 4: chunks

def _scales(plan: dict) -> dict:
    return {n["build_table"]: {c["name"]: c.get("scale") for c in n["columns"]} for n in plan["nodes"]}


def _written(value, scale) -> str:
    if value is None:
        return ""
    if isinstance(value, decimal.Decimal):
        return fixed(value, scale) if scale is not None else format(value.normalize(), "f")
    return str(value)


def _neighbours(plan_edges: dict, data: dict, table: str, edge_table: str, reverse: bool, ids: set) -> tuple:
    edge = plan_edges[edge_table]
    rows = data["edges"][edge_table]
    if not reverse:
        return edge["to"], {r["dst_id"] for r in rows if r["src_id"] in ids}
    return edge["from"], {r["src_id"] for r in rows if r["dst_id"] in ids}


def chunks(plan: dict, data: dict) -> list[dict]:
    """Text, id, tags and references of every chunk (vectors come later)."""
    plan_edges = {e["build_table"]: e for e in plan["edges"]}
    scales = _scales(plan)
    names = []
    for table, rows in data["nodes"].items():
        for node_id, row in rows.items():
            name = row.get("name")
            if isinstance(name, str) and len(name) >= 4:
                pattern = re.compile(r"(?<![^\W_])" + re.escape(name) + r"(?![^\W_])")
                names.append((pattern, f"{table[2:]}/{node_id}"))
    out = []
    for profile in plan.get("chunks", []):
        subject_table = profile["subject"]
        for subject_id in sorted(data["nodes"][subject_table]):
            row = data["nodes"][subject_table][subject_id]

            def put(match: re.Match) -> str:
                first, second = match.group(1), match.group(2)
                if second is None:
                    return _written(row.get(snake(first)), scales[subject_table].get(snake(first)))
                edge_table = "e_" + snake(first)
                edge = plan_edges.get(edge_table)
                if edge is None:
                    return ""
                reverse = edge["from"] != subject_table
                target_table, targets = _neighbours(plan_edges, data, subject_table, edge_table, reverse, {subject_id})
                column = snake(second)
                return ", ".join(_written(data["nodes"][target_table][t].get(column),
                                          scales[target_table].get(column)) for t in sorted(targets))

            text = _PLACEHOLDER.sub(put, profile["text"])
            refs = {f"{subject_table[2:]}/{subject_id}"}
            for path in profile.get("refs", []):
                table, ids = subject_table, {subject_id}
                for step in path:
                    table, ids = _neighbours(plan_edges, data, table, step["edge"], bool(step.get("reverse")), ids)
                    refs.update(f"{table[2:]}/{i}" for i in ids)
            for pattern, ref in names:
                if pattern.search(text):
                    refs.add(ref)
            out.append({
                "chunk_id": f"{profile['profile']}:{subject_table[2:]}/{subject_id}",
                "subject_class": subject_table[2:], "subject_id": subject_id, "refs": sorted(refs),
                "profile": profile["profile"], "text": text,
                "walls": row["walls"], "residency": row["residency"], "source": row["source"],
                "valid_from": row["valid_from"], "known_at": row["known_at"],
            })
    return out


def embed(settings, job: Job, texts: list[str]) -> list[list[float]]:
    """POST /embed in batches (api/embedding.md, 4.1 and 5)."""
    vectors: list[list[float]] = []
    with httpx.Client(base_url=settings.embedding_url, timeout=10.0, trust_env=False) as client:
        for start in range(0, len(texts), settings.builder_embed_batch):
            batch = texts[start:start + settings.builder_embed_batch]
            for attempt in range(4):
                try:
                    response = client.post("/embed", json={"inputs": batch, "normalize": True, "truncate": True})
                except httpx.HTTPError:
                    raise DependencyDown("embedding", "embed") from None
                if response.status_code == 429 and attempt < 3:
                    time.sleep(1)
                    continue
                break
            status = response.status_code
            if status == 200:
                try:
                    answer = response.json()
                except ValueError:
                    raise DependencyDown("embedding", "embed") from None
                if not isinstance(answer, list) or len(answer) != len(batch):
                    raise DependencyDown("embedding", "embed")
                for vector in answer:
                    if not isinstance(vector, list) or len(vector) != DIMENSIONS:
                        raise BuildFailed("embedding_dimension_mismatch", "embed")
                    vectors.append([float(x) for x in vector])
            elif 400 <= status < 500 and status != 429:
                log_event("embedding_caller_error", "error", ids={"build_id": job.build_id},
                          status=status, texts=len(batch))
                raise BuildFailed("dependency_unavailable", "embed")
            else:
                raise DependencyDown("embedding", "embed")
    return vectors


# ---------------------------------------------------------------------------- write, step 5

def _create(cur, schema: str, table: str, columns: list, check_walls: list | None, extra: list) -> None:
    parts = [sql.SQL("{} {}").format(sql.Identifier(name), sql.SQL(kind)) for name, kind in columns]
    if check_walls is not None:
        parts.append(sql.SQL("CONSTRAINT walls_in_scope CHECK (walls <@ ARRAY[{}]::text[])").format(
            sql.SQL(", ").join(sql.Literal(w) for w in sorted(check_walls))))
    parts.extend(sql.SQL(e) for e in extra)
    cur.execute(sql.SQL("CREATE TABLE {} ({})").format(sql.Identifier(schema, table), sql.SQL(", ").join(parts)))


def _insert(cur, schema: str, table: str, names: list, rows: list, casts: dict | None = None) -> None:
    if not rows:
        return
    casts = casts or {}
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(schema, table), sql.SQL(", ").join(sql.Identifier(n) for n in names),
        sql.SQL(", ").join(sql.SQL("%s" + casts.get(n, "")) for n in names))
    cur.executemany(query, [[row.get(n) for n in names] for row in rows])


_TAG_COLUMNS = [("walls", "text[] NOT NULL"), ("residency", "text NOT NULL"), ("valid_from", "date NOT NULL"),
                ("valid_to", "date"), ("known_at", "timestamptz NOT NULL"), ("source", "text NOT NULL")]


def write(settings, plan: dict, job: Job, data: dict, chunk_rows: list, release: dict,
          contract_version: str, mapping_version: str, policy_version: str) -> None:
    """Create and fill the build schema, with stamps, manifest and identity, in one transaction."""
    schema = job.build_id
    if not _BUILD_ID.fullmatch(schema):
        raise ValueError("build id")
    row_counts = {n["build_table"]: len(data["nodes"][n["build_table"]]) for n in plan["nodes"]}
    row_counts.update({e["build_table"]: len(data["edges"][e["build_table"]]) for e in plan["edges"]})
    row_counts["chunk"] = len(chunk_rows)
    if sum(row_counts.values()) > min(int(plan["row_cap"]), settings.build_row_cap):
        raise BuildFailed("row_cap_exceeded", "publish")
    products = data["products"]
    synthetic = bool(products) and all(p["synthetic"] for p in products.values())
    resident = any(r["residency"] != "GLOBAL" for rows in data["nodes"].values() for r in rows.values()) or any(
        r["residency"] != "GLOBAL" for rows in data["edges"].values() for r in rows)
    now = clock.ts(clock.now())
    manifest = {
        "build_id": job.build_id, "projection": job.projection, "wall_scope": job.wall_scope,
        "walls": sorted(job.walls), "region": job.region, "kind": job.kind,
        "time_pair": {"mode": job.time_mode, "as_of": job.as_of.isoformat(), "known_at": clock.ts(job.known_at)},
        "data_cutoff": clock.ts(job.cutoff), "spec_version": plan.get("version", "1.0.0"),
        "contract_version": contract_version, "ontology_version": release.get("ontology_version"),
        "mapping_version": mapping_version, "policy_version": policy_version, "release": release.get("release"),
        "embedding_model": EMBEDDING_MODEL, "embedding_dimensions": DIMENSIONS,
        "sources": [{"data_product": p, "last_batch_id": None, "synthetic": products[p]["synthetic"],
                     "records_availability": products[p]["records_availability"]} for p in sorted(products)],
        "sources_left_out": [], "row_counts": dict(sorted(row_counts.items())), "synthetic": synthetic, "resident": resident,
        "items_outside_view": data["items_outside_view"],
        "publish_tests": {"mode": job.publish_tests_mode, "passed": job.tests_planned, "failed": 0},
        "built_at": now,
    }
    digest = hashlib.sha256(canonical_json(manifest)).hexdigest()
    try:
        conn = psycopg.connect(**serving_conninfo(settings, "builder"))
    except psycopg.OperationalError:
        raise DependencyDown("serving_db", "publish") from None
    try:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            for node in plan["nodes"]:
                cols = [("id", "text PRIMARY KEY")]
                for c in node["columns"]:
                    if c["type"] not in _SQL_TYPES:
                        raise ValueError("a column type of the plan is unknown")
                    cols.append((_ident(c["name"]), c["type"]))
                _create(cur, schema, node["build_table"], cols + _TAG_COLUMNS, job.walls, [])
                _insert(cur, schema, node["build_table"], [n for n, _ in cols + _TAG_COLUMNS],
                        list(data["nodes"][node["build_table"]].values()))
            for edge in plan["edges"]:
                cols = [("src_id", "text NOT NULL"), ("dst_id", "text NOT NULL")]
                cols += [(_ident(a["name"]), a["type"]) for a in edge.get("attributes", [])]
                cols += [("weight", "double precision NOT NULL DEFAULT 1")]
                extra = ["PRIMARY KEY (src_id, dst_id)",
                         f'FOREIGN KEY (src_id) REFERENCES "{schema}".{_ident(edge["from"])} (id)',
                         f'FOREIGN KEY (dst_id) REFERENCES "{schema}".{_ident(edge["to"])} (id)']
                _create(cur, schema, edge["build_table"], cols + _TAG_COLUMNS, job.walls, extra)
                _insert(cur, schema, edge["build_table"], [n for n, _ in cols + _TAG_COLUMNS],
                        data["edges"][edge["build_table"]])
            _create(cur, schema, "chunk", [
                ("chunk_id", "text PRIMARY KEY"), ("subject_class", "text NOT NULL"), ("subject_id", "text NOT NULL"),
                ("refs", "text[] NOT NULL"), ("profile", "text NOT NULL"), ("text", "text NOT NULL"),
                ("embedding", "public.vector(384) NOT NULL"), ("walls", "text[] NOT NULL"),
                ("residency", "text NOT NULL"), ("source", "text"), ("valid_from", "date"), ("known_at", "timestamptz"),
            ], job.walls, [])
            _insert(cur, schema, "chunk", ["chunk_id", "subject_class", "subject_id", "refs", "profile", "text",
                                           "embedding", "walls", "residency", "source", "valid_from", "known_at"],
                    chunk_rows, {"embedding": "::public.vector"})
            cur.execute(sql.SQL("CREATE INDEX ON {} USING hnsw (embedding public.vector_cosine_ops)").format(
                sql.Identifier(schema, "chunk")))
            _create(cur, schema, "source_stamp", [
                ("data_product", "text PRIMARY KEY"), ("owner", "text NOT NULL"), ("quality_score", "numeric(4,3)"),
                ("freshness_target_seconds", "integer NOT NULL"), ("last_loaded_at", "timestamptz"),
                ("freshness_ok", "boolean NOT NULL"), ("synthetic", "boolean NOT NULL"),
                ("records_availability", "boolean NOT NULL")], None, [])
            _insert(cur, schema, "source_stamp", ["data_product", "owner", "quality_score", "freshness_target_seconds",
                                                  "last_loaded_at", "freshness_ok", "synthetic", "records_availability"],
                    [{"data_product": p, "owner": "unknown", "quality_score": None, "freshness_target_seconds": 0,
                      "last_loaded_at": None, "freshness_ok": False, **products[p]} for p in sorted(products)])
            _create(cur, schema, "withheld_count", [
                ("one_row", "boolean PRIMARY KEY DEFAULT true CHECK (one_row)"),
                ("items_outside_view", "bigint NOT NULL"), ("computed_at", "timestamptz NOT NULL")], None, [])
            _insert(cur, schema, "withheld_count", ["items_outside_view", "computed_at"],
                    [{"items_outside_view": data["items_outside_view"], "computed_at": clock.now()}])
            _create(cur, schema, "manifest", [
                ("one_row", "boolean PRIMARY KEY DEFAULT true CHECK (one_row)"),
                ("document", "jsonb NOT NULL"), ("sha256", "text NOT NULL")], None, [])
            cur.execute(sql.SQL("INSERT INTO {} (document, sha256) VALUES (%s::jsonb, %s)").format(
                sql.Identifier(schema, "manifest")), (canonical_json(manifest).decode("utf-8"), digest))
            _create(cur, schema, "build_identity", [
                ("one_row", "boolean PRIMARY KEY DEFAULT true CHECK (one_row)"), ("build_id", "text NOT NULL"),
                ("projection", "text NOT NULL"), ("wall_scope", "text NOT NULL"), ("region", "text NOT NULL"),
                ("as_of", "date NOT NULL"), ("known_at", "timestamptz NOT NULL"), ("cutoff", "timestamptz NOT NULL"),
                ("synthetic", "boolean NOT NULL"), ("resident", "boolean NOT NULL"),
                ("manifest_sha256", "text NOT NULL")], None, [])
            _insert(cur, schema, "build_identity", ["build_id", "projection", "wall_scope", "region", "as_of",
                                                    "known_at", "cutoff", "synthetic", "resident", "manifest_sha256"],
                    [{"build_id": job.build_id, "projection": job.projection, "wall_scope": job.wall_scope,
                      "region": job.region, "as_of": job.as_of, "known_at": job.known_at, "cutoff": job.cutoff,
                      "synthetic": synthetic, "resident": resident, "manifest_sha256": digest}])
    except psycopg.OperationalError:
        raise DependencyDown("serving_db", "publish") from None
    finally:
        conn.close()
    job.manifest, job.manifest_sha256, job.row_counts = manifest, digest, row_counts


def vector_text(vector: list[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def lock(settings, job: Job) -> None:
    job.password = secrets.token_urlsafe(32)
    with psycopg.connect(**serving_conninfo(settings, "builder"), autocommit=True) as conn:
        conn.execute("SELECT ctl.lock_build(%s, %s)", (job.build_id, job.password))
    job.locked = True


def drop(settings, build_id: str) -> None:
    """Safe to repeat; drops a locked or an unlocked schema and the reader role."""
    with psycopg.connect(**serving_conninfo(settings, "builder"), autocommit=True) as conn:
        conn.execute("SELECT ctl.drop_build(%s)", (build_id,))
