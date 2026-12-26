# Data model

Every database of the platform: which server, which database and schema, who owns it, the roles
and their rights, and the tables with columns and types.

Terms used here:

- **Role**: a PostgreSQL user. `LOGIN` roles can sign in; `NOLOGIN` roles cannot.
- **Row-level security (RLS)**: the database itself hides rows from a role. **Forced** RLS also
  applies to the table's owner.
- **Append-only**: rows are only ever added. A correction is a new row.
- **Time pair**: as-of (the date a fact is true in the world) plus known-at (the moment the
  source had made it available).
- **Cut-off**: the moment up to which the platform had received rows (`recorded_at`).

All servers run the image `ifp/postgres` (PostgreSQL 18 with pgvector 1.0.0). Port 5432.
Text encoding UTF-8. All timestamps are `timestamptz` in UTC.

## 1. Overview

| Server (one per cell unless noted) | `IFP_DB_ROLE` | Database | Schemas | Tables owned by (the single writer) | Network |
|---|---|---|---|---|---|
| `record-db-<cell>` | `record` | `record` | `ctl`, `rec`, `ts`, `quarantine`, `stw` | `ingest-batch` (structure and batch rows); `tick-ingest` (rows of `ts.tick` only) | `<cell>-record`, `<cell>-record-steward` |
| `serving-db-<cell>` | `serving` | `serving` | `ctl`, one `b_<32 hex>` per build | `projection-builder` | `<cell>-serving-db` |
| `live-db-<cell>` | `live` | `live` | `live` | `tick-ingest` | `<cell>-live-db` |
| `platform-db-<cell>` | `platform` | `registry` | `reg` | `registry-api` | `<cell>-platform-db` |
| | | `catalog` | `cat` | `catalog-api` | |
| | | `session` | `ses` | `session-service` | |
| | | `ask` | `ask` | `ask-service` | |
| `audit-db-<cell>` | `audit` | `audit` | `aud` | `audit-service` | `<cell>-audit` |
| `portal-db-<cell>` | `portal` | `portal` | `public` | `portal` | `<cell>-portal-db` |
| `identity-db` (global) | `identity` | `keycloak` | `public` | `keycloak` | `id-db` |

Rules that hold everywhere:

1. **First start creates roles and databases only.** The image's first-start scripts
   (`deploy/db/<IFP_DB_ROLE>/*.sql`, run once as the superuser `postgres`) create that server's
   roles, databases, empty schemas and extensions. On `serving-db` they also install the three
   role-managing functions of section 3.2. Passwords come from `IFP_PW_<ROLE>` (see `tokens.md`,
   section 7); the scripts read them from the environment, never from a command line, so no
   password shows in the container's process list.

   How the image `ifp/postgres` starts (built: `deploy/images/postgres/`):

   - It starts as root, gives the data folder to the user `postgres` and continues as that
     user. For that it keeps five capabilities and no other (`topology.md`, section 5.6).
   - When the first-start scripts have finished, it writes the marker
     `ifp-first-start.done` (holding the value of `IFP_DB_ROLE`) at the top of the data volume.
   - "Healthy" means "the first start has finished": the image's `pg_isready` answers "not
     ready" until the marker exists, then asks the real tool over TCP. A service that waits
     for a healthy database therefore never connects before its role exists.
   - It refuses to start, with one plain line, and exit code 64 when `IFP_DB_ROLE` is not one
     of the known values or a variable the first start needs is empty (for a `record` server
     also when `IFP_REGION` is not `EU` or `US`); 65 when the data folder exists but the first
     start never finished; 66 when the data was made for another `IFP_DB_ROLE`. For 65 and 66
     the way out is to remove that volume.
2. **Each service owns its tables.** It applies its own numbered SQL migrations at start
   (`ifp_common.migrate.apply_migrations`, under an advisory lock) signed in as its `*_owner`
   role, then works as its `*_app` (or writer) role. Migrations live in
   `services/<name>/migrations/NNNN_<name>.sql`; record tables are generated
   (`generated/db/record/`, see `generated-layout.md`). Migrations are additive.
3. **Migration bookkeeping**: table `schema_migration` in the owner's main schema:

   | Column | Type | Notes |
   |---|---|---|
   | `version` | `text` PRIMARY KEY | `NNNN` |
   | `name` | `text` NOT NULL | file name |
   | `checksum` | `text` NOT NULL | SHA-256 of the file; a changed file stops the start |
   | `applied_at` | `timestamptz` NOT NULL DEFAULT `now()` | |

4. No service signs in as `postgres`. Each role may `CONNECT` only to its own database.
5. Identifiers: `text`. Platform ids are `<prefix>_<32 hex>` (`tokens.md`, section 8.3).

---

## 2. `record-db`: the system of record

### 2.1 Roles and rights

| Role | Kind | Used by | Rights |
|---|---|---|---|
| `record_owner` | LOGIN | `ingest-batch`, only while applying migrations | owns schemas `ctl`, `rec`, `ts`, `quarantine`, `stw` and everything in them |
| `ingest_writer` | LOGIN | `ingest-batch` | `rec.*`, `ts.series_value`: INSERT, SELECT. `quarantine.rejected_record`: INSERT. `ctl.wall`: SELECT only. `ctl.data_product`: INSERT, SELECT. `ctl.ingest_batch`: INSERT, SELECT, UPDATE |
| `tick_writer` | LOGIN | `tick-ingest` | `ts.tick`: INSERT, SELECT. `quarantine.rejected_record`: INSERT. `ctl.wall`, `ctl.data_product`: SELECT |
| `builder_reader` | LOGIN | `projection-builder` | `rec.*`, `ts.*`: SELECT under RLS (2.5). EXECUTE on `ctl.count_outside_scope`. `ctl.data_product`: SELECT |
| `steward_ro` | LOGIN | `ontop-steward` (until branch 54; it leaves the default start in branch 53); `steward-loader-ro` (from branch 46) | SELECT on the `stw.*` views except `stw.rejected_record`, and SELECT on the tables of `rec` and `ts` under them (2.9); RLS shows it only rows with `walls = '{}'` |
| `steward_allwalls` | LOGIN | `ontop-steward-allwalls` (until branch 54; it leaves the default start in branch 53); `steward-loader-allwalls` (from branch 46) | SELECT on every `stw.*` view including `stw.rejected_record`, and SELECT on the tables of `rec` and `ts` under them (2.9); RLS shows it every row. No right on `quarantine.*` itself |

Database settings made at first start: `ALTER DATABASE record SET ifp.region = '<REGION>'`
(`EU` or `US`, from `IFP_REGION`); every LOGIN role gets `statement_timeout = '60s'`.

### 2.2 Control tables (schema `ctl`)

`ctl.wall` - the walls registered for this cell. It is filled by the migration step of
`ingest-batch`, which runs as `record_owner`, from `generated/policy/data.json` (the compiled
form of `policy/walls.yaml` and `policy/wall_scopes.yaml`) at every run; new walls are added,
none removed. The role that loads data, `ingest_writer`, can only read this table (2.4).

| Column | Type | Notes |
|---|---|---|
| `wall_id` | `text` PRIMARY KEY | for example `M-EU-001`, `RL-EU-01` |
| `kind` | `text` NOT NULL | CHECK IN (`'mandate'`, `'restricted_list'`) |
| `label` | `text` NOT NULL | |

`ctl.data_product` - the data products this cell may ingest (from `generated/ingest/`).

| Column | Type | Notes |
|---|---|---|
| `product_id` | `text` PRIMARY KEY | for example `internal.holdings` |
| `family` | `text` NOT NULL | CHECK IN (`'market'`, `'reference'`, `'alternative'`, `'internal'`, `'derived'`) |
| `synthetic` | `boolean` NOT NULL | |
| `records_availability` | `boolean` NOT NULL | true if the source states when each row became available |
| `contract_version` | `text` NOT NULL | |

`ctl.ingest_batch` - one row per ingestion run of one data product.

| Column | Type | Notes |
|---|---|---|
| `batch_id` | `text` PRIMARY KEY | `bat_` + 32 hex |
| `product_id` | `text` NOT NULL REFERENCES `ctl.data_product` | |
| `landing_file` | `text` NOT NULL | file name |
| `file_sha256` | `text` NOT NULL | a file already loaded with the same hash is skipped |
| `started_at`, `finished_at` | `timestamptz` | |
| `rows_read`, `rows_accepted`, `rows_rejected` | `bigint` | |
| `status` | `text` NOT NULL | CHECK IN (`'running'`, `'done'`, `'failed'`) |

