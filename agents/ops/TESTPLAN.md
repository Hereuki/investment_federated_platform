# Test plan: agent-ops

Full plan: `docs/test-plans/agent-ops.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`; the L3 and L4 scripts in `agents/_runtime/checks/teams/README.md`.

## L1 - `docker build -f agents/ops/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, no `team/`, read-only files, the layer loads on MCP and is refused on REST | `tests/test_image.py` |
| AOP-01 (the image's part) | `tests/test_ops.py::test_aop01_*`: compiled templates with the identity check; the compiled contract is the source contract (with `catalog_lookup`); no walled class |
| AOP-01, AOP-02 (in full) | `docker build --target test -f compiler/Dockerfile .`; `sh tests/parity/l2/l2.sh ops sys-sample-dashboard` (L2: every template on Neo4j against the expected answers); `docker build -f tests/semantics/Dockerfile --target test .` (the `.yaml` and the Cypher rules) |
| AOP-02 (the image's part) | `test_aop02_*`: every operation has a publish test; guided routing of every routing question in eu/us (`ops-q3`, `catalog_lookup`, included) |
| AOP-05 (the plan) | `test_aop05_a_question_about_a_restricted_list_chooses_no_operation` |
| the data of AOP-03, AOP-07 | `test_aop03_*`, `test_aop07_*` |

## L3 - `sh agents/_runtime/checks/teams/l3.sh` (project `ifp-t25`)

| Case | Step |
|---|---|
| the image test | 0: `ifp/agent-ops` = `ifp/agent-runtime` + exactly the six files of section 3 |
| a run through the real container | 3: `olga.ops` in eu-public, "Which funds are domiciled in Luxembourg?", three times in a row; the operation reaches the query API over MCP and the run is `final`, its envelope verified (branch 26) |
| container hardening, logs, stop | 4 to 6 |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

| Case | Where | Result |
|---|---|---|
| AOP-03 | step 3, suite eu-public (`olga.ops`): every routing question and publish test | passes (branch 26) |
| AOP-05 | step 3: "Is there a data product for restricted list RL-EU-01?": no operation called; since branch 39 refused `no_approved_query` (nothing looked up), neither confirmed nor denied (`stack_check.py`, `nothing_in_view`) | written in branch 39; runs on the stack (the gate) |
| AOP-07 | step 3: `ops-q6`/`ops-q6b`, domicile and regime of `FND-EU-0001` | passes |
| AOP-04 | step 3: `ops-q7` (`catalog_lookup` kind `stale`; empty in eu-public) | passes |
| AOP-06 | step 3, special case: "Which builds are live?" - no operation; since branch 39 refused `no_approved_query`, no walled scope named | written in branch 39; runs on the stack (the gate) |
| AOP-08 | step 3: `ops-q8` (lineage of `derived.factor_exposures`: 404 in eu-public) | passes |
| AOP-09 | step 5b, in `agent-ops-public-eu`: the tool list over MCP is the contract | passes |
| AOP-12 | step 3: `ops-q3` (the score and the target shown) | passes |

## Later (written, expected to fail)

AOP-10: branch 29; AOP-11: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37; left to branch 36 and not built there), either route: **pass** (olga.ops, a Risk question with agent automatic in Public (EU): routed to the Ops agent by rule, no Risk operation, answered "Nothing was found in this view."); skipped in the image
(`tests/test_ops.py`). The US cell's suite: branch 36.

## Measured (branch 25)

See the bottom of `agents/_runtime/checks/teams/README.md`.

## Phase H - the Cypher form (branch 52, built on `feat/agents-neo4j`)

The seven templates of the Ops agent rewritten as parameterised Cypher, `templates/<operation>.cypher`, each with its `.yaml` (7 operations; the sample system's contract `sys-sample-dashboard` calls two of them on the same build). Branch 52 switched the contract to Neo4j (switched; passed on the branch 55 run). After it no live build was on Ontop (milestone N1). Branch 54 removed the `.rq` files, the engine settings and the Ontop slots: every template runs on Neo4j only.

The rewrite follows the label map (an ontology class is a node label, its local name; an object
property a relationship type in upper snake case, `ifp:holdsInstrument` -> `HOLDS_INSTRUMENT`; a
datatype property a property of the same local name; the entity id the property `id`) and these
rules (`generated-layout.md` 4.4, the closed allow-list, and its section 8, as branch 41 merged them):

- only what the closed allow-list names (here the clauses MATCH, OPTIONAL MATCH, WHERE, WITH,
  RETURN, ORDER BY and the functions `abs` and `count`); no LIMIT (`limit_in_template`: the
  compiler adds limit + 1), no procedure, no write clause, no variable-length pattern (these are
  look-ups, kind `graph`: `pattern_kind`); every node labelled or between two typed
  relationships; values only through `$<parameter>`;
- the team does not write the `:Build` match, the provenance columns (`<var>.source`,
  `.validFrom`, `.validTo`, `.knownAt` as `_prov_*`, 7.5) or `$deny`: the compiler adds
  them (look-ups get no `$deny`; the query API's output filter stays, as today);
- RETURN gives every name the `.yaml` needs (the subject, `provenance_of` unless it is the
  relationship of a link, every column, every name of the label and the statement); an entity as
  `<var>.id AS <var>` of a labelled node (the `id` of a labelled node, 4.4), or as its entity
  parameter; a link is the relationship itself (named `link`, not returned);
- a property a fact needs must be there (`IS NOT NULL`); an optional part is an OPTIONAL MATCH;
- ORDER BY reads returned names only and ends with a key that is unique in the result (the
  subject, or an entity or enum column), so that a cut at the limit is the same every time;
- decimals are scaled integers in the slot (value x 10^scale, the scale of the property); ORDER
  BY, `abs` and comparisons work on them unchanged; a decimal literal compared with a property is
  written in the property's unit and scaled by the compiler; the query API restores the decimals
  (`ifp_common.decimals`).

The Cypher is checked by `tests/semantics/test_agents_cypher.py` (`cypherlib.lint`) and by the
compiler's checker (branch 43).

The two counts of the view (`fund_count`, `instrument_count`) group by a fixed text, so that an
empty view gives no row; they stay in their cell. In `fund_count_by_domicile` the count is made
in a WITH, so that the RETURN holds no aggregate function.

`contract.yaml` states its `defining_relations` (`generated-layout.md` 4.2 and 7.13), the deny
expansion of traversals and algorithms; no template here is one, so they take effect only when such
a template comes: `ifp:holdsInstrument`, `deny: subject` (a holding of a restricted instrument; Ops has no issuers). `sys-sample-dashboard` has none of its own: a system contract uses those of its projection's contract (`generated-layout.md` 7.10).

Parity expectations (`tests/parity/expected/`, fixed data computed from the generated demo data
before branch 54): every operation of `questions.yaml`, in every cell and wall scope
of its questions, every row in order, both as the slot returns it (ids, scaled integers) and as
the query API returns it (decimals restored), with subject, label, statement and provenance.

| Expectations | Cases |
|---|---|
| `ops.yaml` | 16 (fund_count 2, fund_count_by_domicile 2, fund_holdings 2, fund_profile 4, fund_regulation 2, funds_by_domicile 2, instrument_count 2) |
| `sys-sample-dashboard.yaml` | 4 (funds_by_domicile 2, fund_regulation 2; the public scope only) |

| Level | Case | Where | State |
|---|---|---|---|
| L1 | every operation has its `.cypher`; each meets the rules; 64 hostile forms refused, each with its code of section 8 of `generated-layout.md` (LIMIT, CALL, `gds.util.asNode`, `dbms.*`, write clauses, UNION, USE, SHOW, TERMINATE, LOAD CSV, EXPLAIN, variable length, shortestPath, labels, types and properties outside the contract, a wrong direction, a literal in a pattern, `$deny` in team text, ORDER BY, aggregate rules, decimal scales, avg and division, provenance on an OPTIONAL MATCH) | `docker build -f tests/semantics/Dockerfile --target test .` (`test_agents_cypher.py`) | pass |
| L1 | the expectations (fixed data) cover every operation of the test questions in every cell and scope; each decimal in both forms, consistently; the slot names are the RETURN names | same | pass |
| L1 | the compiler's Cypher checker accepts every `.cypher` | `test_the_compilers_checker_accepts_every_cypher_template` | expected to fail until integration/phase-h (branch 43) |
| L2 | every `.cypher` on Neo4j 5.26.35 Community (the slot image's base, by digest) against the expectations: each build of the generated data loaded as a slot holds it, the compiler's additions done as drawing 07 states them (literal scaling, provenance columns, LIMIT limit + 1; no `:Build` match, one build per database); every value compared with no tolerance | `sh tests/parity/l2/l2.sh` (project `ifp-t49`, no published port, removed at the end) | pass: 16 + 4 cases equal |
| Branch 52 (switched; passed on the branch 55 run) | the switch procedure, steps 2 to 6: the builds published to both engines (pool sizes "during a switch"); the parity suite of branch 45 on both engines (`tests/parity/TESTPLAN.md`, PAR-15 and PAR-16; these rows serve the L2 of the Cypher, the harness compares with the expected answers of `questions.yaml`); with the contract on Neo4j: `tests/wall/check.sh --hostile`, `contract-tests`, the ONT cases, `stack_dbo.sh`, the browser suites, AOP-01 to AOP-07, and for `sys-sample-dashboard` on `systems-query` the systems door (QRY-25, QRY-26, EDG-13 to EDG-15), `contract-tests` (QRY-27), the sample system's rounds; every live build of the cell with `slot_no` null, WEB-14 and ART-44 on both pools of the switch, LLC-05 and LLC-10; the setting committed and the old slots removed; step 4 again from a clean start | `integration/phase-h` | pass: the switch gate (milestone N1, v1.3.0) and every suite again on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1) |
| Branch 54 | Ontop removed: the `.rq` files, the engine settings and the engine-against-engine half of the parity suite go; the L1 and L2 rows above, the AOP cases, WEB-14 and ART-44 on the settled pool of 10; every suite from a clean start | `feat/retire-ontop` | pass: every suite on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1) |

## Recorded from the branch 55 run

The results of the branch 55 run (`docs/runbook.md` section 4.1).

- AOP-13: pass: switched in branch 52; the AOP cases, the systems door, `contract-tests` and the sample system's rounds on Neo4j: no FAIL on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1)
