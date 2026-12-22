# Test plan: agent contracts and the sample system

This page says what is checked for `agents/` and `systems/`, how, and what is
left for later branches.

A line marked with * says something that has not been verified yet.

## How to run

You need Docker and nothing else. From the root of the repository:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The build fails when a check fails. It uses Python 3.13 with pinned packages
(`tests/semantics/requirements.txt`). No check reaches the internet. No check
needs a database or a running service.

The checks are in `tests/semantics/`, in the modules `test_agents_*.py` and
`test_systems_*.py`. The helpers are `agentlib.py` and `sampleworld.py`.

## What is checked

### Files (`test_agents_files.py`)

| Check | Rule from |
|---|---|
| The five agent folders exist. Each has exactly the five files and a `templates/` folder with a `.rq` and a `.yaml` file per operation. | layout 4.1 |
| Every file is ASCII, has LF line ends, one final newline, no tab, no trailing space. | layout 1 |
| No file holds a machine path, an e-mail address or the name of a licensed scheme. | owner decisions |
| A marker planted behind a wall appears in `questions.yaml` only. | demo world 7.3, 7.4 |
| Every YAML file validates against a JSON Schema (`schemas/agents.yaml`). | layout 4.2 to 4.6 |
| `agent.yaml`: at most 8 steps, citations required, language `en`. | agent runtime |
| `instructions.md` is short (at most 2500 characters*), names only operations of the contract, and names every template. | layout 4.6 |

### Contracts (`test_agents_contracts.py`)

| Check | Code |
|---|---|
| Every class, relation and property exists in `ontology/`. | `unknown_term` |
| Both ends of every relation are classes of the contract. | `relation_end_outside_contract` |
| Every operation has both template files; every template is listed. | `unknown_operation`, `operation_not_listed` |
| Surface, purpose and the operation names are those of the demo world. | `demo_world` |
| The Risk contract has exactly the four operations other contracts print. | - |

### Projection specs (`test_agents_projections.py`)

| Check | Code |
|---|---|
| `row_cap` is at most the platform cap (50000). | `row_cap_too_high` |
| Nodes and edges exist; both ends of an edge are nodes. | `unknown_term`, `edge_end_missing` |
| Each step of a chain is an edge, and each step starts where the one before ends. | `not_an_edge`, `chain_broken` |
| The depth of a chain is at least 1 and at most its number of steps. | `chain_depth` |
| A similar-item edge names a chain that starts at its class. | `derived_edge_mismatch` |
| Scores, chunks and series name nodes and edges of the projection. | `not_a_node`, `not_an_edge` |
| A chunk text names only properties that exist: `{property}` or `{relation.property}`. | `chunk_placeholder` |
| A weight is read from a number on the relation or on one of its ends. | `weight_source` |
| The projection holds every class and relation of the contract, and the classes and series of the demo world. | `term_outside_projection`, `demo_world` |
| No SQL, no program code. Extraction by a model is off. | `sql_in_spec`, `code_in_spec` |

### Templates (`test_agents_templates.py`)

| Check | Code |
|---|---|
| The query parses as SPARQL (rdflib). | `sparql_syntax` |
| `SELECT` or `ASK` only; no update; no `SERVICE`; no path with `*`, `+` or `?`. | `forbidden_sparql` |
| Only terms of the contract, the link-node terms and `rdf:type`. No variable in the place of a relation. | `term_outside_contract`, `unknown_term` |
| No build-identity term and no provenance term. | `compiler_term` |
| No variable that starts with `_` other than a blank. | `reserved_variable` |
| No `LIMIT`, no `SELECT *`, no `FROM`, no `GRAPH`. | `house_rule` |
| Every part of the query is tied to the rest by a shared variable. A part on its own would multiply the rows and ignore what was asked. | `cross_product` |
| A link node names its relation and both ends, and the query holds that relation between the same two ends. | `link_untied` |
| The blanks `?_p_<name>` and the declared parameters are the same set. | `parameter_mismatch` |
| Subject, provenance variable, columns and the names in the statement are selected by the query and not bound inside `OPTIONAL` only. | `result_mismatch` |
| A total over groups has a `group_size` integer column, only `enum` or `boolean` parameters, a `GROUP BY` and no entity column. No name ends in `__other_region`. | `aggregate_rule` |
| With a sample value in every blank the query still parses, has no blank left and runs on an empty graph. | `blank_misplaced` |
| Every template has an `ORDER BY`. | - |
| Every entity parameter comes back as an entity column, so the restriction rule can see it. | demo world, case P5 |
| The operation names of the demo world exist with exactly that name. | demo world 3 |