### 2.3 The record-table pattern (schema `rec`)

One append-only table per ontology class and one per relation.

- Class `ifp:Issuer` -> table `rec.issuer` (class name in snake_case).
- Relation `ifp:issuedBy` -> table `rec.rel_issued_by` (`rel_` + relation name in snake_case).
- Each data property of a class is one column of its table (property name in snake_case).

**Columns of every class table**

| Column | Type | Notes |
|---|---|---|
| `row_id` | `bigint` GENERATED ALWAYS AS IDENTITY PRIMARY KEY | |
| `id` | `text` NOT NULL | the entity's id (the same id in every version of the entity) |
| one column per data property | per the type table in `generated-layout.md` | nullable unless the shape says "at least one" |
| `walls` | `text[]` NOT NULL, **no default** | the SET of walls the row is behind; `'{}'` = behind no wall. Sorted, no duplicates, no NULL element |
| `residency` | `text` NOT NULL | CHECK IN (`'GLOBAL'`, `'EU'`, `'US'`); the trigger narrows it to `GLOBAL` or this cell's region |
| `valid_from` | `date` NOT NULL | first day the fact is true |
| `valid_to` | `date` NULL | first day it is no longer true; NULL = open. CHECK (`valid_to` IS NULL OR `valid_to > valid_from`) |
| `known_at` | `timestamptz` NOT NULL | when the source made the row available. For a product with `records_availability = false`, ingestion sets it to the load time |
| `recorded_at` | `timestamptz` NOT NULL | when the platform stored the row; always set by the trigger to `now()` |
| `source` | `text` NOT NULL | the data product id; must exist in `ctl.data_product` |
| `batch_id` | `text` NOT NULL | the ingestion run |
| `retracted` | `boolean` NOT NULL DEFAULT `false` | true = "this version was withdrawn" |

Keys and indexes: `UNIQUE (id, valid_from, known_at)`; index `(id, valid_from, known_at DESC)`;
GIN index on `walls`. There are no foreign keys between record tables (versions make them
meaningless); ingestion resolves references before it writes.

**Columns of every relation table**: the same, with `src_id text NOT NULL` and
`dst_id text NOT NULL` in place of `id`, plus one column per attribute of the relation.
`UNIQUE (src_id, dst_id, valid_from, known_at)`.

Example, as the compiler emits it:

```sql
CREATE TABLE rec.holding (
  row_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  id           text        NOT NULL,
  quantity     numeric,
  weight_pct   numeric,
  walls        text[]      NOT NULL CHECK (array_position(walls, NULL) IS NULL),
  residency    text        NOT NULL CHECK (residency IN ('GLOBAL', 'EU', 'US')),
  valid_from   date        NOT NULL,
  valid_to     date        CHECK (valid_to IS NULL OR valid_to > valid_from),
  known_at     timestamptz NOT NULL,
  recorded_at  timestamptz NOT NULL DEFAULT now(),
  source       text        NOT NULL,
  batch_id     text        NOT NULL,
  retracted    boolean     NOT NULL DEFAULT false,
  UNIQUE (id, valid_from, known_at)
);
CREATE INDEX holding_pit ON rec.holding (id, valid_from, known_at DESC);
CREATE INDEX holding_walls ON rec.holding USING gin (walls);
CREATE TRIGGER holding_tags BEFORE INSERT ON rec.holding
  FOR EACH ROW EXECUTE FUNCTION ctl.enforce_tags();
CREATE TRIGGER holding_append_only BEFORE UPDATE OR DELETE ON rec.holding
  FOR EACH ROW EXECUTE FUNCTION ctl.forbid_change();
CREATE TRIGGER holding_no_truncate BEFORE TRUNCATE ON rec.holding
  FOR EACH STATEMENT EXECUTE FUNCTION ctl.forbid_change();
ALTER TABLE rec.holding ENABLE ROW LEVEL SECURITY;
ALTER TABLE rec.holding FORCE ROW LEVEL SECURITY;
```

### 2.4 What enforces EP1 in the database

EP1 is the first enforcement point: ingestion. These hold whatever the ingestion code does.

| Guarantee | Mechanism | Error |
|---|---|---|
| No row without a wall tag; no default to "no wall" | `walls` is NOT NULL and has no default | SQLSTATE `23502` |
| Every wall is a registered wall of this cell; sorted, unique | trigger `ctl.enforce_tags()` checks each element against `ctl.wall` | `23514`, message `ifp:unknown_wall` or `ifp:walls_not_canonical` |
| A row resident in another region cannot be stored | the same trigger: `residency` must be `GLOBAL` or `current_setting('ifp.region')` | `23514`, message `ifp:wrong_residency` |
| The source is a registered data product | the same trigger: `source` must exist in `ctl.data_product` | `23514`, message `ifp:unknown_source` |
| `recorded_at` cannot be chosen by the writer | the same trigger overwrites it with `now()` | - |
| Rows are never changed or removed | trigger `ctl.forbid_change()` on UPDATE, DELETE and TRUNCATE; the writer roles hold no UPDATE or DELETE right | `23001`, message `ifp:append_only` |

Both functions are `SECURITY DEFINER`, owned by `record_owner`, and are attached to every table
of `rec`, `ts` and `quarantine` by the generated migrations.

The trigger is a barrier of its own only if the loader cannot change the list it checks
against. So `ctl.wall` is written by `record_owner` in the migration step and `ingest_writer`
holds SELECT on it and nothing else: a faulty load cannot first register a wall and then use it.
A wall that is missing from `ctl.wall` makes the row fail with `ifp:unknown_wall`.

Checks that need the data-product contract (a derived product's wall rule against its inputs,
`public_approved_by`, shapes, entity resolution) are done by `ingest-batch`; rows that fail go to
the quarantine.

### 2.5 Row-level security on the record tables (second barrier of EP2)

Forced on every table of `rec` and `ts`. Policies (one set per table):

```sql
CREATE POLICY ins_ingest ON rec.holding FOR INSERT TO ingest_writer WITH CHECK (true);
CREATE POLICY sel_ingest ON rec.holding FOR SELECT TO ingest_writer USING (true);
CREATE POLICY sel_owner  ON rec.holding FOR SELECT TO record_owner  USING (true);
CREATE POLICY sel_builder ON rec.holding FOR SELECT TO builder_reader
  USING ( walls <@ current_setting('ifp.walls', true)::text[]
          AND residency IN ('GLOBAL', current_setting('ifp.region')) );
CREATE POLICY sel_steward ON rec.holding FOR SELECT TO steward_ro USING (walls = '{}');
CREATE POLICY sel_allwalls ON rec.holding FOR SELECT TO steward_allwalls USING (true);
```

The builder opens every read transaction with the build's wall scope:

```sql
BEGIN;
SET LOCAL ifp.walls = '{M-EU-001}';   -- '{}' for the "no wall" scope
-- ... SELECT ...
COMMIT;
```

`walls <@ scope` means "every wall of the row is in the scope". With `ifp.walls` not set the
expression is NULL and no row is visible. A selection bug in the builder therefore cannot copy a
row from outside the scope it declared. (A wrong declared scope is caught by the check on the
build tables, section 3.3.)

`ctl.count_outside_scope(p_tables text[], p_walls text[], p_as_of date, p_known_at timestamptz,
p_cutoff timestamptz) RETURNS bigint` - `SECURITY DEFINER`, EXECUTE for `builder_reader` only.
It applies the selection rule of 2.8 to the named `rec` tables and returns how many selected rows
have a wall outside `p_walls`. It returns one number and nothing else; this is the build's
"items outside your view" count.

### 2.6 Quarantine (schema `quarantine`)

`quarantine.rejected_record` - every row ingestion refused. It is all-walls data: only
`steward_allwalls` can read it.

| Column | Type | Notes |
|---|---|---|
| `reject_id` | `bigint` GENERATED ALWAYS AS IDENTITY PRIMARY KEY | |
| `batch_id` | `text` NOT NULL | |
| `product_id` | `text` NOT NULL | |
| `target_table` | `text` NOT NULL | for example `rec.holding`, `ts.tick` |
| `source_row` | `integer` | line number in the landing file; NULL for ticks |
| `reason_code` | `text` NOT NULL | CHECK IN (`'missing_wall_tag'`, `'unknown_wall'`, `'wrong_residency'`, `'shape_violation'`, `'unresolved_entity'`, `'weaker_wall_rule'`, `'bad_time'`, `'conflicting_duplicate'`) |
| `reason_detail` | `text` | the failed check's id; no row content |
| `payload` | `jsonb` NOT NULL | the rejected row as it arrived |
| `rejected_at` | `timestamptz` NOT NULL DEFAULT `now()` | |

