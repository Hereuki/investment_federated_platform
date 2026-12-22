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
`test_systems_*.py`. The helpers are `agentlib.py` (the rules),
`sampleworld.py` (a small sample world and the running of templates) and
`generatedworld.py` (the views built from the files the generators write).

The element test plans `docs/test-plans/agent-*.md` name the same command for
the checks of level L1. Their other commands need the compiler, the agent
runtime and the running stack; those come in later branches.

To see what the generated data give for each test question:

```
docker build -f tests/semantics/Dockerfile --target base -t semantics-base .
docker run --rm --network none -v "$PWD:/repo:ro" -w /repo semantics-base \
  python tests/semantics/generatedworld.py
```

It prints the rows of every test question in each cell and wall scope, and a
line `DIFFERS` where an expected value is not among them. Name agents after
the file name to print only theirs.

## The codes

A check gives findings, each with a code. Fifteen codes are also codes of the
compiler (`docs/contracts/generated-layout.md`, section 8) and mean the same
there:

`unknown_term`, `term_outside_contract`, `forbidden_sparql`,
`parameter_mismatch`, `subject_class`, `column_type`, `row_cap_too_high`,
`unknown_operation`, `unknown_scope`, `aggregate_rule`, `missing_scale`,
`chain_rule`, `chunk_rule`, `question_rule`, `instructions_rule`.

The other codes are rules of this checker only.

## What is checked

### Files (`test_agents_files.py`)

| Check | Rule from |
|---|---|
| The five agent folders exist. Each has exactly the five files and a `templates/` folder with a `.rq` and a `.yaml` file per operation. The parts of the agent image (`Dockerfile`, pages, `team/`, `tests/`) are let be. | layout 4.1 |
| Every file is ASCII, has LF line ends, one final newline, no tab, no trailing space. Code `hygiene`. | layout 1 |
| No file holds a machine path, an e-mail address (code `private`) or the name of a licensed scheme. | owner decisions |
| A value planted behind a wall or in one cell appears in `questions.yaml` only, and there only among the expected values: the text markers, the planted family names, the names of the six regional funds, and the walled numbers (number markers, factor exposures of both dates, mandate holdings). A number is looked for as a whole. In `projection.yaml` the numbers are looked for in the chunk texts. Code `planted_value`. | demo world 7.3, 7.4 |
| Every YAML file validates against a JSON Schema (`schemas/agents.yaml`); code `schema`. A decimal number is written as text; code `float`. | layout 4.2 to 4.6 |
| `agent.yaml`: at most 8 steps, citations required, language `en`. | agent runtime |
| `instructions.md` is not empty and at most 2,500 characters. Code `instructions_rule`. It names only operations of the contract, and names every template. | layout 4.6 |

### Contracts (`test_agents_contracts.py`)

| Check | Code |
|---|---|
| Every class, relation and property exists in `ontology/`. | `unknown_term` |
| Both ends of every relation are classes of the contract. | `relation_end_outside_contract` |
| Every operation has both template files; every template is listed. | `unknown_operation`, `operation_not_listed` |
| No term and no operation is listed twice; no operation has the name of a platform operation. | `duplicate` |
| Surface, purpose and the operation names are those of the demo world. | `demo_world` |
| The Risk contract has exactly the five operations other contracts print. | - |

### Projection specs (`test_agents_projections.py`)

| Check | Code |
|---|---|
| `row_cap` is at most the platform cap (50000). | `row_cap_too_high` |
| Nodes and edges exist; both ends of an edge are nodes. No node, edge, chain, chunk profile or series kind is listed twice. | `unknown_term`, `edge_end_missing`, `duplicate` |
| Each step of a chain is an edge, and each step starts where the one before ends. The depth of a chain is at least 1, at most its number of steps and at most the platform cap of 4. | `chain_rule`, `not_an_edge` |
| A similar-item edge names a chain that starts at its class. | `derived_edge_mismatch` |
| Scores, chunks and series name nodes and edges of the projection. | `not_a_node`, `not_an_edge` |
| A chunk text names only what exists: `{property}`, `{relation.property}` or `{^relation.property}` (against the direction), over an edge of the projection that starts or ends at the subject. | `chunk_rule` |
| A `refs` path starts at the subject, uses edges of the projection, and its steps connect. | `chunk_rule` |
| A chunk about a holding states the path to its instrument and on to the issuer; a chunk about an instrument, an engagement or a deal event states the path to the issuer; a chunk about a mandate restriction states the path to the sector node it excludes. | `chunk_rule` |
| A weight is read from a number on the relation or on one of its ends. | `weight_source` |
| The projection holds every class and relation of the contract, and the classes and series of the demo world. | `term_outside_projection`, `demo_world` |
| The projection lists no class or relation outside its contract. A chunk text and a weight use only the properties the contract has for a class: a view copies no other. | `term_outside_contract` |
| No SQL, no program code. Extraction by a model is off. | `sql_in_spec`, `code_in_spec` |

