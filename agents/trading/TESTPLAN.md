# Test plan: agent-trading

Full plan: `docs/test-plans/agent-trading.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`; the L3 and L4 scripts in `agents/_runtime/checks/teams/README.md`.

## L1 - `docker build -f agents/trading/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, no `team/`, read-only files, the layer loads on REST and is refused on MCP | `tests/test_image.py` |
| ATR-01 (the image's part) | `tests/test_trading.py::test_atr01_*`: compiled templates with the identity check; the compiled contract is the source contract (with `series_at` and `latest_value`); no mandate property but its name |
| ATR-01, ATR-02 (in full) | `docker build --target test -f compiler/Dockerfile .`; `sh tests/parity/l2/l2.sh trading` (L2: every template on Neo4j against the expected answers); `docker build -f tests/semantics/Dockerfile --target test .` (the `.yaml` and the Cypher rules) |
| ATR-02 (the image's part) | `test_atr02_*`: every operation has a publish test; guided routing of every routing question in eu/us (the two platform-operation entries included); every entry is for m001 |
| the data of ATR-03, ATR-11 | `test_atr03_*`, `test_atr11_*` |

## L3 - `sh agents/_runtime/checks/teams/l3.sh` (project `ifp-t25`)

| Case | Step |
|---|---|
| the image test | 0: `ifp/agent-trading` = `ifp/agent-runtime` + exactly the six files of section 3 |
| a run through the real container | 3: `tom.trader` in eu-m001, "What is the M-EU-001 position in Northwind Energy SE?", three times in a row: final, one envelope verified, the planted holding of `trading-q1` |
| container hardening, logs, stop | 4 to 6 |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

| Case | Where |
|---|---|
| ATR-03 | step 3, suite eu-m001 (`tom.trader`): every test question answered, filed, verified with the test form's facts; `series_at` of `trading-q2b` answers since branch 26; `latest_value` of `trading-q3` answers since branch 30 (to verify at integration) |
| ATR-11 | step 3: `trading-q2` cites the venue `VEN-XSTA` from reference data |

## Later (written, expected to fail)

ATR-04 to ATR-08: built in branches 26 and 30; L4 on the platform in
`services/tick-ingest/checks/stack_check.sh` (steps 3 to 7; they pass on the full stack, integration of phase D; ATR-05's "price from series_at" half is an expected failure on the stub route, see `services/tick-ingest/TESTPLAN.md`). The
placeholders in `tests/test_trading.py` stay marked (strict xfail "L4 only (integration)"): they cannot
run inside the image build. ATR-13: the build's tick slice, projection-builder's L2. ATR-12: branch 29; ATR-09, ATR-10: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37; left to branch 36 and not built there), either route: **pass** (tom.trader is not offered eu-m002; in eu-m002 the Trading agent is not proposed to rob.risk and, asked by name, refused `policy_denied`; no demo trader lacks M-EU-001 or holds M-EU-002 only, so the rule is shown on the mandate the person lacks).
The US cell's suite: branch 36 (EU-only scope).

## Measured (branch 25)

See the bottom of `agents/_runtime/checks/teams/README.md`.

Branch 39: ATR-05 with "Build one": the routing entry `trading-q3-fixed` (`time: fixed`) plans the latest-price question in a view for an earlier date to `series_at` (the close of that date). L1 `test_atr05_the_latest_price_question_in_a_view_for_an_earlier_date_reads_the_close` and `test_atr02_*` (time-aware): pass (L1, branch 39: 27 passed, 2 skipped, 7 xfailed; 103 s). On the stack: `services/tick-ingest/checks/stack_check.sh` with `ONLY_ATR05_BUILD=1`, now a check (it was an expected failure): run by the gate.

## Phase H - the Cypher form (branch 51, built on `feat/agents-neo4j`)

The four templates of the Trading agent rewritten as parameterised Cypher, `templates/<operation>.cypher`, each with its `.yaml` (4 operations; `latest_value` and `series_at` do not use the slot and stay as they are). Branch 51 switched the contract to Neo4j (switched; passed on the branch 55 run). `latest_value` and `series_at` use no slot and are unchanged; ATR-05 with "Build one" puts the earlier build on a Neo4j spare. Branch 54 removed the `.rq` files, the engine settings and the Ontop slots: every template runs on Neo4j only.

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

`instrument_listing` reads the listing as a relationship with its provenance (`provenance_of:
link`).

`contract.yaml` states its `defining_relations` (`generated-layout.md` 4.2 and 7.13), the deny
expansion of traversals and algorithms; no template here is one, so they take effect only when such
a template comes: `ifp:holdsInstrument` and `ifp:issuedBy`, both `deny: subject` (a holding of a restricted instrument, an instrument of a restricted issuer).

Parity expectations (`tests/parity/expected/`, fixed data computed from the generated demo data
before branch 54): every operation of `questions.yaml`, in every cell and wall scope
of its questions, every row in order, both as the slot returns it (ids, scaled integers) and as
the query API returns it (decimals restored), with subject, label, statement and provenance.

| Expectations | Cases |
|---|---|
| `trading.yaml` | 12 (instrument_issuer 2, instrument_listing 2, portfolio_position 6, portfolio_positions 2) |

| Level | Case | Where | State |
|---|---|---|---|
| L1 | every operation has its `.cypher`; each meets the rules; 64 hostile forms refused, each with its code of section 8 of `generated-layout.md` (LIMIT, CALL, `gds.util.asNode`, `dbms.*`, write clauses, UNION, USE, SHOW, TERMINATE, LOAD CSV, EXPLAIN, variable length, shortestPath, labels, types and properties outside the contract, a wrong direction, a literal in a pattern, `$deny` in team text, ORDER BY, aggregate rules, decimal scales, avg and division, provenance on an OPTIONAL MATCH) | `docker build -f tests/semantics/Dockerfile --target test .` (`test_agents_cypher.py`) | pass |
| L1 | the expectations (fixed data) cover every operation of the test questions in every cell and scope; each decimal in both forms, consistently; the slot names are the RETURN names | same | pass |
| L1 | the compiler's Cypher checker accepts every `.cypher` | `test_the_compilers_checker_accepts_every_cypher_template` | expected to fail until integration/phase-h (branch 43) |
| L2 | every `.cypher` on Neo4j 5.26.35 Community (the slot image's base, by digest) against the expectations: each build of the generated data loaded as a slot holds it, the compiler's additions done as drawing 07 states them (literal scaling, provenance columns, LIMIT limit + 1; no `:Build` match, one build per database); every value compared with no tolerance | `sh tests/parity/l2/l2.sh` (project `ifp-t49`, no published port, removed at the end) | pass: 12 cases equal |
| Branch 51 (switched; passed on the branch 55 run) | the switch procedure, steps 2 to 6: the builds published to both engines (pool sizes "during a switch"); the parity suite of branch 45 on both engines (`tests/parity/TESTPLAN.md`, PAR-14; these rows serve the L2 of the Cypher, the harness compares with the expected answers of `questions.yaml`); with the contract on Neo4j: `tests/wall/check.sh --hostile`, `contract-tests`, the ONT cases, `stack_dbo.sh`, the browser suites, ATR-01 to ATR-08 (ATR-05 with "Build one" puts the earlier build on a Neo4j spare), WEB-14 and ART-44 on both pools of the switch, LLC-05 and LLC-10; the setting committed and the old slots removed; step 4 again from a clean start | `integration/phase-h` | pass: the switch gate (milestone N1, v1.3.0) and every suite again on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1) |
| Branch 54 | Ontop removed: the `.rq` files, the engine settings and the engine-against-engine half of the parity suite go; the L1 and L2 rows above, the ATR cases, WEB-14 and ART-44 on the settled pool of 10; every suite from a clean start | `feat/retire-ontop` | pass: every suite on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1) |

## Recorded from the branch 55 run

The results of the branch 55 run (`docs/runbook.md` section 4.1).

- ATR-14: pass: switched in branch 51; the ATR cases and the parity of every operation on Neo4j: no FAIL on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1)