RLS forced: INSERT for `ingest_writer` and `tick_writer`; SELECT for `steward_allwalls` and
`record_owner`. Append-only triggers as in 2.3.

### 2.7 Series and tick history (schema `ts`)

Two tables, both partitioned by month on `ts`, both with the tag columns, the triggers and the
policies above (on `ts.tick` the INSERT and SELECT policies of `ingest_writer` are held by
`tick_writer` instead). A restated value is a new row with a later `known_at`.

`ts.series_value` - daily and slower series loaded in batches (closing prices, factor returns,
macro values). Written by `ingest_writer`.

| Column | Type | Notes |
|---|---|---|
| `series_id` | `text` NOT NULL | for example `EOD-INS-GL-0001`, `FACRET-FAC-VALUE`, `MACRO-MAC-0001` |
| `subject_class` | `text` NOT NULL | ontology class of the subject, for example `Instrument` |
| `subject_id` | `text` NOT NULL | |
| `kind` | `text` NOT NULL | CHECK IN (`'eod_close'`, `'factor_return'`, `'macro_value'`) |
| `ts` | `timestamptz` NOT NULL | the moment the value refers to (daily values: 00:00:00Z of the day) |
| `value` | `numeric(20,8)` NOT NULL | |
| `unit` | `text` | currency code, `pct`, ... |
| `walls`, `residency`, `known_at`, `recorded_at`, `source`, `batch_id` | as in 2.3 | |

PRIMARY KEY `(series_id, ts, known_at)`. `PARTITION BY RANGE (ts)`; partitions
`ts.series_value_y<YYYY>m<MM>` for 2026-01 to 2027-12 and `ts.series_value_default`.

`ts.tick` - intraday values from the stream. Written by `tick_writer`.

| Column | Type | Notes |
|---|---|---|
| `series_id` | `text` NOT NULL | for example `TICK-INS-GL-0001` |
| `subject_class`, `subject_id` | `text` NOT NULL | |
| `kind` | `text` NOT NULL | CHECK IN (`'trade_price'`, `'mandate_mark'`) |
| `ts` | `timestamptz` NOT NULL | event time |
| `seq` | `bigint` NOT NULL | the source's sequence number |
| `value` | `numeric(20,8)` NOT NULL | |
| `unit` | `text` | |
| `walls`, `residency`, `known_at`, `recorded_at`, `source`, `batch_id` | as in 2.3 | `known_at` = receipt time; `batch_id` = the ingest window id |

PRIMARY KEY `(series_id, ts, seq)`; inserts use `ON CONFLICT DO NOTHING`, so a replayed tick
changes nothing. Partitions `ts.tick_y<YYYY>m<MM>` and `ts.tick_default`.

### 2.8 The point-in-time selection rule

One rule selects "what was true on the as-of date, as known at the known-at moment". Parameters:

| Parameter | Latest build | Build for an earlier date |
|---|---|---|
| `:as_of` | the demo date `IFP_DEMO_DATE` when that setting is not empty (`2026-12-18` in the demo); otherwise the date the build starts | the requested as-of date |
| `:known_at` | the moment the build starts | the requested known-at moment |
| `:cutoff` | the moment the build starts | the moment the build starts (backfilled rows count) |
| `:sources` | every data product in the projection's lineage | only products with `records_availability = true`; the others are left out and reported in the manifest |

For a class table (for a relation table use `src_id, dst_id` wherever `id` appears):

```sql
WITH known AS (
  -- what we knew: for each version of each entity, the latest statement received in time
  SELECT DISTINCT ON (id, valid_from) *
  FROM   rec.holding
  WHERE  known_at    <= :known_at
    AND  recorded_at <= :cutoff
    AND  source = ANY (:sources)
  ORDER  BY id, valid_from, known_at DESC, recorded_at DESC, row_id DESC
)
-- what was true: the version in force on the as-of date
SELECT DISTINCT ON (id) *
FROM   known
WHERE  NOT retracted
  AND  valid_from <= :as_of
  AND  (valid_to IS NULL OR valid_to > :as_of)
ORDER  BY id, valid_from DESC;
```

For a series (`ts.series_value`, `ts.tick`) the window is defined per series: `:to` is the
newest `ts` of that series that is not later than the end of the day `:as_of` (UTC) and passes
the `known_at`, `recorded_at` and `source` conditions below; `:from` is `:to` minus the
projection's `window_days`. A series with no such point contributes no rows. So the window
always ends at the newest data that exists, not at the day the build runs:

```sql
SELECT DISTINCT ON (series_id, ts) *
FROM   ts.series_value
WHERE  ts >= :from AND ts <= :to
  AND  known_at <= :known_at AND recorded_at <= :cutoff
  AND  source = ANY (:sources)
ORDER  BY series_id, ts, known_at DESC, recorded_at DESC;
```

The restatement test (`demo-world.md`, case P1): rows (`valid_from` 30 Jun 2026, known 30 Jun,
4.0) and (`valid_from` 30 Jun 2026, known 15 Jul, 4.2) give 4.0 for (as-of 30 Jun, known-at
30 Jun) and 4.2 for (as-of 30 Jun, known-at 15 Jul).

Wall tags, entitlements and restrictions applied to a build for an earlier date are today's.

The build brief says that for an earlier date "the cut-off is the requested known-at". That rule
is enforced here by the bound `known_at <= :known_at`. `:cutoff` (stored as `reg.build.cutoff`
and as `data_cutoff` in the manifest) only records the moment the data was read; it never widens
what a build may see.

Why `:as_of` follows `IFP_DEMO_DATE`: the demo data is fixed at 18 December 2026. A stack first
started months later must still find holdings in force and prices inside the window. Outside the
demo the setting is empty and `:as_of` is today's date.

### 2.9 Steward views (schema `stw`)

One view per record table, with the same name (`stw.holding`, `stw.rel_issued_by`), giving the
current slice: the rule of 2.8 with `:as_of = current_date`, `:known_at = :cutoff = now()`, all
sources. Views are created `WITH (security_invoker = true)`, so the RLS policy of the role that
queries decides the rows (`sel_steward` and `sel_allwalls`, 2.5).

A security-invoker view checks the rights of the role that queries on the tables under it. The
generated migrations therefore grant:

| Role | Granted | Rows it sees |
|---|---|---|
| `steward_ro` | USAGE on schemas `stw`, `rec`, `ts`; SELECT on every `stw` view except `stw.rejected_record`; SELECT on every table of `rec` and `ts` | rows with `walls = '{}'` |
| `steward_allwalls` | the same, plus SELECT on `stw.rejected_record` | every row |

`stw.rejected_record` is the one exception: it is created without `security_invoker`, so it
reads `quarantine.rejected_record` with the rights of its owner `record_owner`, and only
`steward_allwalls` holds SELECT on it. Neither steward role has any right on schema
`quarantine` or `ctl`. A direct read of `rec.holding` by `steward_ro` is allowed by the grant and
limited by the same RLS policy, so it shows nothing the view does not.

Ontop reads these views through the generated steward mapping and lenses (until branch 54).

From branch 46 the two steward loaders of drawing 07 read the same views, each as its own role
(`steward-loader-ro` as `steward_ro`, `steward-loader-allwalls` as `steward_allwalls`), and write
a copy for the Neo4j steward instances (`generated-layout.md`, 7.3, the steward export;
`api/jobs.md`). The roles and grants above do not change: row-level security decides which rows a
copy holds, as it decides today which rows a steward endpoint reads. A copy freezes the current
slice at load time (`:as_of` = the load date, `:known_at` = the load time); every steward answer
shows that time. The load stamp of a copy records `current_user` of the loader's session, so a
steward instance can refuse a copy made under the other role.

---

## 3. `serving-db`: per-build tables

### 3.1 Roles