### Templates (`test_agents_templates.py`)

| Check | Code |
|---|---|
| The query parses as SPARQL (rdflib). | `sparql_syntax` |
| `SELECT` or `ASK` only; no update; no `SERVICE`; no path with `*`, `+` or `?`; no `SELECT *`, `LIMIT`, `OFFSET`, `FROM` or `GRAPH`. | `forbidden_sparql` |
| A `SELECT` template ends with an `ORDER BY`. Its last key is the subject or an entity column (for a total: a column of the group). | `forbidden_sparql`, - |
| At most one sub-query, and none inside it. No `GROUP BY` and no aggregate function outside a sub-query unless the template is a total. | `forbidden_sparql` |
| Only terms of the contract, the link-node terms and `rdf:type`. No variable in the place of a relation. | `term_outside_contract`, `unknown_term` |
| Where the contract lists the properties of a class, a template reads only those of a subject of that class. | `term_outside_contract` |
| No build-identity term and no provenance term. | `compiler_term` |
| No variable that starts with `_` other than a blank. | `reserved_variable` |
| Every part of the query is tied to the rest by a shared variable. A part on its own would multiply the rows and ignore what was asked. | `cross_product` |
| A link node names its relation and both ends, and the query holds that relation between the same two ends. | `link_untied` |
| The blanks `?_p_<name>` and the declared parameters are the same set. Every entity parameter comes back in every row, as an entity column or as the subject. | `parameter_mismatch` |
| Subject, provenance variable, columns and the names in the statement are selected by the query and not bound inside `OPTIONAL` only. `values` stands on an enum column only, `scale` on a decimal column only. | `result_mismatch` |
| A column has the type of what its variable holds: the type of the property or relation attribute in the ontology, `entity` for an entity, the type of the parameter for a blank (`enum` for an enum parameter), `integer` for a count. | `column_type` |
| A decimal column has a scale: that of the one property it is bound to, or the one it states. | `missing_scale` |
| The query says that the subject is of the declared class: `?subject a <class>`, or the subject is an entity parameter of that class. | `subject_class` |
| A total over groups: a `GROUP BY`; a `group_size` integer column; only `enum` or `boolean` parameters; a subject with a label only; no `provenance_of`; only `integer`, `decimal`, `boolean` and `enum` columns; an enum column states its `values`; the `SELECT` returns exactly the column variables; the label names enum columns only and the statement names columns only. No name ends in `__other_region`. | `aggregate_rule` |
| With a sample value in every blank the query still parses, has no blank left and runs on an empty graph. | `blank_misplaced` |
| The operation names of the demo world exist with exactly that name. | demo world 3 |
| The slice template `factor_exposure_changes`: one parameter, the exposure as subject, value, value before and change, ordered by the size of the change; it computes nothing. | layout 4.4, demo world 8 |

### Test questions (`test_agents_questions.py`)

