# compiler

The schema compiler: one program that derives every file under `generated/` from the ontology,
the data-product contracts, the agents' and systems' contracts and the policy sources. The
contract is `docs/contracts/generated-layout.md` (section 8 for the program, section 7 for what it
writes); the test plan is `docs/test-plans/schema-compiler.md`.

A line marked with * says something that has not been verified yet.

## Run it

Only Docker is needed. From the repository root:

| What | Command |
|---|---|
| The tests: "generated/ is current", then the unit tests | `docker build --target test -f compiler/Dockerfile .` |
| Only "generated/ is current" (standard gate, item 4) | `docker build --target check -f compiler/Dockerfile .` |
| Write `generated/` again, no folder mounted | `docker build --target out --output type=local,dest=generated -f compiler/Dockerfile .` |
| Write `generated/` again with the developer tool | `docker compose -f tools/compose.tools.yaml run --rm compiler build` |
| Check the sources only | `docker compose -f tools/compose.tools.yaml run --rm compiler validate` |
| Which sources a generated file comes from | `docker compose -f tools/compose.tools.yaml run --rm compiler explain generated/<path>` |
| CMP-13 against a real record database (L2) | `powershell -File compiler/l2/run.ps1` or `sh compiler/l2/run.sh` |
| The Cypher checker's L2 (Neo4j, PostgreSQL) | `sh compiler/l2/cypher/run.sh` |

The image starts `FROM ifp/python-base`, like every in-house image: build the stack once, or the
base image alone (`docker build -f deploy/images/python-base/Dockerfile -t ifp/python-base .`).
The `out` target writes and overwrites but does not remove a file that is no longer generated;
`build` through the tool does.

Inside the image: `python -m compiler validate|build|check|explain [--root DIR] [--out DIR]`. Exit
codes: 0 ok; 1 `check` found differences (each path is printed); 2 the sources do not compile.
Every refusal is one line, `<source file>:<line>: <code>: <plain sentence>`, and the compiler
reports all of them at once, then writes nothing.

## What it reads

| Source | Used for |
|---|---|
| `ontology/` | record tables, the label map, glossary, taxonomy lists, data checks, term checks |
| `data-products/<family>/<product>/` (`contract.odcs.yaml`, `mapping.yaml`, `product.yaml`) | ingest plans, data checks, catalog list, plan sources |
| `agents/<agent>/` (contract, projection, templates, questions, `agent.yaml`, instructions) | compiled contracts and templates, OpenAPI and MCP lists, builder and export plans, deny expansions, questions |
| `systems/<system>/` (`registration.yaml`, `contract.yaml`) | the system's contract, templates, OpenAPI and MCP lists |
| `policy/` (`render_bundle.py`, `*.yaml`, `rego/`) | the OPA bundle and the policy data, rendered by `policy/render_bundle.py`; the YAML also for the scopes and purposes the other sources name |
| the committed `generated/db/record/` | what was released: migrations are additive (below) |

**The policy bundle is rendered by branch 07's renderer.** The compiler loads
`policy/render_bundle.py` and calls its `render()`; it renders nothing itself. It then refuses a
release whose `policy` part differs from the bundle's revision.
## What it writes

| Path under `generated/` | Section |
|---|---|
| `db/record/0001_ctl.sql` to `0005_stw_views.sql`, `manifest.json` | 7.2 |
| `openapi/<contract>.openapi.json`, `mcp/<contract>.tools.json` | 7.4 |
| `templates/<contract>/<operation>.json`, `templates/_platform/identity_probe.json` | 7.5 |
| `templates/_platform/build_node.json`, `publish_counts.json`, `publish_walls.json`, `publish_residency.json`, `write_probe.json`: the platform's Neo4j templates, written outside the team checker (`compiler/templates.py`, `PLATFORM_NEO4J`; CMP-67) | 7.5 |
| `builder/<projection>.plan.json`, `ingest/<product>.plan.json` | 7.6 |
| `checks/<product>.checks.json` | 7.7 |
| `policy/bundle/` (`.manifest`, `data.json`, `ifp/*.rego`, `system/authz.rego`), `policy/data.json` | 7.8 |
| `release.json` | 7.9 |
| `contracts/<contract>.json` | 7.10 |
| `catalog/products.json`, `catalog/glossary.json` | 7.11 |
| `taxonomies/<scheme>.json` | 7.12 |
| `instructions/<agent>.md`, `questions/<agent>.json`, `questions/<agent>.tests.json` | 4.5, 4.6 |
| `graph/label_map.json`, `graph/deny/<contract>.json`, `builder/<projection>.export.json` (from branch 43) | 7.13, 7.6 |

