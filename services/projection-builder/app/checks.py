"""Publish tests S1 to S6 (projection-builder.md, section 7): the database side.

S1 to S4 run as build_verifier (read-only, independent of the builder's own bookkeeping),
S5 and S6 as the build's new reader role. Each returns the ids of the failed tests; never a value.
"""

import hashlib
import json
import re

import psycopg
from psycopg import sql

from ifp_common.envelope import canonical_json

from app.build import Job, serving_conninfo, walls_literal

_QUOTED = re.compile(r"'([^']*)'::text")


def structural(settings, job: Job) -> list[str]:
    failed: list[str] = []
    schema = job.build_id
    with psycopg.connect(**serving_conninfo(settings, "build_verifier"), autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("SELECT c.relname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid"
                    " JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE n.nspname = %s AND c.relkind = 'r' AND a.attname = 'walls' AND NOT a.attisdropped",
                    (schema,))
        walled = sorted(row[0] for row in cur.fetchall())
        # S1: the check exists on every walled table, is validated, and names exactly the scope's walls.
        for table in walled:
            cur.execute("SELECT convalidated, pg_get_constraintdef(o.oid) FROM pg_constraint o"
                        " JOIN pg_class c ON c.oid = o.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace"
                        " WHERE n.nspname = %s AND c.relname = %s AND o.conname = 'walls_in_scope' AND o.contype = 'c'",
                        (schema, table))
            row = cur.fetchone()
            if row is None or not row[0] or not row[1].startswith("CHECK ((walls <@ ARRAY[") \
                    or sorted(_QUOTED.findall(row[1])) != sorted(job.walls):
                failed.append("S1")
                break
        # S2: independent recount of rows with a wall outside the scope.
        outside = 0
        for table in walled:
            cur.execute(sql.SQL("SELECT count(*) FROM {} WHERE NOT (walls <@ %s::text[])").format(
                sql.Identifier(schema, table)), (walls_literal(job.walls),))
            outside += cur.fetchone()[0]
        if outside != 0:
            failed.append("S2")
        # S3: identity, manifest hash, row counts.
        cur.execute(sql.SQL("SELECT build_id, projection, wall_scope, region, manifest_sha256 FROM {}").format(
            sql.Identifier(schema, "build_identity")))
        identity = cur.fetchall()
        cur.execute(sql.SQL("SELECT document, sha256 FROM {}").format(sql.Identifier(schema, "manifest")))
        manifest = cur.fetchall()
        ok = len(identity) == 1 and len(manifest) == 1
        if ok:
            document, digest = manifest[0]
            document = document if isinstance(document, dict) else json.loads(document)
            ok = (identity[0][:4] == (job.build_id, job.projection, job.wall_scope, job.region)
                  and identity[0][4] == digest == job.manifest_sha256
                  and hashlib.sha256(canonical_json(document)).hexdigest() == digest)
            for table, count in document.get("row_counts", {}).items():
                cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, table)))
                ok = ok and cur.fetchone()[0] == count
        if not ok:
            failed.append("S3")
        # S4: owned by build_owner; builder holds no right.
        cur.execute("SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = %s", (schema,))
        owner = cur.fetchone()
        cur.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE n.nspname = %s AND c.relkind IN ('r','v','m','S','i')"
                    " AND (pg_get_userbyid(c.relowner) <> 'build_owner'"
                    "  OR (c.relkind = 'r' AND (has_table_privilege('builder', c.oid, 'SELECT')"
                    "      OR has_table_privilege('builder', c.oid, 'INSERT'))))", (schema,))
        if owner is None or owner[0] != "build_owner" or cur.fetchone()[0] != 0 \
                or _has_schema_right(cur, schema):
            failed.append("S4")
        cur.execute("SELECT nspname FROM pg_namespace WHERE nspname ~ '^b_[0-9a-f]{32}$' AND nspname <> %s",
                    (schema,))
        others = sorted(row[0] for row in cur.fetchall())
    reader = "r_" + schema[2:]
    with psycopg.connect(**serving_conninfo(settings, reader, job.password), autocommit=True) as conn:
        # S5: every other build refuses this reader.
        for other in others:
            try:
                conn.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(other, "build_identity")))
                failed.append("S5")
                break
            except psycopg.errors.InsufficientPrivilege:
                pass
            except psycopg.errors.UndefinedTable:
                pass
        # S6: its own tables can be read, not written.
        try:
            conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, "build_identity")))
            try:
                conn.execute(sql.SQL("INSERT INTO {} (one_row, items_outside_view, computed_at)"
                                     " VALUES (true, 0, now())").format(sql.Identifier(schema, "withheld_count")))
                failed.append("S6")
            except (psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction):
                pass
        except psycopg.Error:
            failed.append("S6")
    return failed


def _has_schema_right(cur, schema: str) -> bool:
    cur.execute("SELECT has_schema_privilege('builder', %s, 'USAGE') OR has_schema_privilege('builder', %s, 'CREATE')",
                (schema, schema))
    return bool(cur.fetchone()[0])