| Check | Code |
|---|---|
| At least five questions per agent, at least five with an expected answer. | - |
| An id stands once in each cell. No id has a cell suffix. A cell named in `cells` exists. | `question_rule` |
| The operation exists in the contract. | `unknown_operation` |
| Each wall scope has a standing view of this agent. | `unknown_scope` |
| The parameters are those of the operation and their values are valid. Only `{cell}` and `{CELL}` stand in braces. | `parameter_mismatch`, `placeholder` |
| Each expected value names a column of the operation. `contains` names a string column. A total has no `provenance`. | `question_rule` |
| An expected value has its written form: a decimal as text with the scale of its column, an entity as its id, a date as a date. | `value_form` |
| The counts fit: not below the facts listed, not above the limit. | `fact_count` |
| A publish test runs a template, not a platform operation, and expects something: at least one fact or a `fact_count`. | `question_rule` |
| Every question of the demo world is there with its operation, parameters, wall scope, cells, expected values, count and provenance. The entry may say more; it must not say less. | `demo_world` |
| The slice question is there word for word, with its eight rows, and again behind the second mandate. | demo world 8 |
| The routing form of an entry (its id, text, scopes, cells, time, use, operation and parameters) holds no planted value: a question names a walled or resident record by its id. The expected values are not searched. | `planted_value` |
| Every template has a publish test. Every standing view has a publish test in each cell. | - |

### Expected answers on the sample world (`test_agents_answers.py`)

A small sample world holds the planted cases of the demo world
(`fixtures/agents/sample_world.yaml`). For each agent, cell and wall scope it
is turned into the statements a view would show: only the classes, relations
and properties of the projection and the contract, with the edge weights and
the provenance of each record. Then every publish test is run with rdflib and
judged as the builder judges it (`docs/contracts/api/projection-builder.md`,
section 7).

| Check |
|---|
| Every expected fact is met by a row: its values, its `contains` texts and its provenance. The number of rows is the expected count. No forbidden text is in a value, a statement or a label. |
| Values are compared by column type: an entity by its id, a decimal as a number, a date-time as a moment, the rest as exact text. |
| The slice returns the eight exposures with the largest change first, for both mandates, in both cells. The current sizes come largest first. A view holds the later version of an exposure only. |
| `holding_totals` counts 3 and 17 holdings for mandate 1, and 6 and 14 for mandate 2. It leaves the public fund out and names no entity and no record. |
| A view copies only the properties the contract has. The objective of a mandate is in the Client views only. |
| Every template returns a row at least once. |
| No sample view holds a marker of another wall or of the other cell. |
| The restricted issuer of the demo world (case P5): every chunk carries the entities it references: its subject, what a placeholder reads, every step of a `refs` path, and what the name net finds. A chunk is removed when any of them is restricted. The chunks the demo world names go; no chunk that stays names the issuer or its share. |
| The same for facts: every publish test and every sample run is made, the facts the restriction rule removes are taken out, and no other fact names the issuer or its share. A total is never removed. |

### Expected answers on the generated data (`test_agents_generated.py`)

The generators of `data-products/` write the demo data. `generatedworld.py`
takes the files they really write, keeps the accepted rows, the rows the wall
scope may see and the version in force on the demo date, and builds the same
statements as above. So an expected value of a `questions.yaml` and the
generated data cannot drift apart.

| Check |
|---|
| Every publish test of every agent, in each of its cells and wall scopes, is met by the generated data: values, count, provenance, forbidden texts. No result is cut at the limit. |
| Every template returns a row at least once. A changed expected value, count or provenance is found. |
| The slice returns the planted changes in the planted order, for both mandates, in both cells, from the version of the demo date; the other mandate's view returns nothing. |
| Case P1: the fund holding has the weight of each time pair of the demo world. |
| No generated view holds a marker of another wall or of the other cell. A view copies only the properties of the contract. |
| Case P5 on the generated data: the chunks of the case are removed; no chunk and no fact that stays names the restricted issuer or its share; the planted engagement leaves the answer and the others stay. |
| A question on a series expects the newest generated point up to the demo date. A question on a quality target expects the target of the product. |

### The sample system (`test_systems_files.py`)

| Check | Code |
|---|---|
| `systems/sample-dashboard/` holds `registration.yaml` and `contract.yaml`. Both validate against a schema (`schemas/systems.yaml`). | layout 6 |
| The contract names only operations of the Ops contract. | `unknown_operation` |
| Names fit: folder, system, contract, Keycloak client, identity. | `wrong_name` |
| The projection exists and has a standing view behind no wall. | `unknown_projection`, `unknown_scope` |
| Both files are exactly those of the demo world. | demo world 5 |
| No file of a system holds a planted value. | `planted_value` |

