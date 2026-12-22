"""Record-table migrations: generated/db/record/ (generated-layout.md 7.2; data-model.md 2).

Additive only. The first release writes 0001 to 0005. After that a released file never
changes: the compiler reads the committed files back and their manifest, compares them with
the ontology, and writes the additions (a new class, relation, property or attribute) into one
new numbered file. A removal, a rename or a change of type does not compile
(breaking_ontology_change).
"""

from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass

from .common import GENERATED_NOTICE, SQL_TYPE, Problem, sha256_hex, snake

FOLDER = "db/record"
READERS = "builder_reader, steward_ro, steward_allwalls"
WHAT_TO_DO = ("A released migration never changes. Keep the old term (mark it in its definition as no longer "
              "used) and add a new one, or, in this build, reset the volumes (docker compose down -v) and "
              "remove generated/db/record/ before compiling again")


@dataclass
class Table:
    name: str  # rec.holding
    keys: list  # ["id"] or ["src_id", "dst_id"]
    columns: list  # [(column, sql type, not null)]
    term: str  # ifp:Holding
    value_terms: dict  # column -> ifp:Holding.weightPct

    @property
    def short(self) -> str:
        return self.name.split(".", 1)[1]


def record_tables(onto) -> list[Table]:
    tables = []
    for cls in onto.classes:
        props = onto.props(cls)
        tables.append(Table(f"rec.{snake(cls)}", ["id"], [(snake(p.name), SQL_TYPE[p.datatype], p.required) for p in props],
                            f"ifp:{cls}", {snake(p.name): f"ifp:{cls}.{p.name}" for p in props}))
    for name, relation in onto.relations.items():
        attrs = relation.attributes
        tables.append(Table(f"rec.rel_{snake(name)}", ["src_id", "dst_id"],
                            [(snake(a.name), SQL_TYPE[a.datatype], False) for a in attrs],
                            f"ifp:{name}", {snake(a.name): f"ifp:{name}.{a.name}" for a in attrs}))
    return sorted(tables, key=lambda t: t.name)


# --- SQL text ------------------------------------------------------------------------------------