### Test questions (`test_agents_questions.py`)

| Check | Code |
|---|---|
| At least five questions per agent, at least five with an expected answer. | - |
| The operation exists in the contract. | `unknown_operation` |
| Each wall scope has a standing view of this agent. | `unknown_scope` |
| The parameters are those of the operation and their values are valid. | `parameter_mismatch` |
| Each expected value names a column of the operation. | `unknown_column` |
| The counts fit: not below the facts listed, not above the limit. | `fact_count` |
| A publish test runs a template, not a platform operation. | `publish_test_not_template` |
| Every question of the demo world is there with its operation and parameters. The slice question is there word for word. | demo world 8 |
| Every template has a publish test. Every standing view has one in each cell. | - |

### Expected answers (`test_agents_answers.py`)

A small sample world holds the planted cases of the demo world
(`fixtures/agents/sample_world.yaml`). For each agent, cell and wall scope it
is turned into the statements a view would show. Then every publish test is
run with rdflib: the template is filled with the parameters of the question,
and its rows are compared with the expected facts, as text, by column name.

| Check |
|---|
| Every expected fact is among the rows. The number of rows is the expected count. No forbidden text is in a value, a statement or a label. |
| The slice returns the eight exposures, the largest size first, in both cells. |
| `holding_totals` counts 3 and 17 holdings for mandate 1, and 6 and 14 for mandate 2. It leaves the public fund out and names no record. |
| Every template returns a row at least once. Two templates have no planted case; they are run on sample rows. |
| No sample view holds a marker of another wall or of the other cell. |

### The sample system (`test_systems_files.py`)

| Check | Code |
|---|---|
| `systems/sample-dashboard/` holds `registration.yaml` and `contract.yaml`. Both validate against a schema (`schemas/systems.yaml`). | layout 6 |
| The contract names only operations of the Ops contract. | `unknown_operation` |
| Names fit: folder, system, contract, Keycloak client, identity. | `wrong_name` |
| The projection has a standing view behind no wall. | `unknown_scope` |
| Both files are exactly those of the demo world. | demo world 5 |

### The checks themselves (`test_agents_fixtures.py`)

`fixtures/agents/bad_cases.yaml` holds more than a hundred source files with
one mistake each: a forbidden query, a term outside the contract, a broken
chain, a wrong question, a file of the wrong form. Each must be refused with
the right code and no other. A check that lets one through fails the build.

The fixture files have schemas of their own (`schemas/agents_fixtures.yaml`).

## Element test plans

The element test plans in `docs/test-plans/` name cases for each agent. This
branch covers the part of them that needs source files only.

| Case | Covered here | Left for |
|---|---|---|
| The form of contracts, projection specs and templates | the source-file side* | compiler (branch 08) |
| Chain depth as set; a spec above the row cap is refused (ARK-13, BLD-13) | the spec side | the builder |
| The slice question end to end (ART-02, QRY-01) | template, question, expected rows | query API, agent runtime |
| Point-in-time case P1 with a fixed time pair | no: a question here is always `time: latest` | builder, query API |
| Walls, residency, restriction rule on real data | no: the sample world only mimics the wall rule | builder, policy, query API |
| The compiled template with the identity check and provenance | no | compiler (branch 08) |
| Agent image and runtime | no: no `Dockerfile` and no `_runtime/` in this branch | agent runtime |

## What is not verified

- *No template has run through Ontop or against a real build. rdflib is used
  as the SPARQL engine. Ontop supports less of SPARQL than rdflib. The
  sub-query with `GROUP BY` in `holding_totals` and `ABS` in `ORDER BY` are
  the two places to try first.
- *The sample world is written by hand from the demo world. It is not the
  output of the data generators.
- *The limit of 2500 characters for instructions is a choice of this branch.
  The contracts give only the size of the whole prompt of the local model.
- *The scan for SQL and program code looks for common forms. It is a net with
  holes, not a proof. The schemas are the main guard: a specification has no
  free field that a builder runs.

## How to add a check

1. Put the rule in `agentlib.py` as a function that returns findings.
2. Call it from a `test_agents_*.py` module for every real file.
3. Add a bad case to `fixtures/agents/bad_cases.yaml` that the rule must
   find. Name the code it must give.
4. Run the build.