### The checks themselves (`test_agents_fixtures.py`)

`fixtures/agents/bad_cases.yaml` holds more than a hundred and fifty source
files with one mistake each: a forbidden query, a term outside the contract, a
broken chain, a chunk without its path, a wrong question, a file of the wrong
form. Each must be refused with the right code and no other. A check that
lets one through fails the build.

Some cases are marked `good`. Each is the right twin of the case before it,
and must pass. So the check sees the mistake and nothing else.

`fixtures/agents/demo_world.yaml` repeats what the contracts fix, because the
test image holds no `docs/` folder: the expected values of every question of
the demo world, the planted values, the planted changes of the slice, the
paths a chunk must state, and the restricted entities of case P5. When a
contract changes, change that file with it.

The fixture files have schemas of their own (`schemas/agents_fixtures.yaml`).

## Element test plans

The element test plans in `docs/test-plans/` name cases for each agent. This
folder covers the part of them that needs source files and generated data
only.

| Case | Covered here | Left for |
|---|---|---|
| The form of contracts, projection specs and templates (ARK-01 and its twins) | the source-file side* | compiler (branch 08) |
| Chain depth as set; a spec above the row cap is refused (ARK-13, BLD-13) | the spec side | the builder |
| The slice question end to end (ARK-03, ART-02, QRY-01) | template, question, expected rows on the generated data | query API, agent runtime |
| Every test question on both wall scopes and both cells (ARK-04) | on views built in memory from the generated files | the running stack |
| The factor exposures of the other mandate's portfolio, and a total over both mandates (ARK-07) | the first half: the view of one mandate returns no row for the portfolio of the other. No operation totals over two mandates. | the running stack |
| Point-in-time case P1 with a fixed time pair (ARK-08) | the data side: the generated versions give the weight of each time pair. A question here is always `time: latest`. | builder, query API |
| Walls, residency, restriction rule on real data | no: the checks mimic the wall rule and the restriction rule | builder, policy, query API |
| The compiled template with the identity check and provenance | no | compiler (branch 08) |
| Agent image and runtime | no: these checks read the source files only | agent runtime |

## What is not verified

- *No template has run through Ontop or against a real build. rdflib is used
  as the SPARQL engine. Ontop supports less of SPARQL than rdflib. No template
  uses `SERVICE`, a property path, `VALUES`, `MINUS`, `EXISTS`, a sub-query,
  or a text or date function. The places to try first on a real slot:
  1. `holding_totals`: a `GROUP BY` on a variable made by `BIND (IF ...)`,
     with two counts.
  2. `ORDER BY DESC(ABS(...))` in `factor_exposure_changes`,
     `portfolio_factor_exposures` and `issuer_macro_sensitivities`.
  3. `ORDER BY` on an entity address, in most templates.
  4. The link-node pattern (`?link a ifp:Link ; ifp:linkRelation ...`) in six
     templates. It needs the record terms and the attribute terms on link
     nodes.
  5. `OPTIONAL` on a subject that is a filled blank (`issuer_profile`,
     `instrument_listing`, `fund_profile`).
- *The type check of a column reads the patterns of the query. It does not
  see a column that only an expression fills, other than a fixed text
  (`weight_band` of `holding_totals`, which the enum values close).
- *The views of the generated data are built in memory by the checker: the
  row pipeline of ingestion in plain Python, the wall rule, the version
  choice, the copy rule. This is not ingestion, not the builder and not the
  query API. The same questions run on the real builds in a later branch.
- *The name net and the restriction rule are written again in
  `sampleworld.py`. A text that names an entity by a word that is not its
  name is not found, as the contract says.
- *The scan for SQL and program code looks for common forms. It is a net with
  holes, not a proof. The schemas are the main guard: a specification has no
  free field that a builder runs.

## How to add a check

1. Put the rule in `agentlib.py` as a function that returns findings.
2. Call it from a `test_agents_*.py` module for every real file.
3. Add a bad case to `fixtures/agents/bad_cases.yaml` that the rule must
   find. Name the code it must give. Where a small change makes the case
   right, add that twin as a `good` case.
4. Run the build.