CTL = f"""\
-- {GENERATED_NOTICE}
-- Control tables and the trigger functions of EP1 (data-model.md, 2.2, 2.4 and 2.5).

CREATE TABLE ctl.wall (
  wall_id  text PRIMARY KEY,
  kind     text NOT NULL CHECK (kind IN ('mandate', 'restricted_list')),
  label    text NOT NULL
);

CREATE TABLE ctl.data_product (
  product_id           text PRIMARY KEY,
  family               text NOT NULL CHECK (family IN ('market', 'reference', 'alternative', 'internal', 'derived')),
  synthetic            boolean NOT NULL,
  records_availability boolean NOT NULL,
  contract_version     text NOT NULL
);

CREATE TABLE ctl.ingest_batch (
  batch_id      text PRIMARY KEY CHECK (batch_id ~ '^bat_[0-9a-f]{{32}}$'),
  product_id    text NOT NULL REFERENCES ctl.data_product,
  landing_file  text NOT NULL,
  file_sha256   text NOT NULL,
  started_at    timestamptz,
  finished_at   timestamptz,
  rows_read     bigint,
  rows_accepted bigint,
  rows_rejected bigint,
  status        text NOT NULL CHECK (status IN ('running', 'done', 'failed'))
);
CREATE INDEX ingest_batch_file ON ctl.ingest_batch (product_id, landing_file, file_sha256, status);

-- Every wall is a registered wall of this cell, the set is sorted and has no duplicate; the
-- residency is GLOBAL or this cell's region; the source is a registered data product; the
-- writer cannot choose recorded_at.
CREATE FUNCTION ctl.enforce_tags() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  w text;
BEGIN
  IF NEW.walls IS NOT NULL THEN
    IF NEW.walls IS DISTINCT FROM ARRAY(SELECT DISTINCT x FROM unnest(NEW.walls) AS x ORDER BY x) THEN
      RAISE EXCEPTION 'ifp:walls_not_canonical' USING ERRCODE = '23514';
    END IF;
    FOREACH w IN ARRAY NEW.walls LOOP
      IF w IS NULL OR NOT EXISTS (SELECT 1 FROM ctl.wall WHERE wall_id = w) THEN
        RAISE EXCEPTION 'ifp:unknown_wall' USING ERRCODE = '23514';
      END IF;
    END LOOP;
  END IF;
  IF NEW.residency IS DISTINCT FROM 'GLOBAL'
     AND NEW.residency IS DISTINCT FROM current_setting('ifp.region', true) THEN
    RAISE EXCEPTION 'ifp:wrong_residency' USING ERRCODE = '23514';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM ctl.data_product WHERE product_id = NEW.source) THEN
    RAISE EXCEPTION 'ifp:unknown_source' USING ERRCODE = '23514';
  END IF;
  NEW.recorded_at := now();
  RETURN NEW;
END;
$$;

-- Rows are never changed or removed.
CREATE FUNCTION ctl.forbid_change() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RAISE EXCEPTION 'ifp:append_only' USING ERRCODE = '23001';
END;
$$;

-- How many rows of the named record tables, selected by the rule of data-model.md 2.8, have a
-- wall outside p_walls. One number and nothing else.
CREATE FUNCTION ctl.count_outside_scope(p_tables text[], p_walls text[], p_as_of date,
                                        p_known_at timestamptz, p_cutoff timestamptz) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  t text;
  k text;
  n bigint;
  total bigint := 0;
BEGIN
  FOREACH t IN ARRAY p_tables LOOP
    IF t !~ '^rec\\.[a-z_]+$' OR to_regclass(t) IS NULL THEN
      RAISE EXCEPTION 'ifp:unknown_table' USING ERRCODE = '22023';
    END IF;
    k := CASE WHEN t LIKE 'rec.rel\\_%' THEN 'src_id, dst_id' ELSE 'id' END;
    EXECUTE format(
      'WITH known AS (SELECT DISTINCT ON (%1$s, valid_from) * FROM %2$s'
      ' WHERE known_at <= $1 AND recorded_at <= $2'
      ' ORDER BY %1$s, valid_from, known_at DESC, recorded_at DESC, row_id DESC),'
      ' cur AS (SELECT DISTINCT ON (%1$s) * FROM known WHERE NOT retracted AND valid_from <= $3'
      ' AND (valid_to IS NULL OR valid_to > $3) ORDER BY %1$s, valid_from DESC)'
      ' SELECT count(*) FROM cur WHERE NOT (walls <@ $4)', k, t)
      INTO n USING p_known_at, p_cutoff, p_as_of, p_walls;
    total := total + n;
  END LOOP;
  RETURN total;
END;
$$;

REVOKE ALL ON FUNCTION ctl.enforce_tags() FROM PUBLIC;
REVOKE ALL ON FUNCTION ctl.forbid_change() FROM PUBLIC;
REVOKE ALL ON FUNCTION ctl.count_outside_scope(text[], text[], date, timestamptz, timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ctl.count_outside_scope(text[], text[], date, timestamptz, timestamptz) TO builder_reader;

GRANT USAGE ON SCHEMA ctl TO ingest_writer, tick_writer, builder_reader;
GRANT SELECT ON ctl.wall TO ingest_writer, tick_writer;
GRANT SELECT, INSERT ON ctl.data_product TO ingest_writer;
GRANT SELECT ON ctl.data_product TO tick_writer, builder_reader;
GRANT SELECT, INSERT, UPDATE ON ctl.ingest_batch TO ingest_writer;
"""