| Role | Kind | Used by | Rights |
|---|---|---|---|
| `build_admin` | NOLOGIN, CREATEROLE | nobody directly; owner of the functions in 3.2 | manages build roles and ownership |
| `build_owner` | NOLOGIN | nobody; owns every locked build | owner of locked schemas and tables |
| `builder` | LOGIN | `projection-builder` | CREATE on database `serving`; owns a build schema until it is locked; EXECUTE on the functions in 3.2 |
| `build_verifier` | LOGIN | `projection-builder`, for the independent publish check only | member of `pg_read_all_data`; no write right anywhere |
| `r_<32 hex>` | LOGIN, CONNECTION LIMIT 8 | the build's Ontop slot (until branch 54) and the query API instance; from branch 44 also the builder's export to a Neo4j slot, and from branch 45 the query API's deny expansion and algorithm lock (below) | USAGE on its own schema, SELECT on its tables; `search_path` = its schema; `default_transaction_read_only = on`; `statement_timeout = '30s'` |

Server settings: `max_connections = 200`, shared memory 256 MB (Compose `shm_size`).
Extension `vector` is created in database `serving` at first start, in schema `public`. A
reader role's `search_path` is its own schema only, so SQL that runs as a reader names the
distance operator with its schema: `OPERATOR(public.<=>)`.

### 3.2 Functions (schema `ctl`, installed at first start)

All three are `SECURITY DEFINER`, owned by `build_admin`, EXECUTE for `builder` only. Each checks
`p_build_id ~ '^b_[0-9a-f]{32}$'`.

| Function | What it does |
|---|---|
| `ctl.lock_build(p_build_id text, p_password text) RETURNS void` | Requires schema `p_build_id` to exist and be owned by `builder`. Gives the schema and everything in it to `build_owner`; revokes every right of `builder` and `PUBLIC` on it; creates role `r_<hex>` with the password and the settings above; grants it USAGE and SELECT. After this nobody who can sign in can change the build ("copied, then locked"). Fails if the build is already locked. |
| `ctl.drop_build(p_build_id text) RETURNS void` | Ends the reader's connections, drops the schema with its tables, drops role `r_<hex>`. |
| `ctl.list_builds() RETURNS TABLE (build_id text, locked boolean, reader_exists boolean)` | What exists on the server, for reconciliation with the registry. |

### 3.3 Layout of one build schema `b_<32 hex>`

Created by `builder`, filled, indexed, then locked. Every table that holds business rows keeps
the tag columns and carries the same check:

```sql
CONSTRAINT walls_in_scope CHECK (walls <@ ARRAY['M-EU-001']::text[])   -- the build's walls
-- for the "no wall" scope: CHECK (walls <@ ARRAY[]::text[])
```

At publish the builder, signed in as `build_verifier`, confirms for every such table that the
constraint exists, is validated, and names exactly the walls the registry holds for the build's
wall scope; and, signed in as the new `r_<hex>`, that every other build schema refuses it.