`<contract>` is each agent (`research`, `risk`, `client`, `trading`, `ops`) and each system
(`sys-sample-dashboard`). The generated files hold both cells: nothing the compiler writes is
per cell, and the cells differ only by the policy data and the `cells` of the test questions.

## Cypher (drawing 07, branch 43)

The contract is `generated-layout.md` 4.2 (`subgraphs`, `defining_relations`), 4.4 "The Cypher
form" (the closed allow-list, the deny filter, traversal and algorithm templates), 7.5 (the
members of a compiled template), 7.6 (the export plan), 7.9 (the part `graph`) and 7.13 (the label
map and the deny expansion); the cases are CMP-23 to CMP-64 of `docs/test-plans/schema-compiler.md`.
The switch branches (47 to 52) wrote the `.cypher` files. Every compiled template has `engines`
`["neo4j"]`.

| Team file | Kind | `engines` of the compiled template |
|---|---|---|
| `<op>.cypher` + `<op>.yaml` | `graph` or `traversal` (`traversal: {form: stepwise or bounded, seed, frontier_column}`, `node_cap`, no `limit`) | `["neo4j"]` |
| `<op>.yaml` with `kind: algorithm`, `algorithm: {name, subgraph, parameters}` and `node_cap` | `algorithm` | `["neo4j"]`; `cypher` null, the texts in `algorithm` |

Every compiled template carries `engines`, `cypher`, `cypher_parameters`, `deny`, `node_cap`,
`size_rule`, `traversal`, `algorithm` and `cypher_source_sha256`; the compiled contract's operations
carry `kind` and `engines`.

**The checker** (`compiler/cypher_check.py`) parses the `.cypher` file with the shared parser
`ifp_common.cypher` (the grammar is the closed clause list; `libs/ifp_common/README.md`) and walks the
tree against the tables of 4.4: no LIMIT (`limit_in_template`); ORDER BY and SKIP after the final
RETURN only; one label per node pattern, every node labelled or reached by a typed relationship,
every relationship typed; no map literal outside a pattern, no map projection, no `=~`, no `reduce`,
no dynamic property, no nested subquery expression (`clause_not_allowed`); a pattern predicate
outside `EXISTS {}` (`deny_unfilterable`); functions by name (`function_not_allowed`), the
compiler-only names, `$deny` and `$_...` (`compiler_only_function`; `$_frontier`, `$_visited` only in
a stepwise traversal, else `pattern_kind`), procedures (`procedure_not_allowed`); `:Build`, `walls`,
`residency` and `_`-prefixed properties (`label_not_in_contract`); variable-length, quantified and
shortest-path patterns only in `kind: traversal` (`pattern_kind`) with a literal upper bound of at
most `caps.chain_depth_cap` (`unbounded_pattern`); the rules of 4.4 under their names
(`subject_class`, `parameter_mismatch`, `column_type`, `missing_scale`, `aggregate_rule`; the ORDER BY
rule as `clause_not_allowed`); decimals (`decimal_expression`): a decimal parameter takes the scale of
the property it is compared with, a decimal literal compared with a decimal property is written
scaled (`h.weightPct >= 3.0` becomes `>= 30`), computed decimals only `sum`, `+` and `-` at one scale,
a float literal anywhere else refused. An entity column is `v.id` of a labelled node or an entity
parameter (`$fund AS fund`).