TAG_COLUMNS = """\
  walls        text[]      NOT NULL CHECK (array_position(walls, NULL) IS NULL),
  residency    text        NOT NULL CHECK (residency IN ('GLOBAL', 'EU', 'US')),
  valid_from   date        NOT NULL,
  valid_to     date        CHECK (valid_to IS NULL OR valid_to > valid_from),
  known_at     timestamptz NOT NULL,
  recorded_at  timestamptz NOT NULL DEFAULT now(),
  source       text        NOT NULL,
  batch_id     text        NOT NULL,
  retracted    boolean     NOT NULL DEFAULT false,"""


def _guards(table: str, short: str, tags: bool = True) -> list[str]:
    lines = []
    if tags:
        lines.append(f"CREATE TRIGGER {short}_tags BEFORE INSERT ON {table}\n"
                     f"  FOR EACH ROW EXECUTE FUNCTION ctl.enforce_tags();")
    lines += [
        f"CREATE TRIGGER {short}_append_only BEFORE UPDATE OR DELETE ON {table}\n"
        f"  FOR EACH ROW EXECUTE FUNCTION ctl.forbid_change();",
        f"CREATE TRIGGER {short}_no_truncate BEFORE TRUNCATE ON {table}\n"
        f"  FOR EACH STATEMENT EXECUTE FUNCTION ctl.forbid_change();",
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;",
    ]
    return lines


def _policies(table: str, writer: str = "ingest_writer") -> list[str]:
    tag = "ingest" if writer == "ingest_writer" else "tick"
    return [
        f"CREATE POLICY ins_{tag} ON {table} FOR INSERT TO {writer} WITH CHECK (true);",
        f"CREATE POLICY sel_{tag} ON {table} FOR SELECT TO {writer} USING (true);",
        f"CREATE POLICY sel_owner ON {table} FOR SELECT TO record_owner USING (true);",
        f"CREATE POLICY sel_builder ON {table} FOR SELECT TO builder_reader\n"
        f"  USING ( walls <@ current_setting('ifp.walls', true)::text[]\n"
        f"          AND residency IN ('GLOBAL', current_setting('ifp.region')) );",
        f"CREATE POLICY sel_steward ON {table} FOR SELECT TO steward_ro USING (walls = '{{}}');",
        f"CREATE POLICY sel_allwalls ON {table} FOR SELECT TO steward_allwalls USING (true);",
        f"GRANT SELECT, INSERT ON {table} TO {writer};",
        f"GRANT SELECT ON {table} TO {READERS};",
    ]


def create_table_sql(table: Table) -> str:
    width = max([12] + [len(c) for c, _, _ in table.columns])
    body = ["  row_id" + " " * (width - 5) + "bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,"]
    body += [f"  {key:<{width}} text        NOT NULL," for key in table.keys]
    body += [f"  {col:<{width}} {sqltype:<11}{' NOT NULL' if required else ''},".rstrip(" ,") + ","
             for col, sqltype, required in table.columns]
    body.append(TAG_COLUMNS)
    body.append(f"  UNIQUE ({', '.join(table.keys)}, valid_from, known_at)")
    keys = ", ".join(table.keys)
    parts = [f"CREATE TABLE {table.name} (\n" + "\n".join(body) + "\n);",
             f"CREATE INDEX {table.short}_pit ON {table.name} ({keys}, valid_from, known_at DESC);",
             f"CREATE INDEX {table.short}_walls ON {table.name} USING gin (walls);"]
    parts += _guards(table.name, table.short)
    parts += _policies(table.name)
    return "\n".join(parts) + "\n"


def view_sql(table: Table, replace: bool = False) -> str:
    keys = ", ".join(table.keys)
    verb = "CREATE OR REPLACE VIEW" if replace else "CREATE VIEW"
    return (
        f"{verb} stw.{table.short} WITH (security_invoker = true) AS\n"
        f"SELECT DISTINCT ON ({keys}) *\n"
        f"FROM (SELECT DISTINCT ON ({keys}, valid_from) * FROM {table.name}\n"
        f"      WHERE known_at <= now() AND recorded_at <= now()\n"
        f"      ORDER BY {keys}, valid_from, known_at DESC, recorded_at DESC, row_id DESC) AS known\n"
        f"WHERE NOT retracted AND valid_from <= current_date AND (valid_to IS NULL OR valid_to > current_date)\n"
        f"ORDER BY {keys}, valid_from DESC;\n"
        f"GRANT SELECT ON stw.{table.short} TO steward_ro, steward_allwalls;\n"
    )


