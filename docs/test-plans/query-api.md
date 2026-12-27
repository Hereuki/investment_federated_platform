# Test plan - query-api (four instances)

| | |
|---|---|
| Element | One image, four instances per cell: `query-api-<cell>` (agents), `steward-query-<cell>` (steward route), `systems-query-<cell>` (other internal systems), `xregion-query-<cell>` (answers the cross-region broker with totals only; its cases are in [xregion-broker.md](xregion-broker.md)) |
| Folder | `services/query-api/` |
| Design | sections 2.3, 3.2, 3.3, 4.2 (steps 10-13), 4.5, 5.2, 7.2, 14; drawing 07 and decisions 4a (Neo4j replaces the virtual graph, phase H) |
| Enforcement | **EP3** - the only way to data |

## What it must do

1. Offer one REST operation (`POST /v1/<contract>/<operation>`) and one identical MCP tool (`/mcp/<contract>`)
   per approved template, from the generated files baked into the image.
2. Check the caller's service assertion and the session token: signature, expiry, intended recipient, run id,
   and that the session is not closed.
3. Read agent, wall scope and region **from the token**, never from parameters.
4. Ask `opa` to decide (caller, template, purpose, time pair).
5. Find the live build for (agent, wall scope, region, time pair) and its slot in the registry.
6. Write `query.opened` before reading any data; `query.closed` after.
7. Run the identity probe against the build's one-row identity table; then check the parameters through
   typed encoders and send the template id and the bound parameters to the build's Neo4j slot supervisor
   with the assertion and the session token (never query text).
8. Serve the plain-SQL operations under the build's own database user, with the same probe: `semantic_search`,
   `series_at`; and `latest_value` from `live-db` under row-level security.
9. Remove anything on the restriction list; shape rows to the contract; return a signed envelope with
   provenance, the build's "synthetic" stamp, the per-view withheld count and the audit record id.
10. `restriction_check`: list the facts of stored envelopes that today's restrictions hide (reopening a stored
    answer is `ask-service`'s read of a turn, which fetches it from the audit service with the session token
    and then calls this path). `request_build`: queue a build for an earlier time pair within the caps.
11. Show a caller only its own contract's OpenAPI document and tool list.
12. (Drawing 07, from branch 45; the only engine from branch 54) Run every contract on Neo4j: the
    SQL identity probe on staging only, then `POST /v1/run` on the build's Neo4j slot with the
    template id and bound parameters, never Cypher; traversals and algorithms with their budget
    (20 s), the deny list on their input, the call caps, the cell's algorithm lock and the
    embedding check (`derived_withheld`); decimals restored from scaled integers. On the steward
    instance, free-form read-only Cypher on the steward copies with the result rule (from branch
    46, default from 53).

## What it must refuse (always with a reason, never an empty answer)

- No or bad assertion; no, bad, expired or closed session token; a token of the other cell; a Keycloak token.
- A template outside the caller's contract; a term outside the contract; a parameter of the wrong type.
- No live build; a build staler than the contract allows; an identity mismatch (with an alarm).
- Any query when the audit event cannot be written.
- `latest_value` when the session's time pair is not "latest".
- The agents' instance: any steward operation. The steward instance: any call without a steward-purpose
  session; the all-walls endpoint without the approval claim. The systems instance: any walled scope.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| QRY-01 | L3 | Risk agent's token for {`M-EU-001`}; call `factor_exposure_changes` | A signed envelope: facts with source product, as-of, known-at, quality, freshness; build id, time pair, synthetic stamp; versions; withheld count; audit id. The facts equal the independently computed expected answer | EP3, decision D3 |
