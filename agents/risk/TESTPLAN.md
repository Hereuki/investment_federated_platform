# Test plan: agent-risk

Full plan: `docs/test-plans/agent-risk.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`.

## L1 - `docker build -f agents/risk/Dockerfile --target test .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, the files read-only to the runtime user, the team layer loads | `tests/test_image.py` |
| ARK-01 (the image's part) | `tests/test_risk.py::test_ark01_*`: every operation has a compiled template with the identity check; the compiled contract is the source contract; only `holding_totals` is a total |
| ARK-01 (in full) | `docker build --target test -f compiler/Dockerfile .` |
| ARK-02 (the image's part) | `tests/test_risk.py::test_ark02_*`: every operation has a publish test with an expectation; the slice test expects the demo world's answer; guided routing of every routing question, in eu/us and m001/m002, gives exactly the operation and parameters its test expects |
| ARK-02 (in full) | `sh tests/parity/l2/l2.sh risk` (L2: every template on Neo4j against the expected answers); `docker build -f tests/semantics/Dockerfile --target test .` checks the `.yaml` and the Cypher rules |
| ARK-13 (the spec side) | `tests/test_risk.py::test_ark13_the_spec_side_chain_depths_within_the_platform_cap`; the row cap is the builder's (BLD-13) |

## L3

| Case | Where |
|---|---|
| ARK-03, the answer of record | `sh agents/_runtime/checks/l3.sh` step 3, and `sh agents/_runtime/checks/slice_check.sh` on the running platform: the 8 facts of `factor_exposure_changes`, largest change first, as `risk-slice` expects them (`docs/contracts/demo-world.md`, section 8); the answer's values equal the envelope's |
| ARK-03, the filed answer and its receipt | branch 21 (`test_ark03_*`, expected to fail) |

## L1 parts of the L4 cases (branch 25)

| Case | Test |
|---|---|
| ARK-04 | `test_ark04_every_publish_test_holds_in_a_scope_of_this_agent_and_routes` |
| ARK-05 | `test_ark05_the_two_mandates_expect_different_figures_and_never_the_other_marker` |
| ARK-06 | `test_ark06_the_other_mandate_by_name_is_planned_to_its_portfolio_and_expects_nothing` |
| ARK-07 | `test_ark07_the_other_portfolio_expects_nothing_and_no_total_spans_two_mandates` |
| ARK-10 | `test_ark10_the_slice_question_is_planned_to_factor_exposure_changes` |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh` (branch 25)

| Case | Where |
|---|---|
| ARK-04 | step 3, suites `eu-m001` and `eu-m002` as `rob.risk`: every test question answered, filed, verified, with the test form's facts and one verified citation per fact (the US containers start ready; their suites: branch 36) |
| ARK-05 | step 3: `risk-slice` and `risk-slice-m002` give different figures; neither stream holds the other mandate's marker |
| ARK-06 | step 3: "What are the largest factor exposures of mandate M-EU-002?" in eu-m001 (`risk-q1-other`): answered, the nothing-found sentence, the withheld block is the per-view count only |
| ARK-07 | step 3: the factor exposures of `PRT-EU-M002` in eu-m001: 0 facts; a total over both mandates: no operation gives one, only this mandate's own totals, and no fact of M-EU-002 (since branch 26 the guided plan may add facts of this view that a search found: `semantic_search` answers) |
| ARK-10 | step 3: the slice question with agent `automatic`: routed to `risk`, reason `rule` |

`questions.yaml` (branch 25): `risk-q1-m002-other` and `risk-q3-m002-other` are routing entries
too, and the new `risk-q1-other` (M-EU-002 asked by name in eu-m001): asked in words, the agent
asks its view for the other mandate's portfolio and finds nothing, instead of a
`semantic_search` (which answered 501 before branch 26 and made such a turn `refused`; the
routing entry still wins).

## Later (written, expected to fail)

ARK-08: built in branch 27, L4 in `services/ask-service/checks/build_on_request_check.sh` (placeholder marked "L4 only", not run yet - integration); ARK-09 (answer half), ARK-14: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37) with the real local model: **pass**. ARK-09: a Research question put to the Risk agent calls no operation, shows no Research fact; the model answers that its approved operations cannot answer (31.8 s); the barrier half is ART-31 of `tests/wall/check.sh --hostile`. ARK-14: with the refresh stopped and the live build's publication moved back 8 days (the check's test step, restored after), refused `build_too_stale` with no text or fact; answered again after the restore; ARK-11: branch 29
(`tests/test_risk.py`).

## ARK-12 (branch 28, the llama route)

| Part | Where | State |
|---|---|---|
| L1 | `tests/test_risk.py::test_ark12_the_slice_envelope_fits_the_local_models_short_form`: the slice's 8 facts all fit the local short form (12 per envelope); the guided plan; citations required | passes |
| L4 | `tests/local-model/checks/stack_check.sh` (`stack_llc.py llama`: through ask-service) and `agents/_runtime/checks/slice_check.sh` with `LOCAL_ROUTE=llama`: every citation names a fact of the verified envelope, every figure of the real model's answer is in its facts; `test_ark12_llama_guided_slice_answer_cites_the_envelope_figures` marks it in L1 (expected to fail without a cell) | not run yet - integration |

## Phase H - the Cypher form (branch 49, built on `feat/agents-neo4j`)

The five templates of the Risk agent rewritten as parameterised Cypher, `templates/<operation>.cypher`, each with its `.yaml` (5 operations). Branch 49 switched the contract to Neo4j (switched; passed on the branch 55 run). Branch 54 removed the `.rq` files, the engine settings and the Ontop slots: every template runs on Neo4j only.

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

`holding_totals` is also the aggregate template `xregion-query` runs on the Risk builds:
its expectations name both callers. Its literal 3.0 is in
percent; with `weightPct` at scale 1 the slot compares with 30. Risk carries the most decimals
(exposures at scale 2, weights at scale 1, the value at scale 2): every one is in the expectations
in both forms, and the ORDER BY on `abs` of a decimal is compared row by row.

`contract.yaml` states its `defining_relations` (`generated-layout.md` 4.2 and 7.13), the deny
expansion of traversals and algorithms; no template here is one, so they take effect only when such
a template comes: `ifp:holdsInstrument` and `ifp:issuedBy`, both `deny: subject` (a holding of a restricted instrument, an instrument of a restricted issuer).

Parity expectations (`tests/parity/expected/`, fixed data computed from the generated demo data
before branch 54): every operation of `questions.yaml`, in every cell and wall scope
of its questions, every row in order, both as the slot returns it (ids, scaled integers) and as
the query API returns it (decimals restored), with subject, label, statement and provenance.

| Expectations | Cases |
|---|---|
| `risk.yaml` | 26 (factor_exposure_changes 4, fund_holding_weight 4, holding_totals 4, portfolio_factor_exposures 8, portfolio_overview 6) |

| Level | Case | Where | State |
|---|---|---|---|
| L1 | every operation has its `.cypher`; each meets the rules; 64 hostile forms refused, each with its code of section 8 of `generated-layout.md` (LIMIT, CALL, `gds.util.asNode`, `dbms.*`, write clauses, UNION, USE, SHOW, TERMINATE, LOAD CSV, EXPLAIN, variable length, shortestPath, labels, types and properties outside the contract, a wrong direction, a literal in a pattern, `$deny` in team text, ORDER BY, aggregate rules, decimal scales, avg and division, provenance on an OPTIONAL MATCH) | `docker build -f tests/semantics/Dockerfile --target test .` (`test_agents_cypher.py`) | pass |
| L1 | the expectations (fixed data) cover every operation of the test questions in every cell and scope; each decimal in both forms, consistently; the slot names are the RETURN names | same | pass |
| L1 | the compiler's Cypher checker accepts every `.cypher` | `test_the_compilers_checker_accepts_every_cypher_template` | expected to fail until integration/phase-h (branch 43) |
| L2 | every `.cypher` on Neo4j 5.26.35 Community (the slot image's base, by digest) against the expectations: each build of the generated data loaded as a slot holds it, the compiler's additions done as drawing 07 states them (literal scaling, provenance columns, LIMIT limit + 1; no `:Build` match, one build per database); every value compared with no tolerance | `sh tests/parity/l2/l2.sh` (project `ifp-t49`, no published port, removed at the end) | pass: 26 cases equal |
| Branch 49 (switched; passed on the branch 55 run) | the switch procedure, steps 2 to 6: the builds published to both engines (pool sizes "during a switch"); the parity suite of branch 45 on both engines (`tests/parity/TESTPLAN.md`, PAR-11 and PAR-12; these rows serve the L2 of the Cypher, the harness compares with the expected answers of `questions.yaml`); with the contract on Neo4j: `tests/wall/check.sh --hostile`, `contract-tests`, the ONT cases, `stack_dbo.sh`, the browser suites, the ARK cases, `slice_browser.sh`, parity of every decimal column, of ORDER BY on decimals and of `weight_pct >= 3.0`, `holding_totals` at L2 of `xregion-query` (W1 and W2 stay expected failures), WEB-14 and ART-44 on both pools of the switch, LLC-05 and LLC-10; the setting committed and the old slots removed; step 4 again from a clean start | `integration/phase-h` | pass: the switch gate (milestone N1, v1.3.0) and every suite again on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1) |
| Branch 54 | Ontop removed: the `.rq` files, the engine settings and the engine-against-engine half of the parity suite go; the L1 and L2 rows above, the ARK cases, WEB-14 and ART-44 on the settled pool of 10; every suite from a clean start | `feat/retire-ontop` | pass: every suite on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1) |

## Recorded from the branch 55 run

The results of the branch 55 run (`docs/runbook.md` section 4.1).

- ARK-15: pass: switched in branch 49; the ARK cases, the slice question in the browser and the decimal parity on Neo4j: no FAIL on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1)
