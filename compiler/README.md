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
| `ontology/` | record tables, mappings, lenses, glossary, taxonomy lists, data checks, term checks |
| `data-products/<family>/<product>/` (`contract.odcs.yaml`, `mapping.yaml`, `product.yaml`) | ingest plans, data checks, catalog list, plan sources |
| `agents/<agent>/` (contract, projection, templates, questions, `agent.yaml`, instructions) | compiled contracts and templates, mappings, OpenAPI and MCP lists, builder plans, questions |
| `systems/<system>/` (`registration.yaml`, `contract.yaml`) | the system's contract, templates, mapping, OpenAPI and MCP lists |
| `policy/*.yaml`, `policy/rego/*.rego` | policy data and the OPA bundle |
| the committed `generated/db/record/` | what was released: migrations are additive (below) |

**Policy sources before branch 07.** Branch 07 (`feat/policy-opa-bundle`) writes `policy/`. Until
it is merged the compiler reads `compiler/bootstrap/policy/`: the six YAML files exactly as
`generated-layout.md`, section 5, writes them, and the deny-all rules of the skeleton. As soon as
`policy/` exists the bootstrap folder is not read; remove it then and compile again.

## What it writes

| Path under `generated/` | Section |
|---|---|
| `db/record/0001_ctl.sql` to `0005_stw_views.sql`, `manifest.json` | 7.2 |
| `ontop/<contract>/mapping.obda`, `ontology.ttl`; `ontop/steward/mapping.obda`, `lenses.json`, `ontology.ttl` | 7.3 |
| `openapi/<contract>.openapi.json`, `mcp/<contract>.tools.json` | 7.4 |
| `templates/<contract>/<operation>.json`, `templates/_platform/identity_probe.json` | 7.5 |
| `builder/<projection>.plan.json`, `ingest/<product>.plan.json` | 7.6 |
| `checks/<product>.checks.json` | 7.7 |
| `policy/bundle/` (`.manifest`, `data.json`, `ifp/*.rego`, `system/authz.rego`), `policy/data.json` | 7.8 |
| `release.json` | 7.9 |
| `contracts/<contract>.json` | 7.10 |
| `catalog/products.json`, `catalog/glossary.json` | 7.11 |
| `taxonomies/<scheme>.json` | 7.12 |
| `instructions/<agent>.md`, `questions/<agent>.json`, `questions/<agent>.tests.json` | 4.5, 4.6 |

`<contract>` is each agent (`research`, `risk`, `client`, `trading`, `ops`) and each system
(`sys-sample-dashboard`). The generated files hold both cells: nothing the compiler writes is
per cell, and the cells differ only by the policy data and the `cells` of the test questions.

## Choices made here

- **Released migrations are read back.** When `generated/db/record/manifest.json` exists, its
  files are the release: they are kept byte for byte, and a new class, relation, property or
  attribute goes into one new file `NNNN_ontology_<version>.sql` (`CREATE TABLE`, `ALTER TABLE
  ... ADD COLUMN` and `CREATE OR REPLACE VIEW`). A term of the manifest that is gone, a column
  whose type changed and a released file that was edited stop the compile with
  `breaking_ontology_change` and what to do.
- **The identity check.** A team writes no `ifp:Build...` and no `ifp:rec...` term; any template
  that does is refused (`forbidden_sparql`): a hand-written check can only differ from the
  compiler's, which uses the four platform slots no team can write. The compiler puts its check on
  the first line of the outermost `WHERE` group of every template, and the provenance pattern on
  its last lines.
- **The compiled SPARQL** keeps the team's text with comments removed, white space made single,
  continued lines joined and the lines indented by depth; `?_p_<name>` becomes `{{<name>}}`.
- `source_sha256` of a compiled template is the SHA-256 of the `.rq` file, a newline, and the
  `.yaml` file.
- **A system contract** gets its own templates (`templates/sys-sample-dashboard/`, the
  projection's templates with `contract` set to the system's), its own mapping (equal to its
  projection's), and no `__other_region` form. Its registration must name the scope `public`.
- **Release parts.** Every generated file but `release.json` and the bundle's `.manifest` lies
  in exactly one part, so `release` changes with any of them: `ontology` = the ontology's source
  files; `contracts` = `contracts/`, `openapi/`, `mcp/`, `instructions/`, `questions/`,
  `builder/`; `mappings` = `ontop/`; `templates` = `templates/`; `policy` = `policy/` without
  `.manifest`; `checks` = `checks/`, `ingest/`, `catalog/`, `taxonomies/`; `record_migrations` =
  `db/record/`. The bundle's revision is the `policy` part (`api/opa-policy.md`, 10).
- **Policy data**: every scope has `all_walls` (false but for `<cell>-all`), so a rule never meets
  a missing key.
- **Codes beyond section 8**: `syntax` (a file that does not parse or misses a key), `wrong_name`
  (a name that must equal a folder or another file), `unknown_column` (a mapping or a tag rule
  names a column the data contract lacks), `unsupported_shape` (a shape that cannot become a data
  check), `sql_in_spec` and `code_in_spec` (a declarative file holds SQL or program code: CMP-09).
- **Owners of the catalog list**: `platform` is kind `platform`, `<name>-team` kind `agent-team`,
  every other owner kind `data-domain`; the name is the id with spaces, first letter capital.
- The OpenAPI documents also state the two credentials (`X-IFP-Assertion`, the bearer session
  token) as security schemes, and the answer of `request_build` (`BuildRequest`, 200 or 202).

## Not built yet

| What | Why | Until |
|---|---|---|
| `--translate` (`translated_sql` in compiled templates, 7.5) | needs Ontop in development mode in this image | branch 14 (Ontop image); the query API's equivalence test in branch 18 needs `risk/fund_holding_weight` |
| CMP-16 (a mapping loaded in Ontop) | needs the Ontop image and supervisor | branch 14 |
| CMP-17 (steward lenses in Ontop) | needs `ontop-steward` | branch 31 |

These cases are written in `tests/test_l2.py` and `tests/test_release.py` and marked "expected to
fail until" that branch.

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
| CMP-16, CMP-17 | `tests/test_l2.py`, expected to fail until branches 14 and 31 |
| CMP-18 | `tests/test_checks.py` (the compiled checks and pySHACL agree on a fixture row set) |
| OLG-15 and the other generated files | `tests/test_outputs.py` |

Measured on the development machine: the unit tests take about four minutes*, the L2 run about a
minute after its images are built.