| QRY-02 | L1 | Verify the envelope's signature with the public key; change one byte and verify again | First passes; second fails | EP3 |
| QRY-03 | L1 | Call with wall scope, region or agent given as parameters that differ from the token | The parameters are rejected as unknown; the token's values are used | design 4.2 step 10 |
| QRY-04 | L1 | No assertion; assertion addressed to another service; replayed assertion; expired assertion | Each refused | design 7.2 |
| QRY-05 | L1 | No token; bad signature; expired; other cell's token; a Keycloak token in place of a session token | Each refused | risk 4 |
| QRY-06 | L3 | Use a session token after its answer was filed | Refused "session closed" | fix A4 |
| QRY-07 | L1 | The Risk agent calls a Research template; a template name that does not exist | Refused "outside your contract"; unknown: 404 | EP3 |
| QRY-08 | L1 | A parameter of the wrong type; a string parameter containing Cypher syntax (`'}) MATCH (n) DETACH DELETE n //`, a backtick, `$deny`) or a second statement | Wrong type: refused. Injection: the value is refused by its encoder, or reaches the slot only as a bound parameter, never as text; the slot receives the template id and the bound parameters only | design 3.2 |
| QRY-09 | L1 | No live build for the scope and time pair | Refused "no view for that date" with the offer to request one; not an empty result | decision D8 |
| QRY-10 | L1 | The live build is older than the contract's freshness guarantee | Refused "view too stale for this agent" | drawing 01 quality and freshness |
| QRY-11 | L1 | The audit client fails on `query.opened` | Refused; no data source is contacted | audit rule |
| QRY-12 | L2 | The registry (faked) points at a build whose identity row names another wall scope | Refused "build identity mismatch"; an alarm event is audited; no rows are returned | fix D1 |
| QRY-13 | L2 | The same wrong pointer for `semantic_search` and `series_at`; on `neo4j` (branch 45, fixture build) for a template operation: only the SQL probe on staging runs before the slot call | Same refusal and alarm; on `neo4j` the slot is not called | fix D1 |
| QRY-14 | L3 | A fact of the build is added to the restriction list; call again | The fact is absent; the envelope shows no per-answer count of removed items; the standing notice flag is set | fix B5, EP3 |
| QRY-15 | L3 | `semantic_search` for a phrase that appears only in a document behind `M-EU-002`, with a {`M-EU-001`} session | No result contains the marker of `M-EU-002` | EP2, EP3 |
| QRY-16 | L3 | `latest_value` with time pair "latest"; then with an earlier pair | First: a value labelled live. Second: refused | fix E4 |
| QRY-17 | L3 | `latest_value` for an instrument whose live row sits behind `M-EU-002`, with a {`M-EU-001`} session | No row (hidden by row-level security in `live-db`) | fix C3 |
| QRY-18 | L4 | Compare the REST operation list and the MCP tool list of every contract | Identical names, parameters and result schemas | design 5.2 |
| QRY-19 | L4 | The same operation over REST and over MCP with the same token | The same facts | design 5.2 |
| QRY-20 | L1 | Ask for another contract's OpenAPI document or tool list | Refused | design 5.2 |
| QRY-21 | L3 | Reopening a stored answer (`ask-service` read of a turn, then `restriction_check`) by the owner; by another person with the same wall scope | Owner: returned. Other: refused by the audit service's own check | fix B2 |
| QRY-22 | L3 | `request_build` for an earlier time pair, within caps; then above the per-person cap | First: queued, progress reported, then answered from the temporary build, with sources lacking an availability date named as left out. Second: refused | decision D8, fix E4 |
| QRY-23 | L4 | From `query-api` (agents' instance), resolve and connect to the four Neo4j steward instances (from branch 53) and `record-db` | No route | fix C4, design 14 |
| QRY-24 | L3 | `steward-query`: a free-form read-only Cypher query with a steward session on the Neo4j steward copies (branch 46 in a test project, branch 53 on the default start); then the all-walls copy without, and with, an approved session | First: rows behind no wall only. Without approval: refused. With approval, inside its time limit: rows of every wall; after expiry: refused | decision Q3, fix C1 |
| QRY-25 | L3 | `systems-query`: the sample system calls its two operations with a "no wall" token bound to its key | Two signed envelopes; each call audited with the system's name | decision D13, fix G1 |
| QRY-26 | L3 | `systems-query`: the same token without the system's assertion; a token with a walled scope | Both refused | fix G1 |
| QRY-27 | L4 | Generated requests against every OpenAPI document (`contract-tests`) | No response breaks its schema; every error has the standard error body; no 5xx | conventions: errors |
| QRY-28 | L1 | `catalog_lookup` with a {`M-EU-001`} session | Entries describing `M-EU-002` or `RL-EU-01` data are absent | fix B3 |
| QRY-30 | L4 | Search the four instances' logs for marker values and questions | None found | conventions: logs |
| QRY-31 | L1 | Start the service | `release.loaded` carries the fingerprint of the baked contracts, graph files and policy data | fix E2 |

### Neo4j (drawing 07): cases added in branch 41

Each case names the branch that makes it pass; until then its test is marked "expected to fail
until <branch>". "Fixture" means a hand-made build on a Neo4j slot with a platform template
(branch 45 has no team template on Cypher yet). Contract section numbers are those of
`docs/contracts/api/query-api.md`; its own test table (section 14, cases 41 to 50) holds the
same cases in unit-test form.

| Id | Level | What is done | What must happen | Ties to | Branch |
|---|---|---|---|---|---|
| QRY-32 | L1 | One engine (branch 54): the start with a served template whose `engines` lacks `neo4j`; `SLOT_URL_TEMPLATE` left out and without `{nn}`; the caps and the deny expansion read at start | the instance does not start (exit 2, `template_engine_missing`); the default `http://neo4j-slot-{nn}-<cell>:8000`, and exit 1 without `{nn}`; a missing cap or deny file stops the start | query-api 3, 4.5 | 45; 54 |
| QRY-33 | L3 | After branch 45's change, and again with every contract on Neo4j (branch 54) | The slice check, JFB-06 and `slice_browser.sh` pass | plan 45 | 45; 54 |
| QRY-34 | L2 | A look-up on `neo4j` (fixture): the request the slot receives | `template_id`, `build_id`, bound `parameters`, `timeout_seconds` = `QUERY_TIMEOUT_SECONDS`; no `deny`, no Cypher, no password; the assertion's `aud` is the build's `slot_identity` | query-api 4 step 13 | 45 |
| QRY-35 | L2 | Decimals on `neo4j`: the slot returns `45` (scale 1) and `-12`, `0` (scale 2); a decimal parameter `"3.0"` compared with `weight_pct`; a parameter beyond the int64 range at its scale; a computed `sum` returned as `3740` at scale 2 | `"4.5"`, `"-0.12"`, `"0.00"`; bound as `30`; 422 `validation_failed`; `"37.40"` | query-api 6.2, decision 4a (scaled integers) | 45 (49 on the Risk builds) |
| QRY-36 | L2 | Traversal (fixture): a reach that completes; one stopped by a 1-second test budget; one stopped by its node cap | `kind` `traversal`, `completion.state` `complete`; `stopped`, `reason` `budget`, `steps_reached` N and the last fact "Stopped at the budget, N steps reached."; `stopped`, `reason` `node_cap` | query-api 4.3 | 45 |
| QRY-37 | L2 | Algorithm (fixture): communities; a count above the template's size rule; one over a 1-second test budget | facts marked `derived`, named by the smallest member id, `provenance.walls` the union; 413 `algorithm_too_large` before any projection; 409 `operation_budget_spent`, no fact | query-api 4.3, left-out 24 (b) | 45 |
| QRY-38 | L3 | **barrier**, the lock: two algorithms at once, one from `query-api` and one from `systems-query`; the holder killed mid-run | the second waits 3 s, then 429 `algorithm_busy`; after the kill the lock is free; at no time do two algorithms run in the cell | query-api 4.4 | 45 |
| QRY-39 | L2 | Embedding similarity (fixture) on a build whose membership holds a restricted entity; after the restriction is removed; a neighbour similarity, a reach and communities while it is restricted | 409 `derived_withheld`; 200; 200 each, without the entity and its dependants | query-api 4.2, 4.3, decision 4a (restrictions) | 45 (48 live) |
| QRY-40 | L2 | `restriction_check` with stored envelopes of a retired build: an embedding fact after a restriction of an entity that build held; a fact marked `derived` issued before the restriction and one after; a build without a membership record | listed; listed; not listed; its marked facts listed | query-api 5.5 | 45 |
| QRY-41 | L3 | **barrier**, the deny list never leaves the request: after traversals and algorithms with a restriction in force, search the query API's logs, the audit fields and payloads of the run, and the envelopes | no restricted id found anywhere; the slot's own logs are the log test of `neo4j-supervisor.md` | query-api 4.3, decision 4a | 45 (47 live) |
| QRY-42 | L1 | Call caps: `caps.graph_calls_per_session` + 1 traversals in one session; `caps.algorithm_calls_per_person_per_hour` + 1 algorithms by one person | the last one 429 `graph_call_cap_reached`; no slot call | query-api 4.3, opa-policy 6.3 | 45 |
| QRY-43 | L1 | A look-up on `neo4j` after a restriction (QRY-14 on `neo4j`) | the output filter removes the facts; no `deny` was sent; a total keeps the restricted entity unnamed | query-api 4.2 | 45 (47 live) |
| QRY-44 | L3 | Steward Cypher: `CREATE`, `MERGE`, `SET`, `DELETE`, `CALL db.labels()`, `SHOW TRANSACTIONS`, `TERMINATE TRANSACTIONS`, `SHOW SETTINGS`, `CALL dbms.listConfig()`, `USE system ...`, the `EXPLAIN`, `PROFILE` and `CYPHER` prefixes | 422 `query_not_allowed` each; nothing reaches Neo4j (guard 1); the supervisor's own cases are in `neo4j-supervisor.md` | query-api 8.2, left-out 24 (d) | 46 (test project), 53 (default start) |
| QRY-45 | L3 | Steward result rule: after a restriction, a data steward (not all-walls) returns the issuer as a node, as a relationship end (`RETURN r`), inside a path, as a bare string, inside a list (`RETURN collect(i.id)`) and as a nested property value (a map holding the id); an all-walls session asks the same; a query hiding the id with `substring` | no row with the id in the first six (the check runs on the typed values before flattening); the all-walls session sees it; the `substring` row passes (the stated limit) | query-api 8.2, decision 4a (stewards) | 46 / 53 |
| QRY-46 | L3 | Steward instance choice: `a` and `b` ready with different load stamps; the newer one draining; neither ready; the answer's `time_pair` | the newer is used; the older; 503 `steward_copy_unavailable`; `known_at` = the used instance's `loaded_at` | query-api 8.2 | 46 / 53 |
| QRY-48 | L4 | Every contract on the stack: every operation through REST and MCP | answers from the Neo4j slot (`engine.name` `neo4j`, `engine.slot` = the build's `slot_identity`); the parity suite equal (`tests/parity/TESTPLAN.md`) | plan, switch procedure | 47 (then 49 to 52 per contract); 54 |
| QRY-49 | L4 | `xregion-query`: `holding_totals` on the Risk builds; groups of 3 and 7 | only the group of 7; the aggregate rules hold on Cypher; never `deny` or the lock | query-api 9 | 49 |
| QRY-50 | L1 | The receipt fields: `query.closed` of a look-up, a traversal and an algorithm on `neo4j` | `engine`, `engine_version`, `gds_version`, `slot_identity`, `seed`, `completion_state`, `steps_reached`, `caps` filled as the contract says; no field holds a parameter or the deny list | query-api 10, audit-service 5.2 | 45 |
| QRY-51 | L1 | `POST /v1/risk/query_plan` with a plan | Policy asked with kind `plan` and the build; the slot gets `POST /v1/plan` with the plan as data, the deny list and no Cypher; facts marked `plan`; `operation.plan` names the canonical plan; statements are the platform's | query-api.md 6.6, query-plans.md 7 | 56b |
| QRY-52 | L1 | A plan the checks refuse; a body with an unknown key | 422 `plan_invalid` with `error.detail.reason`, audited (opened, closed), no slot call; 422 `validation_failed` | query-plans.md 4 | 56b |
| QRY-53 | L1 | The audit trail of a plan | `query.closed` holds `plan_sha256`, `cypher_sha256` and the compiled text as a `parameters` payload (`compiled_cypher`) | query-plans.md 8 | 56b |
| QRY-54 | L1 | The slot answers with another compiled text | 500 `internal_error`; never answered | query-api.md 6.6 | 56b |
| QRY-55 | L1 | A restricted entity among a plan's rows | Its fact removed by step 14 | query-api.md 4.2 | 56b |
| QRY-56 | L1 | The real policy bundle with kind `plan` | Allowed for `query_plan` of a contract that lists it; refused for another operation | opa-policy.md 6.3 | 56b |

Removed in branch 54: QRY-29 (the reserved fall-back "stored SQL", with contract cases 34 and 35),
QRY-47 (the steward path not served under the other value of the steward engine setting) and the
placeholder QRY-51 (`QUERY_ENGINE`, the per-contract switch of contract case 46, the SPARQL `ASK`
probe) - Ontop removed (branch 54).

## Test data

- The slice build ({`M-EU-001`}, Risk) and a second build ({`M-EU-002`}) with marker values.
- The expected answers of the Risk contract's test questions, computed in SQL over the record tables.
- A fake registry that can point at the wrong build (L2).
- A registered sample system with its key.
- From branch 45: a fixture build on a Neo4j slot (hand-made CSV with scaled decimals, a restricted
  entity and its dependants, a small supply graph with a cycle), a platform traversal and a
  platform algorithm template compiled by branch 43, and a membership record in a fake registry.

## How to run

```
docker compose build python-base
docker build --target test services/query-api
docker compose -f services/query-api/compose.test.yaml -p ifp-test-query run --rm test
```

L2 uses a serving database holding two small fixture builds. L3 and L4 cases run in `slim-tests`,
`wall-tests` and `contract-tests`.
