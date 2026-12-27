# Test plan: agent-research

Full plan: `docs/test-plans/agent-research.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`; the L3 and L4 scripts in `agents/_runtime/checks/teams/README.md`.

## L1 - `docker build -f agents/research/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, no `team/`, the files read-only to the runtime user, the layer loads on MCP and is refused on REST | `tests/test_image.py` |
| ARS-01 (the image's part) | `tests/test_research.py::test_ars01_*`: every operation has a compiled template with the identity check; the compiled contract is the source contract; the tool list is exactly its operations and platform operations; no total; no mandate class |
| ARS-01 (in full) | `docker build --target test -f compiler/Dockerfile .` |
| ARS-02 (the image's part) | `test_ars02_*`: every operation has a publish test with an expectation; guided routing of every routing question (the routing form, platform operations included), in eu/us and public/rl01, gives exactly the operations and parameters of its entries |
| ARS-02 (in full) | `sh tests/parity/research/run_l2.sh <builds folder>` (L2, PAR-10: every look-up on Neo4j against the expected answers); `docker build -f tests/semantics/Dockerfile --target test .` (the `.yaml` and the Cypher rules) |
| ARS-03 to ARS-05 (the data) | `test_ars03_*`, `test_ars04_*`, `test_ars05_*`: the publish tests hold in this agent's scopes; the no-wall entries expect no deal fact and no marker; the deal entry never holds in the public scope; the restricted-list entry expects `DEAL-EU-0001` |

## L3 - `sh agents/_runtime/checks/teams/l3.sh` (project `ifp-t25`)

| Case | Step |
|---|---|
| the image test (`api/agent-runtime.md` 8) | 0: `ifp/agent-research` = `ifp/agent-runtime` + exactly the six files of section 3; same command, user and entry point; `AGENT_IMAGE=research` the one extra variable; no volume declared |
| a run through the real container | 3: `ravi.research` in eu-public, "Who are the peers of Northwind Energy SE?", three times in a row; the operation reaches the query API over MCP, the run is `final` at the gateway, its envelope verified (branch 26: answered; before, 501) |
| container hardening, logs, stop | 4 to 6 |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

| Case | Where | Result |
|---|---|---|
| ARS-03 | step 3, suites eu-public (`ravi.research`) and eu-rl01 (`rita.research`): every routing question and publish test | passes (branch 26) |
| ARS-04 | step 3: `research-q4-public` and `research-q10` in eu-public; no fact or chunk of `DEAL-EU-0001`, no marker, no indicative value of the deal, the answer does not say "restricted" | passes |
| ARS-05 | step 3: `research-q4` in eu-rl01 as `rita.research` | passes |
| ARS-09, ARS-10 | step 5b, in `agent-research-public-eu`: the tool list over MCP is the contract and its platform operations; one operation through the agent's own MCP client and over REST gives the same body | passes |
| ARS-15 | step 3: `research-q9` (glossary term `ifp:Issuer`) | passes |
| ARS-06 | the query API's L3 (`services/query-api/l2/tests/test_platform_mcp.py`) | passes |
| ARS-07 | step 3: `ravi.research`'s contexts lack eu-rl01; forcing it is 403 `not_entitled` | passes |

## Later (written, expected to fail)

ARS-08: `services/oversight-service/checks/stack_check.sh` (L4, written in branch 31, not run yet - integration; skipped in the image); ARS-12, ARS-13: branch 29;
ARS-11, ARS-14: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37) with the real local model on the clean run: **pass**. ARS-11: research-q2 answered with both direct suppliers cited (34.9 s); the suppliers of the suppliers: no approved query reads the reach table and no fact names a second-step supplier, but the 4B model's answer repeats the direct suppliers and does NOT say that the second step cannot be answered (an open point, `docs/design/left-out.md` 6). ARS-14: the two peers from the similarity edges, each cited with its source product (9.5 s). Skipped in the image. The US cell's suites: branch 36.

Branch 39: ARS-11 is answered from a cited fact: the template `issuer_suppliers_of_suppliers` and the routing entry `research-q11` (publish test: exactly one fact, Meridian Power SA supplying Cobalt Semiconductors Inc, 4.0 percent; the planted link of demo-world.md 7.1). `answers_check.py` phase ars11 now checks that the template is called and its one fact cited, and that no direct supplier is named as a second-step supplier: written, run by the gate on the stack with the real model. The counts of the view (plan item B): `issuer_count`, `issuer_count_by_sector`, `instrument_count` with `research-q12` ("How many issuers do you have in the database?"), `research-q13` ("Count all issuers"), `research-q14`, `research-q15`; L1 `test_ars01_*`, `test_ars02_*` (every routing question planned as its entries say): pass (L1, branch 39: 50 passed, 3 skipped, 2 xfailed; 52 s); the semantic tests run every publish test on the sample world and on the generated data (3261 passed). On the stack: "how many issuers do you have in the database ?" answered with 60 (the gate).

## Branch 47: the Cypher rewrites and their parity (phase H, the first switch)

The 12 look-ups are parameterised Cypher (`templates/*.cypher`, the form of `generated-layout.md` 4.4
"The Cypher form"), each with its `.yaml`; branch 54 removed the `.rq` files with Ontop. The team writes no
`:Build` match, no provenance, no LIMIT and no `$deny` (look-ups get none): the compiler adds them (7.5).
Decimals are read as scaled integers; the query API restores them. Integration switched the contract
to Neo4j (integration/phase-h, owner's decision of 2026-12-25).

| Case | Test | Result |
|---|---|---|
| RNC-01 to RNC-12: every look-up has its rewrite; the closed clause list, no LIMIT, no procedure or GDS call, only allowed functions, no variable-length pattern, no `:Build` or provenance, exactly the template's parameters, labels and relationship types from the contract's terms, exactly the names its `.yaml` needs (RNC-06; until branch 54 the properties and columns of its `.rq`), the subject's class, every entity parameter in every row, a unique last ORDER BY key, the aggregate rules, no aggregate in the final RETURN of a non-total, the suppliers' suppliers a look-up with an unfiltered middle node | `tests/test_cypher_templates.py` (the team's lint; the barrier is branch 43's checker) | pass |
| RNP-01 to RNP-03: `tests/parity/research/expected.yaml` holds every expected row of every test question of the 12 look-ups in each of the four builds (eu/us x public/rl01; fixed data, computed from the generated demo data before branch 54; `tests/parity/research/export.py --write-expected` writes the builds and the graph answers again and keeps them), agrees with `questions.yaml`; 60 issuers, 90 instruments | `tests/test_cypher_templates.py` | pass |
| RNP-04 (L2; the team's run of PAR-10 before the harness of branch 45 exists; since integration also on the compiler's own output, `--source compiled`): the Cypher on a real slot equals the expected answer, every value and the order, no tolerance (decimals restored at their scale, the provenance columns `_prov_source`, `_prov_valid_from`, `_prov_valid_to`, `_prov_known_at` included); the `:Build` match holds (another build id answers nothing) | `sh tests/parity/research/run_l2.sh <folder of export.py --out>`, project `ifp-t47` (the image of branch 40; load steps 1 to 4 with `--threads=1`, FastRP into `_fastrp`; the stand-in generator `tests/parity/research/standin.py` in the place of branch 43's) | **pass**: 14 look-up runs in each of eu-public, eu-rl01, us-public, us-rl01, 0 differ (25 Dec 2026, about 9 minutes for five loads) |
| Branch 54 (Ontop removed): RNC-01 (each look-up is its `.cypher` and its `.yaml`, no `.rq` left) and RNC-06 (exactly the names its `.yaml` needs) rewritten; RNP-01 to RNP-04 on the fixed expected answers | `tests/test_cypher_templates.py`; `sh tests/parity/research/run_l2.sh` | pass: every suite on the branch 55 run (2026-12-26 and 27, `docs/runbook.md` 4.1) |

L1 in the image (`docker build -f agents/research/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`):
161 passed, 3 skipped, 2 xfailed (the two of before) on this commit, 25 Dec 2026.

Left for integration (the switch procedure, steps 2 to 6): the builds `eu-public` and `eu-rl01` on both
engines; PAR-10 with the harness of branch 45 on the compiler's own output (`tests/parity/research/expected.yaml` is a
second reference); ARS-01 to ARS-11 on Neo4j; "how many issuers do you have in the database ?" answered
with 60 on the stack; DBS-17 and DBS-18 in their Neo4j form; the switch itself.

## Branch 48: the graph operations (the owner's requirement)

Six approved operations (`contract.yaml`, with three subgraph types under `subgraphs` and the deny
expansion `defining_relations`: a restricted issuer brings its instruments, the ESG assessments of it and
the deal events that target it), with routing entries and fixed expected answers (`research-q16` to `q22`):

| Operation | Kind | What |
|---|---|---|
| `issuer_supplier_reach`, `issuer_customer_reach` | traversal, form `stepwise` (seed `issuer`, frontier column `reached`, `node_cap` 500) | reach of unknown depth along supply links: one row per supply link from the frontier to an issuer not visited yet (`reached`, `via` = the frontier issuer, at level 1 the seed), with the supervisor's `_step`; complete, or stopped at the budget or the node cap with the steps reached |
| `issuer_supply_paths` | algorithm `yens` (`k` 3) on `supply_chain` (natural orientation, `weight: true`) | up to three supply paths of the lowest summed weight (revenue share / 100) from `source` to `target`: `path`, `step` (0 = the source), `node`, `cost` (scale 3, the summed weight so far) |
| `issuer_supply_community` | algorithm `louvain` (`maxLevels` 10, `maxIterations` 10) on `supply_network` (undirected) | every issuer with its `community` (the canonical id, the smallest member id) and `community_size` |
| `issuer_similar_by_neighbours` | algorithm `jaccard` (`k` 10) on `issuer_network` (supply and peer links, undirected) | `node`, `similar`, `score` (scale 3) |
| `issuer_similar_by_embedding` | algorithm `cosine` (`k` 10) on the stored `_fastrp` vectors | `node`, `similar`, `score` (scale 3); marked derived and model-derived; withheld on a build that holds an entity restricted now |

The demo world's supply graph is thick enough: 120 supply links among 58 issuers; the planted chain
(demo-world.md 7.1) is a component of its own, and the generated part reaches 9 steps deep. No supply
link was added; `docs/contracts/demo-world.md` and `data-products/` are unchanged.

| Case | Test | Result |
|---|---|---|
| RNG-01 to RNG-05 (and RNC-02 to RNC-12 on the two traversal steps, in `tests/test_cypher_templates.py`): the contract lists the 18 operations, its subgraph types within the caps and its `defining_relations`; a traversal is stepwise, names only `$_frontier` and `$_visited`, has a node cap and no limit; an algorithm template has no Cypher, the parameters and answer columns of 4.4's table, entity parameters only, scores and costs at scale 3; k at most 3 for paths and 10 for similarity; the instructions name every operation and the marks | `tests/test_graph_operations.py` | pass |
| RNG-06, RNG-07: every graph question's facts are the answers `tests/parity/research/export.py` computes with networkx, independently of Neo4j (reach, paths, the planted community, Jaccard), in all four builds | `tests/test_graph_operations.py` | pass |
| RNG-08: with Cobalt Semiconductors Inc restricted (`ISS-GL-0003`, `INS-GL-0003` sent as `$deny`), reach, paths, communities and neighbour similarity answer without it | `tests/test_graph_operations.py` (the answers) and RNG-10 (on GDS) | pass |
| RNG-10 (L2; the team's run of PAR-17): every graph case on a real slot with GDS equals the networkx answer, with and without the deny case; the seed comes back in the rows of level 1; reach rows cite their supply link; path costs are the summed weights; every community is named by its smallest member id | `tests/parity/research/run_l2.sh`, with the stand-in's Cypher and with the compiler's own output (`--source compiled`, `generated/templates/research`) | see "On integration" below |
| RNG-11 (L2; PAR-08 for the graph operations): two loads of one build give the same answers (the whole Louvain partition and the embedding answers of three issuers) | `tests/parity/research/run_l2.sh` (eu-public loaded twice, `neo4j_check.py same`) | **pass** (import `--threads=1`, FastRP seed 42, concurrency 1) |
| RNG-12 (L2): no deny-list id in any log file of the slot after the runs | `tests/parity/research/run_l2.sh` | pass |

Recorded on GDS 2.13.16 (FastRP 256 dimensions, seed 42, iteration weights 0, 1, 1, one thread, on a
native projection of every label and type; branch 40's settings - if the export plan of branch 43 sets
others these numbers change and `research-q22` keeps only its two peers): `issuer_similar_by_embedding`
for ISS-GL-0001 in the public builds (eu = us) ISS-GL-0002 0.859, ISS-GL-0005 0.821, then ISS-GL-0003
0.181, ISS-GL-0054, ISS-GL-0045, ISS-GL-0041, ISS-GL-0029, ISS-GL-0019, ISS-GL-0060, ISS-GL-0051; in
eu-rl01 ISS-GL-0002 0.854, ISS-GL-0005 0.765; in us-rl01 0.860 and 0.767 (the deal events differ by cell),
then eight others. Louvain on `supply_network`: 9 communities, the same in every build (ISS-GL-0001 and
ISS-GL-0002 alone; ISS-GL-0003 = the planted chain; ISS-GL-0004, -0007, -0009, -0011, -0013, -0015).

L1 in the image (`docker build -f agents/research/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`):
194 passed, 3 skipped, 16 xfailed (25 Dec 2026). The 12 new xfails are the graph operations' compiled templates and publish
tests and the two cases on the compiled contract: expected to fail until integration/phase-h regenerates `generated/`
with the compiler of branch 43.

**On integration (25 Dec 2026, after merging `integration/phase-h`)**. The compiler of branch 43 refused
four points of this agent; fixed in the templates: `instructions.md` cut to 2,071 characters (at most
2,500); the two traversal steps now return the frontier node as `via` (`customer.id AS via`, bound by
`$_frontier`), so the seed comes back in the rows of level 1 (`parameter_mismatch`); one row per supply
link that reaches a new issuer (research-q18: 53 issuers by 62 links); `supply_chain` is weighted
(`weight: true`, Yen needs it), so path costs are summed revenue-share weights (research-q19: 0.000,
0.040, 0.390). The compiler then writes every file. L1 in the image on the regenerated `generated/`:
208 passed, 3 skipped, 2 xfailed. `tests/parity/research/run_l2.sh` with both sources in all four builds and two loads:
the stand-in 0 differ; **the compiler's own output: the 14 look-up runs and 14 of the 16 graph cases
equal, 2 differ in each build**: `issuer_similar_by_neighbours` gives 0.200 for ISS-GL-0001 /
ISS-GL-0003 and 0.250 for ISS-GL-0042 / ISS-GL-0005 instead of 0.333. The compiled neighbour lists
(`[(a)-[:PEER_OF|SUPPLIES_TO]-(x) ... | id(x)]`) keep a neighbour once per relationship, and peer links
are written in both directions, so GDS's Jaccard counts a peer twice. The template's answer (shared
neighbours over the neighbours either has) needs each neighbour once: a compiler fix (the lists made
distinct), expected to fail until then. Embeddings, communities, reach, paths and the deny case are
equal on the compiled text. **Fixed in branch 43 on integration (CMP-65):** the lists keep each neighbour once; `tests/parity/research/run_l2.sh`
with both sources in all four builds: 0 differ, research-q21 gives 0.333 from the compiled text.

Left for integration: the questions on Neo4j at L4 (ravi.research, rita.research) and two loads of a
build (PAR-08, PAR-17); 409 `derived_withheld` for research-q22 after case P5 restricts ISS-GL-0042 (query
API, branch 45); part 7's algorithm loop (`tests/wall/app/algorithms.py`, xfail until `ALG_GATE=1`);
LLC-05 with an algorithm running beside it, the slots and `local-llm` on disjoint CPU sets; the routing
tests of every agent; WEB-30 at L4 (`portal/web/TESTPLAN.md`).

## Measured (branch 25)

See the bottom of `agents/_runtime/checks/teams/README.md` for the runs of the five teams
together.
