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
`test_systems_*.py`. The helpers are `agentlib.py` (the rules), `cypherlib.py`
(the rules of a Cypher look-up), `sampleworld.py` (a small sample world) and
`generatedworld.py` (the views built from the files the generators write).

The element test plans `docs/test-plans/agent-*.md` name the same command for
the checks of level L1. Their other commands need the compiler, the agent
runtime and the running stack; those come in later branches.

The templates themselves run on Neo4j in the parity L2 (`sh tests/parity/l2/l2.sh`,
`tests/parity/research/run_l2.sh`): every `.cypher` of every test question over the
views built from the generated files, against the expected answers of
`tests/parity/expected/` (fixed data).

## The codes

A check gives findings, each with a code. Fourteen codes are also codes of the
compiler (`docs/contracts/generated-layout.md`, section 8) and mean the same
there:

`unknown_term`, `term_outside_contract`,
`parameter_mismatch`, `subject_class`, `column_type`, `row_cap_too_high`,
`unknown_operation`, `unknown_scope`, `aggregate_rule`, `missing_scale`,
`chain_rule`, `chunk_rule`, `question_rule`, `instructions_rule`.

The other codes are rules of this checker only.

## What is checked

### Files (`test_agents_files.py`)

| Check | Rule from |
|---|---|
| The five agent folders exist. Each has exactly the five files and a `templates/` folder with a `.cypher` and a `.yaml` file per operation (an algorithm template the `.yaml` alone). The parts of the agent image (`Dockerfile`, pages, `team/`, `tests/`) are let be. | layout 4.1 |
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

### Templates (`test_agents_templates.py`, `test_agents_cypher.py`)

| Check | Code |
|---|---|
| The `.yaml` of a template holds no SQL and no program code. | `sql_in_spec`, `code_in_spec` |
| Every entity parameter of a look-up comes back as an entity column of the same name. | - |
| A decimal column of a look-up has a scale: that of the one property it returns, or the one it states. | `missing_scale` |
| Every operation of the contract is a template; the operation names of the demo world exist with exactly that name. | demo world 3 |
| `holding_totals` is the one total that may cross regions: no parameter, no entity, a subject with a label only, no `provenance_of`, exactly its three columns; the counts of a view stay in their cell. | layout 4.4, demo world 8 |
| The slice template `factor_exposure_changes`: one parameter, the exposure as subject, value, value before and change, ordered by the size of the change; it computes nothing. | layout 4.4, demo world 8 |
| The `.cypher` of every look-up meets the rules of `cypherlib.lint` (the closed allow-list of layout 4.4 and the codes of section 8: clauses, functions, procedures, parameters, labels, types and properties of the contract, the names the `.yaml` needs, the entity columns, a unique last ORDER BY key, aggregates, decimals as scaled integers); 64 hostile forms are refused, each with its code. | section 8 codes, `unordered`, `not_checked_here` |
| The parity expectations (`tests/parity/expected/`, fixed data) cover every operation of the test questions in every cell and scope, hold each decimal in both forms consistently, and name the RETURN names of the `.cypher`. | - |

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

### What a sample view holds (`test_agents_answers.py`)

A small sample world holds the planted cases of the demo world
(`fixtures/agents/sample_world.yaml`). For each agent, cell and wall scope it
is turned into the statements a view would show: only the classes, relations
and properties of the projection and the contract, with the edge weights and
the provenance of each record.

| Check |
|---|
| Values are compared by column type: an entity by its id, a decimal as a number, a date-time as a moment, the rest as exact text. |
| A view holds the later version of an exposure only. |
| A view copies only the properties the contract has. The objective of a mandate is in the Client views only. An edge gets the weight of its rule. |
| No sample view holds a marker of another wall or of the other cell. |
| The restricted issuer of the demo world (case P5): every chunk carries the entities it references: its subject, what a placeholder reads, every step of a `refs` path, and what the name net finds. A chunk is removed when any of them is restricted. The chunks the demo world names go; no chunk that stays names the issuer or its share. |

### What a view of the generated data holds (`test_agents_generated.py`)

The generators of `data-products/` write the demo data. `generatedworld.py`
takes the files they really write, keeps the accepted rows, the rows the wall
scope may see and the version in force on the demo date, and builds the same
statements as above.

| Check |
|---|
| A view holds the version of an exposure of the demo date. |
| Case P1: the fund holding has the weight of each time pair of the demo world. |
| No generated view holds a marker of another wall or of the other cell. A view copies only the properties of the contract. |
| Case P5 on the generated data: the chunks of the case are removed; no chunk that stays names the restricted issuer or its share. |
| A question on a series expects the newest generated point up to the demo date. A question on a quality target expects the target of the product. |

Removed in branch 54: the checks that ran the `.rq` of a template with rdflib (the SPARQL rules of the
template table, `sparql_syntax`, `forbidden_sparql`, `reserved_variable`, `compiler_term`, `cross_product`,
`link_untied`, `result_mismatch`, `blank_misplaced`; every publish test and probe run on the sample world and
on the generated data; the bad cases of the groups `templates`, `aggregates`, `narrowed`, `links`) - Ontop
removed (branch 54). The answers of the test questions are checked by the parity L2 on Neo4j against the
expected answers of `tests/parity/expected/`.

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
files with one mistake each: a term outside the contract, a broken chain, a chunk without its path, a wrong question, a file of the wrong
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
| The slice question end to end (ARK-03, ART-02, QRY-01) | template and question; the expected rows run on Neo4j at L2 (parity) | query API, agent runtime |
| Every test question on both wall scopes and both cells (ARK-04) | on Neo4j at L2 over the views built from the generated files (parity) | the running stack |
| The factor exposures of the other mandate's portfolio, and a total over both mandates (ARK-07) | the first half at L2 (parity): the view of one mandate returns no row for the portfolio of the other. No operation totals over two mandates. | the running stack |
| Point-in-time case P1 with a fixed time pair (ARK-08) | the data side: the generated versions give the weight of each time pair. A question here is always `time: latest`. | builder, query API |
| Walls, residency, restriction rule on real data | no: the checks mimic the wall rule and the restriction rule | builder, policy, query API |
| The compiled template with the identity check and provenance | no | compiler (branch 08) |
| Agent image and runtime | no: these checks read the source files only | agent runtime |

## What is not verified

- *The templates run on Neo4j at L2 (parity) over views built in memory from
  the generated files, and on the real slots in the stack checks; this checker
  reads their text only (`cypherlib.lint`), the compiler's checker is the
  barrier.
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