| Table | One per | Columns | Keys |
|---|---|---|---|
| `n_<class>` | ontology class in the projection | `id text`; the class's property columns; `walls text[]`, `residency text`, `valid_from date`, `valid_to date`, `known_at timestamptz`, `source text` | PRIMARY KEY (`id`) |
| `e_<relation>` | relation in the projection | `src_id text`, `dst_id text`; attribute columns; `weight double precision NOT NULL DEFAULT 1` (set by the spec's weighting step); the six tag columns as above | PRIMARY KEY (`src_id`, `dst_id`); FOREIGN KEY to the `n_` tables of both ends |
| `d_<name>` | derived-edge step in the spec (for example `d_similar_issuer`) | `src_id text`, `dst_id text`, `score double precision NOT NULL`, `method text NOT NULL`, `walls text[]` (the union of the walls of its inputs), `residency text` | PRIMARY KEY (`src_id`, `dst_id`); FOREIGN KEYs to the node tables |
| `score` | build | `metric text`, `node_class text`, `node_id text`, `value double precision NOT NULL`, `rank integer`, `walls text[]` | PRIMARY KEY (`metric`, `node_class`, `node_id`) |
| `reach_<chain>` | named relation chain in the spec | `src_id text`, `dst_id text`, `depth integer NOT NULL` (1 .. the chain's depth), `path_weight double precision NOT NULL`, `walls text[]` (union along the path) | PRIMARY KEY (`src_id`, `dst_id`) |
| `chunk` | build | `chunk_id text` (`<profile>:<class in snake_case>/<subject id>`), `subject_class text NOT NULL`, `subject_id text NOT NULL`, `refs text[] NOT NULL` (every entity the chunk references, each as `<class in snake_case>/<id>`, sorted, the subject included; `generated-layout.md`, 4.3), `profile text NOT NULL` (the spec's chunk profile), `text text NOT NULL`, `embedding vector(384) NOT NULL`, `walls text[]`, `residency text`, `source text`, `valid_from date`, `known_at timestamptz` | PRIMARY KEY (`chunk_id`); index `USING hnsw (embedding vector_cosine_ops)` |
| `tick_slice` | build | `series_id text`, `subject_class text`, `subject_id text`, `kind text`, `ts timestamptz`, `value numeric(20,8)`, `unit text`, `walls text[]`, `residency text`, `known_at timestamptz`, `source text` | PRIMARY KEY (`series_id`, `ts`) |
| `source_stamp` | build | `data_product text`, `owner text NOT NULL`, `quality_score numeric(4,3)` (NULL when the product has no score yet), `freshness_target_seconds integer NOT NULL`, `last_loaded_at timestamptz` (NULL when nothing was loaded yet), `freshness_ok boolean NOT NULL` (false while `last_loaded_at` is NULL), `synthetic boolean NOT NULL`, `records_availability boolean NOT NULL` | PRIMARY KEY (`data_product`) |
| `build_identity` | build - exactly one row | `one_row boolean DEFAULT true CHECK (one_row)`, `build_id text NOT NULL`, `projection text NOT NULL`, `wall_scope text NOT NULL`, `region text NOT NULL`, `as_of date NOT NULL`, `known_at timestamptz NOT NULL`, `cutoff timestamptz NOT NULL`, `synthetic boolean NOT NULL`, `resident boolean NOT NULL`, `manifest_sha256 text NOT NULL` | PRIMARY KEY (`one_row`) |
| `manifest` | build - exactly one row | `one_row boolean DEFAULT true CHECK (one_row)`, `document jsonb NOT NULL`, `sha256 text NOT NULL` | PRIMARY KEY (`one_row`) |
| `withheld_count` | build - exactly one row | `one_row boolean DEFAULT true CHECK (one_row)`, `items_outside_view bigint NOT NULL`, `computed_at timestamptz NOT NULL` | PRIMARY KEY (`one_row`) |

Notes:

- `n_` and `e_` rows are the rows selected by the rule of 2.8, one per entity or pair, so plain
  primary and foreign keys hold and Ontop (until branch 54) reads them from the database by
  itself; the export to Neo4j sorts by these keys.
- An `n_` table has only the property columns the projection's contract has for the class
  (`terms.properties`, `generated-layout.md`, 4.2). An `e_` table has one column per attribute
  of the relation.
- A `numeric` column of a decimal property or attribute has no declared scale. The scale of the
  ontology is checked at ingestion and applied when a value is written into an envelope
  (`generated-layout.md`, 2.4).
- `d_<name>`, `score` and `reach_<chain>` have no ontology terms in the first build: no
  template reads them. They are never imported into Neo4j (3.5).
- `build_identity` is mapped to the ontology term `ifp:Build` (the Ontop mapping, until branch 54);
  in a Neo4j slot it is the one `:Build` node (3.5). Every template joins or matches it (see
  `generated-layout.md`), and the query API probes it on every request.
- `synthetic` is true only if every row of `source_stamp` is synthetic. `resident` is true if any
  business row has `residency <> 'GLOBAL'`.
- `tick_slice` holds the series the spec names, at the build's time pair (rule of 2.8).
- The platform cap is 50,000 rows per build over all `n_`, `e_`, `d_`, `reach_`, `chunk` and
  `tick_slice` tables (setting `BUILD_ROW_CAP`); a build above it fails with `row_cap_exceeded`.

### 3.4 The manifest document

Stored in `manifest.document`, copied to the registry (`reg.build.manifest`). Its SHA-256 over
the canonical JSON form (`tokens.md`, section 4.1) is the `manifest_ref` in every envelope.

```json
{
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "projection": "risk",
  "wall_scope": "eu-m001",
  "walls": ["M-EU-001"],
  "region": "EU",
  "kind": "standing",
  "time_pair": { "mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z" },
  "data_cutoff": "2026-12-21T08:40:11Z",
  "spec_version": "1.0.0",
  "contract_version": "1.0.0",
  "ontology_version": "1.0.0",
  "mapping_version": "sha256:aa11bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff00112233",
  "policy_version": "sha256:bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aa",
  "release": "sha256:cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aabb22",
  "embedding_model": "BAAI/bge-small-en-v1.5",
  "embedding_dimensions": 384,
  "sources": [
    { "data_product": "internal.holdings", "last_batch_id": "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f",
      "synthetic": true, "records_availability": true }
  ],
  "sources_left_out": [],
  "row_counts": { "n_holding": 80, "e_holds_instrument": 80, "chunk": 212 },
  "synthetic": true,
  "resident": true,
  "items_outside_view": 117,
  "publish_tests": { "mode": "full", "passed": 14, "failed": 0 },
  "built_at": "2026-12-21T08:40:58Z"
}
```

`publish_tests.mode` is `full` for a standing build and `structural` for a build made on request
for an earlier date. `built_at` is the moment the publish tests passed; the registry stores the
same value as `reg.build.published_at`, and every `built_at` shown to a caller or a person
(envelope, receipt, contexts list) is this value. `sources_left_out` is an array of data
product ids.

### 3.5 The staging schema and the Neo4j slot (drawing 07; from branch 44)

The build schema of 3.3 **stays** (the owner's decision, drawing 07: "the staging schema stays
permanently"). With the Neo4j engine it has four jobs:

| Job | Who, as which role |
|---|---|
| **The load source.** After `ctl.lock_build`, the builder reads the `n_`, `e_` and `build_identity` tables as the build's reader `r_<hex>` (it has no right left as `builder`), sorted by their primary keys, and writes them as CSV into the slot's `export/` folder on `<cell>-slots` (the export plan, `generated-layout.md`, 7.6). The slot imports them; the builder deletes the CSV after load step 7 or on failure | `projection-builder` as `r_<hex>` |
| **The build's second barrier copy.** The `walls_in_scope` constraint, the independent recount as `build_verifier` and the refusal of `r_<hex>` on every other schema still hold for the staging copy. The Neo4j copy gets its own wall recount, residency check and `:Build` check through the supervisor (publish tests, `api/projection-builder.md`), because a CSV import has no constraint | `projection-builder` |
| **What the query API reads besides the slot**: `chunk` (vectors), `tick_slice` (series slices), `source_stamp`, `withheld_count`, the SQL identity probe on `build_identity` (step 12), and the deny expansion (`generated-layout.md`, 7.13) | the query API instances as `r_<hex>` |
| **The algorithm lock**: `pg_try_advisory_xact_lock(hashtextextended('ifp.algorithm.<cell>', 0))`, taken in a transaction on a dedicated connection (not from the pool) and released when that transaction ends, after the supervisor confirmed the algorithm's end (`api/query-api.md`). An advisory lock needs no table and no right beyond `CONNECT`; it is one lock for the whole database, whichever reader holds it | `query-api`, `systems-query`, `xregion-query` as `r_<hex>` |
| **The parity suite and the publish tests** compare the slot's answers with staging (`tests/parity/TESTPLAN.md`) | the test containers, the builder |

Connections of one reader, within `CONNECTION LIMIT 8`: at most 4 from the query API's pool and
1 dedicated lock connection (only while an algorithm runs), and 1 for the builder's export (only
before the build is served). While the build's agent switches, its Ontop slot (until branch 54)
also holds its pool, which keeps 1 connection open when no query reaches it (`jdbc.pool.initialSize`)
and grows to 4 only while the contract still runs on `ontop` (until branch 54), when no algorithm can run.

**What is imported into Neo4j, and what is not**:

| Table | In the slot |
|---|---|
| `n_<class>` | nodes with the class's label (`ifp:Holding` -> `:Holding`), property `id` and the property columns; decimals as scaled integers (below) |
| `e_<relation>` | relationships of the relation's type (`ifp:holdsInstrument` -> `:HOLDS_INSTRUMENT`), with `weight` and the attribute columns; a link is a relationship, never a node |
| the tag columns `walls`, `residency`, `valid_from`, `valid_to`, `known_at`, `source` | properties `walls`, `residency`, `validFrom`, `validTo`, `knownAt`, `source` on every node and relationship |
| `build_identity` | the one `:Build` node: `buildId`, `projection`, `wallScope`, `region`, `asOf`, `knownAt` |
| `d_<name>`, `score`, `reach_<chain>` | **never imported**: build-time derived results, and `score` holds centrality; no build-time influence escapes the restriction rule, and no centrality is served |
| `chunk`, `tick_slice`, `source_stamp`, `manifest`, `withheld_count` | not imported: the platform operations and the envelope read them on staging |

The **ontology-to-label map** that fixes these names is a generated file,
`generated/graph/label_map.json` (`generated-layout.md`, 7.13): per class the label, the build
table and per property the Neo4j property, the column, the type and the decimal scale; per
relation the type, the build table, both ends and the attributes; the tag properties; the
`:Build` node; the platform property `_fastrp` (the FastRP vector written at load step 4); and the
list of tables that are not imported.

**Scaled decimals and their range.** A `numeric` column of a decimal property or attribute is
exported as the integer value x 10^scale (`ifp:scale`, `generated-layout.md`, 2.4): `weight_pct`
4.5 at scale 1 is 45. Neo4j stores a signed 64-bit INTEGER, so a value whose scaled form is
below -9,223,372,036,854,775,808 or above 9,223,372,036,854,775,807 cannot be stored: the export
fails the build with `failure_code` `decimal_out_of_range` before anything is written to the
slot, and the live build stays live. `weight` (`double precision`) stays a float; it is never
an envelope value.

---

## 4. `live-db`: latest tick values

Database `live`, schema `live`. Tables are created by `tick-ingest` (as `live_owner`).

| Role | Used by | Rights |
|---|---|---|
| `live_owner` | `tick-ingest`, migrations only | owns schema `live` |
| `live_writer` | `tick-ingest` | `live.latest_value`: SELECT, INSERT, UPDATE |
| `live_reader` | `query-api` | `live.latest_value`: SELECT under RLS |

`live.latest_value`:

| Column | Type | Notes |
|---|---|---|
| `series_id` | `text` PRIMARY KEY | |
| `subject_class`, `subject_id` | `text` NOT NULL | |
| `kind` | `text` NOT NULL | `'trade_price'` or `'mandate_mark'` |
| `value` | `numeric(20,8)` NOT NULL | |
| `unit` | `text` | |
| `ts` | `timestamptz` NOT NULL | event time of the value |
| `seq` | `bigint` NOT NULL | |
| `known_at` | `timestamptz` NOT NULL | receipt time |
| `walls` | `text[]` NOT NULL | no default |
| `residency` | `text` NOT NULL | |
| `source` | `text` NOT NULL | |
| `updated_at` | `timestamptz` NOT NULL DEFAULT `now()` | |

The writer replaces a row only with a later `(ts, seq)`. RLS is enabled and forced:

```sql
CREATE POLICY w ON live.latest_value FOR ALL TO live_writer USING (true) WITH CHECK (true);
CREATE POLICY r ON live.latest_value FOR SELECT TO live_reader
  USING (walls <@ current_setting('ifp.walls', true)::text[]);
```

`query-api` reads inside a transaction that starts with `SET LOCAL ifp.walls = '<the session
token's walls as a text[] literal>'`. Without the setting no row is visible. `latest_value` is
refused unless the session's time pair is `latest`.

---

## 5. `platform-db`: bookkeeping of the access zone

Four databases. Each has two roles: `<db>_owner` (LOGIN; migrations only; owns the schema) and
`<db>_app` (LOGIN; SELECT, INSERT, UPDATE, DELETE on the schema's tables unless a table says
otherwise). No role can connect to another service's database.

### 5.1 Database `registry`, schema `reg` (owner: `registry-api`)

Dynamic state only. Contracts, templates and policy are baked into images.

`reg.build`:

| Column | Type | Notes |
|---|---|---|
| `build_id` | `text` PRIMARY KEY | `b_` + 32 hex |
| `projection` | `text` NOT NULL | `research`, `risk`, `client`, `trading`, `ops` |
| `wall_scope` | `text` NOT NULL | for example `eu-m001` |
| `walls` | `text[]` NOT NULL | the walls of that scope; used to filter listings by the caller's scope |
| `region` | `text` NOT NULL | |
| `kind` | `text` NOT NULL | `'standing'` or `'requested'` |
| `time_mode` | `text` NOT NULL | `'latest'` or `'fixed'` |
| `as_of` | `date` | set when the build starts |
| `known_at` | `timestamptz` | |
| `cutoff` | `timestamptz` | |
| `status` | `text` NOT NULL | `'building'`, `'testing'`, `'live'`, `'previous'`, `'retired'`, `'failed'`. A row is created as `'building'` when the builder claims a request; waiting is a state of the request (`reg.build_request.status = 'queued'`), not of a build |
| `slot_no` | `integer` | the slot of the Ontop pool (until branch 54): 1-10 while `testing`, `live` or draining; else NULL. After its agent's switch a build has `slot_no` NULL. From branch 54 it takes the Neo4j slot number |
| `graph_slot_no` | `integer` | from branch 44: the slot of the Neo4j pool, 1 to `REGISTRY_GRAPH_SLOT_COUNT`, while `testing`, `live` or draining; else NULL. While its agent switches a build has both numbers. Goes in branch 54 (its value moves to `slot_no`) |
| `manifest` | `jsonb` | section 3.4 |
| `manifest_sha256` | `text` | |
| `synthetic`, `resident` | `boolean` | |
| `items_outside_view` | `bigint` | |
| `request_id` | `text` | the request that caused it |
| `created_at`, `published_at`, `live_at`, `retired_at` | `timestamptz` | |
| `expires_at` | `timestamptz` | requested builds: `live_at` + 24 h; NULL for standing |
| `failure_code` | `text` | for example `row_cap_exceeded`, `publish_test_failed`, `no_free_slot`; no business content |

Partial unique index: at most one row with `status = 'live'` per
(`projection`, `wall_scope`, `time_mode = 'latest'`). At most one `previous` build per pair is
kept for rollback.

`reg.slot` (ten rows, `slot_no` 1-10, until branch 44; from branch 44 one row per slot of each
pool: `REGISTRY_SLOT_COUNT` rows of pool `ontop` (until branch 54) and `REGISTRY_GRAPH_SLOT_COUNT` rows of pool
`neo4j`, the sizes of the migration states in `api/registry-api.md`):

| Column | Type | Notes |
|---|---|---|
| `pool` | `text` NOT NULL DEFAULT `'ontop'` | from branch 44: `'ontop'` (until branch 54) or `'neo4j'`. The primary key becomes (`pool`, `slot_no`). From branch 54 only `'neo4j'` rows remain |
| `slot_no` | `integer` NOT NULL | 1 .. the pool's size; with `pool` the primary key |
| `state` | `text` NOT NULL | `'idle'`, `'assigned'`, `'draining'` |
| `build_id` | `text` REFERENCES `reg.build` | NULL when idle |
| `generation` | `bigint` NOT NULL DEFAULT 0 | equals `generation` in the slot's assignment file |
| `updated_at` | `timestamptz` NOT NULL |

The slot identity is derived, not stored: `ontop-slot-<nn>` for pool `ontop` (until branch 54),
`neo4j-slot-<nn>` for pool `neo4j` (the registry returns it as `slot_identity` and
`graph_slot_identity`, `api/registry-api.md`).

`reg.build_membership` (from branch 44; the membership record of drawing 07):

| Column | Type | Notes |
|---|---|---|
| `build_id` | `text` NOT NULL REFERENCES `reg.build` | |
| `entity_id` | `text` NOT NULL | one entity id the build holds (every `id` of its `n_` tables); business ids are unique across classes |
| | | PRIMARY KEY (`build_id`, `entity_id`); index on `entity_id` |

Written once per build, at publish, by `PUT /v1/builds/{build_id}/membership` (caller
`projection-builder`); a second write of the same build is refused. `reg.build_member_set` holds
one row per written build: `build_id` PRIMARY KEY, `count` `integer` NOT NULL, `sha256` `text`
NOT NULL (of the sorted ids, one per line), `recorded_at` `timestamptz` NOT NULL. The registry
answers the restricted-membership route (`POST /v1/builds/restricted-membership`, yes or no per
build) from these rows and `reg.restriction`.

**Retention and erasure.** A build's rows are kept as long as the audit trail keeps that build's
envelopes (left-out item 1: everything is kept until compliance sets a period), not until the
build is retired: `restriction_check` judges stored envelopes of retired builds from them. This
table is a store of walled entity ids of every scope of the cell. It is named in the erasure item
(left-out item 6: the designed erasure process must cover it) and is searched by the barrier
suite's store search (part 5, the platform database). Up to 50,000 ids per build (`build_row_cap`). |

`reg.build_request` (the queue):

| Column | Type | Notes |
|---|---|---|
| `request_id` | `text` PRIMARY KEY | `req_` + 32 hex |
| `projection`, `wall_scope` | `text` NOT NULL | |
| `time_mode` | `text` NOT NULL | |
| `as_of` | `date` | NULL for latest |
| `known_at` | `timestamptz` | NULL for latest |
| `kind` | `text` NOT NULL | `'standing'` or `'requested'` |
| `requested_by` | `text` NOT NULL | `service:first-builds`, `service:projection-builder`, or `person:<sub>` |
| `reason` | `text` NOT NULL | why it was asked: `first_start`, `age`, `new_data`, `manual`, `repair` for a standing build; `question` for a requested build (`api/registry-api.md`, 5.6) |
| `requested_at` | `timestamptz` NOT NULL | |
| `status` | `text` NOT NULL | `'queued'`, `'claimed'`, `'done'`, `'failed'`, `'refused'` |
| `claimed_at`, `finished_at` | `timestamptz` | |
| `build_id` | `text` | once claimed |
| `refusal_code` | `text` | for example `queue_cap_reached`, `no_free_slot` |

`reg.restriction` (the query-time deny list; readable only by the query API instances; changed
only with an approval token):

| Column | Type | Notes |
|---|---|---|
| `restriction_id` | `text` PRIMARY KEY | `rst_` + 32 hex |
| `entities` | `jsonb` NOT NULL | array of `{ "class": "ifp:Issuer", "id": "ISS-GL-0042" }` |
| `reason_code` | `text` NOT NULL | as in `tokens.md`, section 5.2 |
| `added_at` | `timestamptz` NOT NULL | |
| `added_by`, `add_approved_by` | `text` NOT NULL | two different Keycloak `sub` values |
| `add_approval_id` | `text` NOT NULL UNIQUE | |
| `removed_at` | `timestamptz` | NULL while in force |
| `removed_by`, `remove_approved_by` | `text` | |
| `remove_approval_id` | `text` UNIQUE | |

`reg.cell_state` (one row):

| Column | Type | Notes |
|---|---|---|
| `one_row` | `boolean` PRIMARY KEY DEFAULT true CHECK (`one_row`) | |
| `last_restriction_change_at` | `timestamptz` | set on every add or remove. A build with `live_at` earlier than this shows the standing notice. This value is not secret. |

### 5.2 Database `catalog`, schema `cat` (owner: `catalog-api`)

Every entry carries `walls` (the walls of what it describes); listings are filtered by the
caller's wall scope with the same rule, `walls <@ scope`.

`cat.data_product`:

| Column | Type | Notes |
|---|---|---|
| `product_id` | `text` PRIMARY KEY | |
| `family` | `text` NOT NULL | the five data-mesh families |
| `name`, `owner` | `text` NOT NULL | `owner` = the owning team's id |
| `contract` | `jsonb` NOT NULL | the ODCS 3.2 document |
| `contract_version` | `text` NOT NULL | |
| `residency` | `text` NOT NULL | `GLOBAL`, `EU` or `US` |
| `synthetic` | `boolean` NOT NULL | |
| `records_availability` | `boolean` NOT NULL | |
| `wall_rule` | `jsonb` NOT NULL | as in the product's `product.yaml` |
| `walls` | `text[]` NOT NULL | every wall the product's rows can sit behind; `'{}'` if none |
| `core_graphs` | `text[]` NOT NULL | which core graphs it feeds |
| `lineage_inputs` | `text[]` NOT NULL | product ids |
| `public_approved_by` | `text` | required when an internal product has no wall |
| `registered_at` | `timestamptz` NOT NULL | |

`cat.lineage_event` (OpenLineage events as posted):

| Column | Type | Notes |
|---|---|---|
| `event_id` | `text` PRIMARY KEY | |
| `event_time` | `timestamptz` NOT NULL | |
| `event_type` | `text` NOT NULL | `START`, `COMPLETE`, `FAIL` |
| `job_name`, `run_id` | `text` NOT NULL | |
| `inputs`, `outputs` | `jsonb` NOT NULL | dataset names |
| `walls` | `text[]` NOT NULL | union of the walls of inputs and outputs |
| `document` | `jsonb` NOT NULL | the full event |

`cat.quality_score`: `product_id text`, `measured_at timestamptz`, `batch_id text`,
`score numeric(4,3) NOT NULL`, `checks_passed integer`, `checks_failed integer`,
`target numeric(4,3) NOT NULL`; PRIMARY KEY (`product_id`, `measured_at`).

`cat.freshness`: `product_id text` PRIMARY KEY, `target_seconds integer NOT NULL`,
`last_loaded_at timestamptz`, `last_known_at timestamptz`.

`cat.glossary_term`: `term text` PRIMARY KEY (for example `ifp:Issuer`), `kind text`
(`class`, `relation`, `property`, `attribute`, `concept`), `label text NOT NULL`,
`other_names text[] NOT NULL DEFAULT '{}'`, `definition text NOT NULL`,
`domain text NOT NULL` (one of the eight ontology domains), `fibo_iri text` (NULL = explicit "no
equivalent"), `describes_person boolean NOT NULL`.

`cat.owner`: `owner text` PRIMARY KEY, `name text NOT NULL`, `kind text` (`data-domain`,
`agent-team`, `platform`).

### 5.3 Database `session`, schema `ses` (owner: `session-service`)

`ses.session` - every session token issued; a closed session is a row with `closed_at` set.

| Column | Type | Notes |
|---|---|---|
| `sid` | `text` PRIMARY KEY | |
| `kind` | `text` NOT NULL | `agent`, `steward`, `system`, `build_test`, `xregion` |
| `sub` | `text` NOT NULL | |
| `agent`, `projection`, `contract`, `holder` | `text` | as in the token |
| `wall_scope` | `text` NOT NULL | |
| `all_walls` | `boolean` NOT NULL | |
| `purpose` | `text` NOT NULL | |
| `run_id`, `conversation_id`, `turn_id` | `text` | |
| `approval_id` | `text` | |
| `policy_decision_id` | `text` NOT NULL | |
| `issued_at`, `expires_at` | `timestamptz` NOT NULL | |
| `closed_at` | `timestamptz` | NULL = open (until `expires_at`) |
| `close_reason` | `text` | `answer_filed`, `turn_failed`, `cancelled`, `revoked`, `work_done` (a holder closing a session that is not tied to a turn), `expired` (set by `session-service` when it finds the session past `expires_at`) |

`ses.approval` - columns exactly as the record fields in `tokens.md`, section 5.2
(`approval_id text` PRIMARY KEY, `kind`, `cell`, `status`, `requested_by`, `requested_at`,
`request_auth_time`, `target jsonb`, `reason_code`, `decided_by`, `decided_at`,
`decision_auth_time`, `valid_until`, `used_at`).
CHECK (`decided_by IS NULL OR decided_by <> requested_by`).

Rows are never deleted; expired sessions older than 30 days may be pruned by a later job.

### 5.4 Database `ask`, schema `ask` (owner: `ask-service`)

No text of any question or answer, no facts. Text lives only in the audit store.

`ask.conversation`:

| Column | Type | Notes |
|---|---|---|
| `conversation_id` | `text` PRIMARY KEY | `cnv_` + 32 hex |
| `owner_sub` | `text` NOT NULL | Keycloak `sub`; only this person may read it |
| `wall_scope` | `text` NOT NULL | pinned for the conversation's life |
| `agent` | `text` NOT NULL | |
| `time_mode` | `text` NOT NULL | pinned: `latest` or `fixed` |
| `as_of` | `date` | |
| `known_at` | `timestamptz` | |
| `created_at`, `last_turn_at` | `timestamptz` NOT NULL | |

`ask.turn`:

| Column | Type | Notes |
|---|---|---|
| `turn_id` | `text` PRIMARY KEY | `trn_` + 32 hex (random, 128 bits) |
| `conversation_id` | `text` NOT NULL REFERENCES `ask.conversation` | |
| `seq` | `integer` NOT NULL | 1, 2, ... within the conversation |
| `owner_sub` | `text` NOT NULL | |
| `agent` | `text` NOT NULL | |
| `routed` | `text` NOT NULL | `automatic` or `chosen` |
| `route_reason_code` | `text` | `role_default`, `similarity`, `rule` |
| `model_route` | `text` | `local`, `hosted` or `stub`. The stub is a backend of the local route (`api/llm-gateway.md`); it is kept as `stub` so that a later read can show route `local` with engine `stub` (`api/ask-service.md`, section 9). NULL while no route is permitted |
| `status` | `text` NOT NULL | `received`, `running`, `filing`, `answered`, `refused`, `failed`, `cancelled`, `interrupted`, `not_recorded` |
| `session_id`, `run_id` | `text` | |
| `question_ref` | `text` | audit event id of `question.received` |
| `answer_ref` | `text` | audit event id of `answer.filed`; the receipt |
| `refusal_code` | `text` | |
| `evidence_state` | `text` | `verified` or `incomplete` |
| `created_at`, `finished_at` | `timestamptz` | |

UNIQUE (`conversation_id`, `seq`).

---

## 6. `audit-db`: the audit trail

Database `audit`, schema `aud`. Only `audit-service` connects.

| Role | Rights |
|---|---|
| `audit_owner` | migrations only; owns schema `aud` |
| `audit_writer` | `aud.event`, `aud.payload`, `aud.payload_share`, `aud.anchor`: INSERT, SELECT. `aud.subject_key`: INSERT, SELECT, and UPDATE of (`wrapped_key`, `nonce`, `destroyed_at`, `destroy_approval_id`) only. No DELETE anywhere. |

Triggers refuse UPDATE, DELETE and TRUNCATE on `aud.event`, `aud.payload`, `aud.payload_share`
and `aud.anchor` (message `ifp:append_only`).

`aud.event` - the hash chain. One chain per cell; `audit-service` assigns `seq` without gaps.

| Column | Type | Notes |
|---|---|---|
| `seq` | `bigint` PRIMARY KEY | 1, 2, 3, ... |
| `event_id` | `text` NOT NULL UNIQUE | `evt_` + 32 hex |
| `event_time` | `timestamptz` NOT NULL | set by `audit-service` |
| `event_type` | `text` NOT NULL | see the list below |
| `service` | `text` NOT NULL | identity of the reporting service (from its assertion) |
| `actor` | `text` | `person:<sub>`, `system:<id>`, `service:<identity>` |
| `session_id`, `run_id`, `turn_id`, `conversation_id` | `text` | |
| `wall_scope` | `text` | |
| `build_id` | `text` | |
| `operation` | `text` | `<contract>/<operation>` |
| `decision_id` | `text` | policy decision id |
| `outcome` | `text` NOT NULL | `ok`, `refused`, `error` |
| `reason_code` | `text` | |
| `pair_of` | `text` | on a "closed" event: the `event_id` of its "opened" event |
| `fields` | `jsonb` NOT NULL DEFAULT `'{}'` | counts, versions, ids, durations. Never text a person typed, never a fact value |
| `payload_refs` | `jsonb` NOT NULL DEFAULT `'[]'` | array of `{ "payload_id": ..., "kind": ..., "content_hmac": ... }` |
| `prev_hash` | `bytea` NOT NULL | 32 bytes; 32 zero bytes for `seq = 1` |
| `hash` | `bytea` NOT NULL | 32 bytes |

`hash = HMAC-SHA256( chain key, prev_hash || canonical_json(E) )` where `E` is the object of all
columns above except `prev_hash` and `hash` (`seq` as an integer, timestamps as strings, the
canonical form of `tokens.md`, section 4.1). The chain key is held by `audit-service`, not by the
database.

Event types used by all services (the audit service's contract gives the fields of each):
`release.loaded`, `call.refused`, `question.received`, `session.opened`, `session.refused`,
`session.closed`, `run.opened`, `run.closed`, `model.call.opened`, `model.call.closed`,
`query.opened`, `query.closed`, `answer.filed`, `answer.reopened`, `feedback.recorded`,
`build.requested`, `build.started`, `build.published`, `build.switched`, `build.failed`,
`build.retired`, `ingest.batch.opened`, `ingest.batch.closed`, `tick.window`,
`approval.requested`, `approval.decided`, `approval.refused`, `restriction.added`,
`restriction.removed`, `erasure.done`, `anchor.written`.
An `*.opened` event with no `*.closed` event pointing at it is a finding the verify command
reports.

`aud.payload` - text and envelopes, encrypted.

| Column | Type | Notes |
|---|---|---|
| `payload_id` | `text` PRIMARY KEY | `pay_` + 32 hex |
| `event_id` | `text` NOT NULL | |
| `kind` | `text` NOT NULL | `question`, `answer`, `prompt`, `response`, `envelope`, `parameters`, `history` |
| `ciphertext` | `bytea` NOT NULL | AES-256-GCM over the payload bytes |
| `nonce` | `bytea` NOT NULL | 12 bytes |
| `content_hmac` | `text` NOT NULL | keyed hash of the clear bytes (content-hash key) |
| `byte_length` | `integer` NOT NULL | |
| `created_at` | `timestamptz` NOT NULL | |

`aud.payload_share` - one row per person the payload concerns.

| Column | Type | Notes |
|---|---|---|
| `payload_id` | `text` NOT NULL | |
| `subject_id` | `text` NOT NULL | |
| `wrapped_share` | `bytea` NOT NULL | the share, encrypted (AES-256-GCM) with that subject's key |
| `nonce` | `bytea` NOT NULL | |

PRIMARY KEY (`payload_id`, `subject_id`). The payload's data key is the XOR of all its shares
(each 32 random bytes). Reading a payload therefore needs the key of **every** person it
concerns: the person who asked and every person whose facts appear (classes the ontology marks
as describing a person).

`aud.subject_key` - one key per data subject.

| Column | Type | Notes |
|---|---|---|
| `subject_id` | `text` PRIMARY KEY | `person:<Keycloak sub>`, `system:<id>`, or `data_subject:<Class>/<entity id>` (for example `data_subject:ClientContact/CCT-EU-0001`) |
| `wrapped_key` | `bytea` | the subject's 32-byte key, encrypted with the payload master key; **NULL after erasure** |
| `nonce` | `bytea` | |
| `created_at` | `timestamptz` NOT NULL | |
| `destroyed_at` | `timestamptz` | |
| `destroy_approval_id` | `text` | the two-person approval |

Erasure = set `wrapped_key` and `nonce` to NULL. Every payload that needs that key becomes
unreadable; `aud.event` and its hashes are untouched.

`aud.anchor`: `seq bigint` PRIMARY KEY (the event sequence anchored), `hash bytea NOT NULL`,
`anchored_at timestamptz NOT NULL`, `ack text NOT NULL` (what `audit-anchor` returned).
The same line is appended by `audit-anchor-<cell>` to `anchor.log` in volume
`<cell>-audit-anchor`, as `<seq> <hex hash> <timestamp>`.

---

## 7. `portal-db`: the portal's own data

Database `portal`, Django tables in schema `public`. Roles: `portal_owner` (used by
`portal-migrate`) and `portal_app` (used by `portal`; SELECT, INSERT, UPDATE, DELETE).

**Nothing a person types is stored here.** No question, answer, fact, prompt or free text.

| Table | Columns | Notes |
|---|---|---|
| `accounts_websession` | `session_key varchar(64)` PRIMARY KEY; `user_sub varchar(64)` NOT NULL; `display_name varchar(200)`; `username varchar(150)`; `job_roles jsonb` NOT NULL; `access_token_enc bytea` NOT NULL; `refresh_token_enc bytea` NOT NULL; `access_expires_at timestamptz` NOT NULL; `auth_time timestamptz` NOT NULL; `created_at`, `last_seen_at`, `expires_at timestamptz` NOT NULL | the server side of the cookie `ifp_<cell>_session`. Keycloak tokens encrypted with `token-enc.key`. Idle limit 30 minutes, at most 8 hours |
| `contexts_lastcontext` | `user_sub varchar(64)` PRIMARY KEY; `context_id varchar(64)` NOT NULL; `updated_at timestamptz` | the last working context used (a wall scope id) |
| `conversations_conversation` | `conversation_id varchar(40)` PRIMARY KEY; `owner_sub varchar(64)` NOT NULL; `context_id varchar(64)` NOT NULL; `agent varchar(32)` NOT NULL; `title varchar(200)` NOT NULL; `time_mode varchar(8)` NOT NULL; `as_of date`; `known_at timestamptz`; `created_at`, `last_turn_at timestamptz` NOT NULL; `archived boolean` NOT NULL DEFAULT false | `title` is generated and content-free: `<Agent name> - <context label> - <date>`, for example `Risk agent - Mandate M-EU-001 (EU) - 21 Dec 2026` |
| `conversations_turnpointer` | `turn_id varchar(40)` PRIMARY KEY; `conversation_id varchar(40)` NOT NULL REFERENCES `conversations_conversation`; `seq integer` NOT NULL; `status varchar(16)` NOT NULL; `receipt_ref varchar(40)`; `created_at timestamptz` NOT NULL | a pointer; the content is fetched from the platform every time |
| `feedback_feedback` | `id bigserial` PRIMARY KEY; `turn_id varchar(40)` NOT NULL; `owner_sub varchar(64)` NOT NULL; `rating smallint` NOT NULL CHECK IN (-1, 1); `category varchar(24)` NOT NULL CHECK IN (`'helpful'`, `'wrong'`, `'stale'`, `'missing_source'`, `'should_not_see'`); `created_at timestamptz` NOT NULL | a rating plus a category; no free text |
| `library_pin` | `id bigserial` PRIMARY KEY; `owner_sub varchar(64)` NOT NULL; `turn_id varchar(40)` NOT NULL; `created_at timestamptz` NOT NULL; UNIQUE (`owner_sub`, `turn_id`) | a pinned answer is a pointer |
| `django_migrations`, `django_content_type` | Django's own | no Django `auth` users: people exist only in Keycloak |

---

## 8. `identity-db`: Keycloak

Global. Database `keycloak`, role `keycloak` (owner). Keycloak creates and migrates its own
tables. Nothing else connects. The realm `ifp` is imported from the image at first start
(`deploy/keycloak/realm-ifp.json`).

---

## Choices made here

- Version identity in record tables is (`id`, `valid_from`): a restatement repeats `valid_from`
  with a later `known_at`; a new version has a later `valid_from` and supersedes the older one
  even if the older one's `valid_to` is open.
- A `retracted` flag lets a source withdraw a version without any update.
- Wall and residency checks that need a look-up are a trigger (`ctl.enforce_tags`) rather than a
  CHECK, raising the same SQLSTATE a CHECK would (`23514`).
- This cell's region is a database setting (`ifp.region`) fixed at first start.
- The "items outside your view" count is computed by one `SECURITY DEFINER` function that
  returns only a number.
- On `serving-db` three functions owned by a role that cannot sign in do the locking, the reader
  role and the drop; the builder has no right on a build after the lock.
- Quality and freshness travel with the build in a `source_stamp` table.
- One generic `score` table per build; one `reach_<chain>` table per named chain.
- Series are stored in two tables: `ts.series_value` (batch) and `ts.tick` (stream).
- A payload's data key is the XOR of one share per person concerned, so losing any one person's
  key erases it. This follows the design ("needs the keys of every person the payload concerns")
  and over-erases on purpose; it needs a data-protection review.
- A restriction names a list of entities; one row of `reg.cell_state` drives the standing notice.
- The portal stores no saved questions (they would be typed text); only pins.
- Platform cap: 50,000 rows per build. Requested builds expire 24 hours after going live.
- After the review: `ctl.wall` is written only by `record_owner`; the steward roles hold SELECT
  on the tables under the security-invoker views; `source_stamp.quality_score` and
  `last_loaded_at` may be NULL; a standing build's `:as_of` is `IFP_DEMO_DATE` when set; a series
  window ends at the newest point not later than `:as_of`; the ID token is not stored.
- Branch 41 (drawing 07): the staging schema of every build stays and is the load source of its
  Neo4j slot, read as the build's own reader after the lock; `d_`, `score`, `reach_`, `chunk`
  and `tick_slice` are never imported; decimals are exported as scaled 64-bit integers and a value
  out of range fails the build (`decimal_out_of_range`); the algorithm lock is an advisory lock in
  `serving-db`, taken by the query API instances as a build's reader.
- Branch 41: the registry gets two slot pools (`reg.slot.pool`), `graph_slot_no` on a build, and
  the membership record (`reg.build_membership`, `reg.build_member_set`), kept as long as the
  audit trail and covered by the erasure item and the store search.
