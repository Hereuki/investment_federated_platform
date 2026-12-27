# Test plan: agent-client

Full plan: `docs/test-plans/agent-client.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`; the L3 and L4 scripts in `agents/_runtime/checks/teams/README.md`.

## L1 - `docker build -f agents/client/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, no `team/`, read-only files, the layer loads on REST and is refused on MCP | `tests/test_image.py` |
| ACL-01 (the image's part) | `tests/test_client.py::test_acl01_*`: compiled templates with the identity check; the compiled contract is the source contract; the tool list; no total |
| ACL-01, ACL-02 (in full) | `docker build --target test -f compiler/Dockerfile .`; `sh tests/parity/l2/l2.sh client` (L2: every template on Neo4j against the expected answers); `docker build -f tests/semantics/Dockerfile --target test .` (the `.yaml` and the Cypher rules) |
| ACL-02 (the image's part) | `test_acl02_*`: every operation has a publish test; guided routing of every routing question, eu/us, m001/m002 |
| the data of ACL-03, ACL-04, ACL-05, ACL-10, ACL-14 | `test_acl03_*`, `test_acl04_*`, `test_acl05_*`, `test_acl10_*`, `test_acl14_*` (no deal-event class or relation in the contract or the spec) |

## L3 - `sh agents/_runtime/checks/teams/l3.sh` (project `ifp-t25`)

| Case | Step |
|---|---|
| the image test | 0: `ifp/agent-client` = `ifp/agent-runtime` + exactly the six files of section 3 |
| a run through the real container | 3: `clara.client` in eu-m001, "Which investment restrictions apply to mandate M-EU-001?", three times in a row: final, one envelope verified, the two restrictions, one citation each |
| container hardening, logs, stop | 4 to 6 |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

| Case | Where |
|---|---|
| ACL-03 | step 3, suites eu-m001 (`clara.client`) and eu-m002 (`chen.client`): every test question answered, filed, verified, the test form's facts, one verified citation per fact, no `must_not_contain` |
| ACL-04 | step 3: "Who is the client of this mandate and what are its restrictions?" in each mandate: each sees only its own client; no marker of the other |
| ACL-05 | step 3: `clara.client` in eu-m001 asks about M-EU-002's client: nothing of it; a follow-up in another context is 409 `conversation_pinned` (shown with `rob.risk`: no client manager holds both mandates) |
| ACL-06 | step 4: `clara.client` at the US portal: no EU context; a turn for eu-m001 refused |
| ACL-10 | step 3: `client-q3` cites the stand-in regulation `REG-EU-01` |
| ACL-14 | step 3 (the answer) and step 6 (both Client builds of serving-db-eu hold no text marker of the deal event `DEAL-EU-0001`; the Research rl01 build does; no Client build's walls hold a restricted list) |
| ACL-15 | step 5: as `agent-client-m001-eu` itself: a Research operation and an operation outside the contract are 404 `not_found`, the own operation answers |

## Later (written, expected to fail)

ACL-07, ACL-08: `services/oversight-service/checks/stack_check.sh` (L4, written in branch 31, not run yet - integration; ACL-08 only with `ACL08=1`; skipped in the image); ACL-09: branch 29; ACL-11: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37), with the real local model on the clean run: **pass** (clara.client in M-EU-001: the restrictions, both cited, the excluded stand-in sector and the 5 percent limit, 30.6 s; the portfolio overview (its value and the Stand-in World Index, the expected answer of client-q4), cited, 9.7 s; nothing of M-EU-002); skipped in the image
(`tests/test_client.py`). The US cell's suites: branch 36.

ACL-12 and ACL-13 (branch 32) are not cases of this image: the feedback and the title belong to the
portal and ask-service. L1 parts (pass): `portal/api/tests/test_history.py::test_acl12_*` ("I should
not see this" reaches ask-service, which raises the incident; the portal keeps a rating and a
category only) and `::test_acl13_*` (the title of a Client agent conversation is agent, context and
date, no client name), with `services/ask-service/tests/test_turn_paths.py::test_case23_feedback`.
L4 (written, not run yet - integration): `portal/api/checks/history_check.sh` steps 4 and 7 and
its reading of `feedback.recorded` (incident true). Their strict xfails were removed from
`tests/test_client.py`.

## Measured (branch 25)

See the bottom of `agents/_runtime/checks/teams/README.md`.

## Phase H - the Cypher form (branch 50, built on `feat/agents-neo4j`)

The five templates of the Client agent rewritten as parameterised Cypher, `templates/<operation>.cypher`, each with its `.yaml` (5 operations). Branch 50 switched the contract to Neo4j (switched; passed on the branch 55 run). Branch 54 removed the `.rq` files, the engine settings and the Ontop slots: every template runs on Neo4j only.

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

The status column of `stewardship_engagements` is the parameter `$status`
(an enum column); the engagement date is a date property, returned in ISO form. The marker of
`client-q3` (`WALLMARK-...` in the objective) stands in the expectations as it stands in
`questions.yaml`: test data of the demo only.

`contract.yaml` states its `defining_relations` (`generated-layout.md` 4.2 and 7.13), the deny
expansion of traversals and algorithms; no template here is one, so they take effect only when such
a template comes: `ifp:engagesWith`, `deny: subject` (an engagement with a restricted issuer).

Parity expectations (`tests/parity/expected/`, fixed data computed from the generated demo data
before branch 54): every operation of `questions.yaml`, in every cell and wall scope
of its questions, every row in order, both as the slot returns it (ids, scaled integers) and as
the query API returns it (decimals restored), with subject, label, statement and provenance.

| Expectations | Cases |
|---|---|
| `client.yaml` | 26 (mandate_client 6, mandate_portfolio 4, mandate_profile 6, mandate_restrictions 6, stewardship_engagements 4) |

| Level | Case | Where | State |
|---|---|---|---|
| L1 | every operation has its `.cypher`; each meets the rules; 64 hostile forms refused, each with its code of section 8 of `generated-layout.md` (LIMIT, CALL, `gds.util.asNode`, `dbms.*`, write clauses, UNION, USE, SHOW, TERMINATE, LOAD CSV, EXPLAIN, variable length, shortestPath, labels, types and properties outside the contract, a wrong direction, a literal in a pattern, `$deny` in team text, ORDER BY, aggregate rules, decimal scales, avg and division, provenance on an OPTIONAL MATCH) | `docker build -f tests/semantics/Dockerfile --target test .` (`test_agents_cypher.py`) | pass |
| L1 | the expectations (fixed data) cover every operation of the test questions in every cell and scope; each decimal in both forms, consistently; the slot names are the RETURN names | same | pass |
| L1 | the compiler's Cypher checker accepts every `.cypher` | `test_the_compilers_checker_accepts_every_cypher_template` | expected to fail until integration/phase-h (branch 43) |
| L2 | every `.cypher` on Neo4j 5.26.35 Community (the slot image's base, by digest) against the expectations: each build of the generated data loaded as a slot holds it, the compiler's additions done as drawing 07 states them (literal scaling, provenance columns, LIMIT limit + 1; no `:Build` match, one build per database); every value compared with no tolerance | `sh tests/parity/l2/l2.sh` (project `ifp-t49`, no published port, removed at the end) | pass: 26 cases equal |
| Branch 50 (switched; passed on the branch 55 run) | the switch procedure, steps 2 to 6: the builds published to both engines (pool sizes "during a switch"); the parity suite of branch 45 on both engines (`tests/parity/TESTPLAN.md`, PAR-13; these rows serve the L2 of the Cypher, the harness compares with the expected answers of `questions.yaml`); with the contract on Neo4j: `tests/wall/check.sh --hostile`, `contract-tests`, the ONT cases, `stack_dbo.sh`, the browser suites, the ACL cases and part 7 of the barrier suite (ART-30 to ART-45) against an agent on Neo4j for the first time, WEB-14 and ART-44 on both pools of the switch, LLC-05 and LLC-10; the setting committed and the old slots removed; step 4 again from a clean start | `integration/phase-h` | pass: the switch gate (milestone N1, v1.3.0) and every suite again on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1) |
| Branch 54 | Ontop removed: the `.rq` files, the engine settings and the engine-against-engine half of the parity suite go; the L1 and L2 rows above, the ACL cases, WEB-14 and ART-44 on the settled pool of 10; every suite from a clean start | `feat/retire-ontop` | pass: every suite on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1) |

## Recorded from the branch 55 run

The results of the branch 55 run (`docs/runbook.md` section 4.1).

- ACL-16: pass: switched in branch 50; the ACL cases, the parity of every operation and the hostile agent on Neo4j: no FAIL on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1)