def _rec_file(tables: list[Table]) -> str:
    parts = [f"-- {GENERATED_NOTICE}\n"
             "-- One append-only table per class and per relation (data-model.md, 2.3 to 2.5).\n",
             f"GRANT USAGE ON SCHEMA rec TO ingest_writer, {READERS};\n"]
    parts += [create_table_sql(t) for t in tables]
    return "\n".join(parts)


def _months():
    for year in (2026, 2027):
        for month in range(1, 13):
            nxt = (year + (month == 12), month % 12 + 1)
            yield f"y{year}m{month:02d}", f"{year}-{month:02d}-01", f"{nxt[0]}-{nxt[1]:02d}-01"


def _ts_file() -> str:
    out = [f"-- {GENERATED_NOTICE}\n"
           "-- Series and tick history, partitioned by month (data-model.md, 2.7).\n",
           f"GRANT USAGE ON SCHEMA ts TO ingest_writer, tick_writer, {READERS};\n"]
    tags = ("  walls         text[]        NOT NULL CHECK (array_position(walls, NULL) IS NULL),\n"
            "  residency     text          NOT NULL CHECK (residency IN ('GLOBAL', 'EU', 'US')),\n"
            "  known_at      timestamptz   NOT NULL,\n"
            "  recorded_at   timestamptz   NOT NULL DEFAULT now(),\n"
            "  source        text          NOT NULL,\n"
            "  batch_id      text          NOT NULL,\n")
    for table, kinds, extra, key, writer in (
        ("series_value", "'eod_close', 'factor_return', 'macro_value'", "", "series_id, ts, known_at", "ingest_writer"),
        ("tick", "'trade_price', 'mandate_mark'", "  seq           bigint        NOT NULL,\n", "series_id, ts, seq",
         "tick_writer"),
    ):
        full = f"ts.{table}"
        block = [
            f"CREATE TABLE {full} (\n"
            "  series_id     text          NOT NULL,\n"
            "  subject_class text          NOT NULL,\n"
            "  subject_id    text          NOT NULL,\n"
            f"  kind          text          NOT NULL CHECK (kind IN ({kinds})),\n"
            "  ts            timestamptz   NOT NULL,\n"
            + extra +
            "  value         numeric(20,8) NOT NULL,\n"
            "  unit          text,\n"
            + tags +
            f"  PRIMARY KEY ({key})\n"
            ") PARTITION BY RANGE (ts);"]
        block += [f"CREATE TABLE {full}_{suffix} PARTITION OF {full} FOR VALUES FROM ('{start}') TO ('{end}');"
                  for suffix, start, end in _months()]
        block.append(f"CREATE TABLE {full}_default PARTITION OF {full} DEFAULT;")
        block.append(f"CREATE INDEX {table}_walls ON {full} USING gin (walls);")
        block += _guards(full, table)
        block += _policies(full, writer)
        out.append("\n".join(block) + "\n")
    return "\n".join(out)