**The generator** writes the compiled text from the checked tree (`render`, never the team's text):
the `:Build` match first; for `traversal` the `$deny` filter on every node pattern (unnamed ones get
`_n1`, `_n2`, ...), `all(_x IN nodes(p) WHERE NOT _x.id IN $deny)` on every variable-length path (named
`_p1`, ... when the team did not), and the same in pattern comprehensions, COUNT {}, EXISTS {} and
COLLECT {}; the provenance columns (`source`, `validFrom`, `validTo`, `knownAt`) of `provenance_of`,
and `_prov_walls` for a traversal; date and dateTime parameters read with `date()` and `datetime()`;
`LIMIT limit + 1` (`node_cap` for a traversal). Look-ups and totals get no `$deny`.

**Algorithms** (`compiler/algorithms.py`): `louvain`, `leiden`, `wcc`, `bfs`, `dijkstra`, `yens`,
`jaccard`, `cosine` on a subgraph type of the contract (`subgraphs`, `algorithm_rule`). The compiler
writes the count (the size rule, left-out item 24 (b): above `size_rule`, at most the caps
`projection_max_nodes` 17,728 and `projection_max_relationships` 62,520, or above `node_cap`: 413
`algorithm_too_large`), the Cypher-aggregation projection, the estimate, and the stream call with the
mapping back (`gds.util.asNode`, `$deny` again, the canonical community id = the smallest member id,
scores and costs as scaled integers at scale 3, `_prov_walls`). `jaccard` and `cosine` are
stream-only (owner's decision of 2026-12-25, CMP-66): the count, then the stream alone; `project` and
`estimate` are null and no text names `$_graph`. Their count covers every candidate the stream may
compare (the given node included), so the supervisor refuses above `node_cap` and the stream's
`LIMIT node_cap` never cuts. The caps are read from
`policy/caps.yaml` once branch 45 adds them; until then the compiler uses those two values.

**The ontology on Neo4j** (`compiler/graphmap.py`): `graph/label_map.json`,
`builder/<projection>.export.json` (only `n_`, `e_` and `build_identity`; the others in
`not_exported`; sorted by the primary key; `threads: 1`; decimals as `:long` with their scale; the
FastRP settings) and `graph/deny/<contract>.json` (one SQL step per `defining_relations` entry,
`rounds` = the number of steps).

## Choices made here

- **Released migrations are read back.** When `generated/db/record/manifest.json` exists, its
  files are the release: they are kept byte for byte, and a new class, relation, property or
  attribute goes into one new file `NNNN_ontology_<version>.sql` (`CREATE TABLE`, `ALTER TABLE
  ... ADD COLUMN` and `CREATE OR REPLACE VIEW`). A term of the manifest that is gone, a column
  whose type changed and a released file that was edited stop the compile with
  `breaking_ontology_change` and what to do.
- **The identity check.** A team writes no `:Build` match and no `_prov_` column; a template that
  does is refused (`label_not_in_contract`, `compiler_only_function`): a hand-written check can only
  differ from the compiler's, which uses the four platform slots no team can write. The compiler
  puts its `:Build` match first in every compiled text, and the provenance columns last in the
  final `RETURN`.
- `source_sha256` of a compiled template is the SHA-256 of the `.cypher` file, a newline, and the
  `.yaml` file (an algorithm template: an empty query file, a newline and the `.yaml`).
  `cypher_source_sha256` is the SHA-256 of the `.cypher` file (of the `.yaml` for an algorithm).
- **A system contract** gets its own templates (`templates/sys-sample-dashboard/`, the
  projection's templates with `contract` set to the system's) and no `__other_region` form. Its registration must name the scope `public`.
- **Release parts.** Every generated file but `release.json` and the bundle's `.manifest` lies
  in exactly one part, so `release` changes with any of them: `ontology` = the ontology's source
  files; `contracts` = `contracts/`, `openapi/`, `mcp/`, `instructions/`, `questions/`,
  `builder/` (not the export plans); `graph` = `graph/` and
  `builder/*.export.json`; `templates` = `templates/`; `policy` = `policy/` without
  `.manifest`; `checks` = `checks/`, `ingest/`, `catalog/`, `taxonomies/`; `record_migrations` =
  `db/record/`. The bundle's revision is the `policy` part (`api/opa-policy.md`, 10).
- **Codes beyond section 8**: `syntax` (a file that does not parse or misses a key), `wrong_name`
  (a name that must equal a folder or another file), `unknown_column` (a mapping or a tag rule
  names a column the data contract lacks), `unsupported_shape` (a shape that cannot become a data
  check), `sql_in_spec` and `code_in_spec` (a declarative file holds SQL or program code: CMP-09).
- **Owners of the catalog list**: `platform` is kind `platform`, `<name>-team` kind `agent-team`,
  every other owner kind `data-domain`; the name is the id with spaces, first letter capital.
- The OpenAPI documents also state the two credentials (`X-IFP-Assertion`, the bearer session
  token) as security schemes, and the answer of `request_build` (`BuildRequest`, 200 or 202).

## Not built yet

Nothing of the compiler's own cases.

## Tests

`tests/` holds the L1 cases; `l2/` the L2 case CMP-13 (a throw-away Compose project with its own
name, no published port, removed after the run).

| Case | Where |
|---|---|
| CMP-01, CMP-02, CMP-20, CMP-21 | `tests/test_release.py` |
| CMP-03, CMP-04, CMP-05, CMP-07 (refusal), CMP-08, CMP-09, CMP-19, every code of section 8 | `tests/test_gate.py` |
| CMP-06, CMP-07 (insertion), OLG-14 | `tests/test_templates.py` |
| CMP-10, CMP-11, CMP-22 | `tests/test_surfaces.py` |
| CMP-12, CMP-14, CMP-15 | `tests/test_records.py` |
| CMP-13 | `l2/tests/test_record_db.py` (pointer in `tests/test_l2.py`) |
| CMP-18 | `tests/test_checks.py` (the compiled checks and pySHACL agree on a fixture row set) |
| OLG-15 and the other generated files | `tests/test_outputs.py` |
| CMP-60: the eleven caps of drawing 07 with the values of `generated-layout.md` 5 (branch 55) | `tests/test_outputs.py` |
| CMP-56: the steward export | no test: the compiler does not write `generated/graph/steward.export.json` yet (the steward loader runs without it; `services/steward-loader/TESTPLAN.md`, STL-01). Listed in `docs/design/left-out.md` item 20 |
| CMP-23 to CMP-47, CMP-51, CMP-62, CMP-64: the Cypher checker, its conformance suite (the hostile cases), the generator, decimals, the slot's allow-list | `tests/test_cypher.py` (fixtures in `tests/fixtures/cypher/`) |
| CMP-67: the platform's Neo4j templates | `tests/test_templates.py` |
| CMP-68: the `Envelope` schema in its branch-45 form (`completion`, `engine`, `marks`, `provenance.walls`) | `tests/test_surfaces.py` |
| CMP-48 to CMP-50, CMP-52, CMP-53, CMP-55, CMP-58, CMP-65, CMP-66: algorithm and traversal templates, label map, deny expansion, export plan, one engine, a whole compile | `tests/test_cypher_algorithms.py` |
| LIB-26 to LIB-28: the shared parser | `libs/ifp_common/tests/test_lib_26_28_cypher.py` (the base image's test stage) |

Measured on the development machine: the unit tests take about four minutes*, the L2 run about a
minute after its images are built.

Removed in branch 54: CMP-16, CMP-17, CMP-59, `tests/test_translate.py` and the translate L2 - Ontop
removed (branch 54).