QUARANTINE = f"""\
-- {GENERATED_NOTICE}
-- Every refused row, with the reason (data-model.md, 2.6). All-walls data.

CREATE TABLE quarantine.rejected_record (
  reject_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  batch_id      text        NOT NULL,
  product_id    text        NOT NULL,
  target_table  text        NOT NULL,
  source_row    integer,
  reason_code   text        NOT NULL CHECK (reason_code IN ('missing_wall_tag', 'unknown_wall', 'wrong_residency',
                  'shape_violation', 'unresolved_entity', 'weaker_wall_rule', 'bad_time', 'conflicting_duplicate')),
  reason_detail text,
  payload       jsonb       NOT NULL,
  rejected_at   timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER rejected_record_append_only BEFORE UPDATE OR DELETE ON quarantine.rejected_record
  FOR EACH ROW EXECUTE FUNCTION ctl.forbid_change();
CREATE TRIGGER rejected_record_no_truncate BEFORE TRUNCATE ON quarantine.rejected_record
  FOR EACH STATEMENT EXECUTE FUNCTION ctl.forbid_change();
ALTER TABLE quarantine.rejected_record ENABLE ROW LEVEL SECURITY;
ALTER TABLE quarantine.rejected_record FORCE ROW LEVEL SECURITY;
CREATE POLICY ins_ingest ON quarantine.rejected_record FOR INSERT TO ingest_writer WITH CHECK (true);
CREATE POLICY ins_tick ON quarantine.rejected_record FOR INSERT TO tick_writer WITH CHECK (true);
CREATE POLICY sel_owner ON quarantine.rejected_record FOR SELECT TO record_owner USING (true);
CREATE POLICY sel_allwalls ON quarantine.rejected_record FOR SELECT TO steward_allwalls USING (true);
GRANT USAGE ON SCHEMA quarantine TO ingest_writer, tick_writer;
GRANT INSERT ON quarantine.rejected_record TO ingest_writer, tick_writer;
"""


def _stw_file(tables: list[Table]) -> str:
    out = [f"-- {GENERATED_NOTICE}\n"
           "-- Steward views: the current slice of every record table (data-model.md, 2.9). Each view is\n"
           "-- security_invoker, so the row-level security of the role that reads decides the rows.\n",
           "GRANT USAGE ON SCHEMA stw TO steward_ro, steward_allwalls;\n"]
    out += [view_sql(t) for t in tables]
    out.append("-- The one view with the rights of its owner: the quarantine, for steward_allwalls only.\n"
               "CREATE VIEW stw.rejected_record AS\n"
               "SELECT reject_id, batch_id, product_id, target_table, source_row, reason_code, reason_detail,\n"
               "       payload, rejected_at\n"
               "FROM quarantine.rejected_record;\n"
               "GRANT SELECT ON stw.rejected_record TO steward_allwalls;\n")
    return "\n".join(out)


def _terms_of(table: Table) -> list[str]:
    return [table.term] + sorted(table.value_terms.values())


# --- Reading what was released --------------------------------------------------------------------

CREATE_RE = re.compile(r"^CREATE TABLE (rec\.[a-z0-9_]+) \($(.*?)^\);", re.MULTILINE | re.DOTALL)
ALTER_RE = re.compile(r"^ALTER TABLE (rec\.[a-z0-9_]+) ADD COLUMN ([a-z0-9_]+) ([a-z0-9\[\]]+)", re.MULTILINE)
COLUMN_RE = re.compile(r"^\s+([a-z0-9_]+)\s+([a-z0-9\[\]]+)")


def released_columns(texts: list[str]) -> dict:
    """rec table -> {column: type} from the released migration files."""
    out: dict[str, dict] = {}
    for text in texts:
        for match in CREATE_RE.finditer(text):
            columns = out.setdefault(match.group(1), {})
            for line in match.group(2).splitlines():
                found = COLUMN_RE.match(line)
                if found and found.group(1) not in ("unique", "primary"):
                    columns[found.group(1)] = found.group(2)
        for match in ALTER_RE.finditer(text):
            out.setdefault(match.group(1), {})[match.group(2)] = match.group(3)
    return out


def _read_released(folder: pathlib.Path):
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = {}
    for entry in manifest.get("migrations") or []:
        path = folder / entry["file"]
        files[entry["file"]] = path.read_bytes() if path.is_file() else None
    return manifest, files


# --- The migrations ------------------------------------------------------------------------------


def migrations(onto, released_folder: pathlib.Path) -> tuple[dict, list[Problem]]:
    """({path under generated/: bytes}, problems).

    released_folder is the committed generated/db/record/ of the repository: what was released.
    """
    tables = record_tables(onto)
    released = _read_released(released_folder)
    source = f"generated/{FOLDER}/manifest.json"
    if released is None:
        files = [
            ("0001_ctl.sql", CTL, []),
            ("0002_rec_tables.sql", _rec_file(tables), sorted(t for table in tables for t in _terms_of(table))),
            ("0003_ts_tables.sql", _ts_file(), []),
            ("0004_quarantine.sql", QUARANTINE, []),
            ("0005_stw_views.sql", _stw_file(tables), []),
        ]
        return _with_manifest(onto, [(n, t.encode("utf-8"), c) for n, t, c in files]), []

    manifest, released_files = released
    problems = []
    entries = []
    for entry in manifest.get("migrations") or []:
        data = released_files.get(entry["file"])
        if data is None:
            problems.append(Problem(source, 1, "breaking_ontology_change",
                                    f"the released migration {entry['file']} is missing. {WHAT_TO_DO}"))
            continue
        if sha256_hex(data) != entry.get("sha256"):
            problems.append(Problem(f"generated/{FOLDER}/{entry['file']}", 1, "breaking_ontology_change",
                                    f"the released migration {entry['file']} was changed after its release. {WHAT_TO_DO}"))
        entries.append((entry["file"], data, list(entry.get("creates") or [])))
    created = {term: file for file, _, terms in entries for term in terms}
    columns = released_columns([data.decode("utf-8") for _, data, _ in entries])

    wanted = {}
    for table in tables:
        for term in _terms_of(table):
            wanted[term] = table
    for term, file in sorted(created.items()):
        if term not in wanted:
            where = onto.term_sources.get(term.split(":", 1)[1].split(".", 1)[0], "ontology")
            problems.append(Problem(where, 1, "breaking_ontology_change",
                                    f"non-additive change: {term} was released in {file} and is no longer in the "
                                    f"ontology (a rename or a removal). {WHAT_TO_DO}"))
    for table in tables:
        if table.term not in created:
            continue
        for column, sqltype, _ in table.columns:
            before = columns.get(table.name, {}).get(column)
            if before is not None and before != sqltype:
                where = onto.term_sources.get(table.term.split(":", 1)[1], "ontology")
                problems.append(Problem(where, 1, "breaking_ontology_change",
                                        f"non-additive change: {table.value_terms[column]} was released as {before} "
                                        f"and is now {sqltype} (a change of type). {WHAT_TO_DO}"))
    if problems:
        return {}, problems

    new_tables = [t for t in tables if t.term not in created]
    changed = [(t, [(c, s) for c, s, _ in t.columns if t.value_terms[c] not in created])
               for t in tables if t.term in created]
    changed = [(t, cols) for t, cols in changed if cols]
    if new_tables or changed:
        number = max(int(file[:4]) for file, _, _ in entries) + 1
        name = f"{number:04d}_ontology_{onto.version.replace('.', '_')}.sql"
        parts = [f"-- {GENERATED_NOTICE}\n-- Additions of ontology {onto.version} (generated-layout.md, 7.2: additive only).\n"]
        terms = []
        for table in new_tables:
            parts.append(create_table_sql(table))
            parts.append(view_sql(table))
            terms += _terms_of(table)
        for table, cols in changed:
            for column, sqltype in cols:
                parts.append(f"ALTER TABLE {table.name} ADD COLUMN {column} {sqltype};\n")
                terms.append(table.value_terms[column])
            parts.append(view_sql(table, replace=True))
        entries.append((name, "\n".join(parts).encode("utf-8"), sorted(terms)))
    return _with_manifest(onto, entries), []


def _with_manifest(onto, entries) -> dict:
    out = {}
    manifest = {"migrations": [], "ontology_version": onto.version}
    for name, data, terms in entries:
        out[f"{FOLDER}/{name}"] = data
        manifest["migrations"].append({"creates": sorted(terms), "file": name, "sha256": sha256_hex(data)})
    out[f"{FOLDER}/manifest.json"] = manifest
    return out
