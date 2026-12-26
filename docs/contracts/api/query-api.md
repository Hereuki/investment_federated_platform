# query-api (all instances)

## 1. Purpose

The query API is enforcement point EP3 and the only way to data: it runs approved, named
operations for an open session on exactly the build that session may read, and returns signed
envelopes. It never takes a wall scope, region, agent or build from a request, never runs a query
an agent wrote, and never answers a refusal with an empty result.

One image, `ifp/query-api` (`services/query-api/`), runs as four instances with different
settings and networks. Terms used here:

- **Instance**: one running copy of the image, with its own identity, key and networks.
- **Surface**: the way an operation is called - REST (plain HTTP and JSON) or MCP (Model
  Context Protocol, a standard way to offer tools to an AI agent). Both call the same function.
- **Platform operation**: an operation the platform provides for every contract that lists it,
  rather than a team's template: `semantic_search`, `series_at`, `latest_value`,
  `request_build`, `catalog_lookup`.
- **Identity probe**: a query, run on every request, that asks the build "who are you?" and
  compares the answer with the session token.
- **Engine**: what runs a compiled template on a build. `ontop` (until branch 54: SPARQL
  through an Ontop slot) or `neo4j` (until branch 54 beside it: compiled Cypher through a Neo4j
  slot, `api/neo4j-supervisor.md`).
  The engine is chosen per contract (section 3, `QUERY_ENGINE_<CONTRACT>`).
- **Kind** of a template operation: `graph` (a look-up: a node, its properties, its neighbours),
  `traversal` (reach and paths of unknown depth; complete, or stopped at the budget) or
  `algorithm` (communities and similarity on an approved subgraph; written by the compiler). The
  last two exist only on the engine `neo4j` (drawing 07, `docs/design/decisions.md` 4a).
- **Deny list**: the entities of the restrictions in force, expanded to their dependants by the
  compiled contract's rule per relation (4.2). Sent to a Neo4j slot as `$deny` for traversals and
  algorithms only.

**Migration states** (delivery plan, phase H). Until branch 45 every contract runs as before
(Ontop, until branch 54). From branch 45 the engine switch exists, every contract still set to
`ontop` (until branch 54). Each switch branch (47 Research, 49 Risk with `holding_totals` on
`xregion-query`, 50 Client, 51 Trading, 52 Ops with `sys-sample-dashboard` on `systems-query`)
sets its contracts to `neo4j`. The steward route switches in branch 53 (`STEWARD_ENGINE`). What
this file marks "until branch 54" (Ontop, SPARQL, the translator, `QUERY_ENGINE`, the
per-contract switch) goes in branch 54. A switch is undone by reverting its merge commit: the
setting and the old engine's slots (Ontop, until branch 54) come back together.

## 2. Runs as

| Container | `QUERY_API_MODE` | Identity = audience name = envelope `signer` | Session `kind` it accepts | Allowed callers (`iss`) | Networks | Memory |
|---|---|---|---|---|---|---|
| `query-api-<cell>` | `agents` | `query-api` | `agent` | the agent that is the token's `holder`; `ask-service` for `request_build` and `restriction_check` only | `control`, `serving`, `serving-db`, `embed`, `live-db`, `xr`, the eight agent networks | 256 MiB |
| `steward-query-<cell>` | `steward` | `steward-query` | `steward` | `oversight-service` | `control`, `steward` | 160 MiB |
| `systems-query-<cell>` | `systems` | `systems-query` | `system` | the `sys-<system>` identity that is the token's `holder`, through `api-door` | `control`, `systems`, `serving`, `serving-db` | 160 MiB |
| `xregion-query-<cell>` | `xregion` | `xregion-query` | `xregion` | `xregion-broker` | `xr`, `control`, `serving`, `serving-db` | 160 MiB |

(Network names carry the cell prefix, for example `eu-control`.) Every instance mounts its own
key folder (`assertion.key`, `envelope.key`) and the public keys. The `agents`, `systems` and
`xregion` instances mount the volume `<cell>-build-creds` read-only at `/run/ifp/build-creds`.
The image holds `generated/templates/`, `contracts/`, `openapi/`, `mcp/`, `policy/data.json`
and `release.json`.

What each instance serves:

| Instance | Serves |
|---|---|
| `query-api` | the five agent contracts on both surfaces, with every platform operation a contract lists; `restriction_check` |
| `steward-query` | free-form read-only queries for stewards (section 8): SPARQL over the record tables in place through the two Ontop steward endpoints (until branch 54; served while `STEWARD_ENGINE=ontop`), or Cypher over the two steward copies on the Neo4j steward instances (from branch 46 in a test project, from branch 53 in the default start). No contract, no build |
| `systems-query` | the system contracts on both surfaces; its public envelope key. It has no network to `embedding` or `live-db`, so `semantic_search` and `latest_value` are refused there with 404 `not_found` |
| `xregion-query` | only operations whose template has `aggregate: true` (section 9) |

## 3. Settings

| Variable | Type | Default | Used by | Meaning |
|---|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | string | set by Compose | all | `IFP_SERVICE` is the identity of column 3 above |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | string | `/run/ifp/keys`, `info` | all | |
| `QUERY_API_MODE` | string | none (required) | all | `agents`, `steward`, `systems` or `xregion` |
| `SESSION_URL` | string | `http://session-service-<cell>:8000` | all | is the session open? |
| `OPA_URL` | string | `http://opa-<cell>:8181` | all | policy engine |
| `REGISTRY_URL` | string | `http://registry-api-<cell>:8000` | all | live build, slot, restrictions, build requests |
| `AUDIT_URL` | string | `http://audit-service-<cell>:8000` | all | audit events |
| `CATALOG_URL` | string | `http://catalog-api-<cell>:8000` | agents, systems | `catalog_lookup` |
| `EMBEDDING_URL` | string | `http://embedding-<cell>:8000` | agents | `semantic_search` |
| `SLOT_URL_TEMPLATE` | string | `http://ontop-slot-{nn}-<cell>:8000` | agents, systems, xregion | the build's Ontop slot (`slot_no`), until branch 54. `{nn}` = slot number, two digits. From branch 54 it names the Neo4j slot and `GRAPH_SLOT_URL_TEMPLATE` goes |
| `GRAPH_SLOT_URL_TEMPLATE` | string | `http://neo4j-slot-{nn}-<cell>:8000` | agents, systems, xregion | the build's Neo4j slot (`graph_slot_no`), from branch 45 |
| `QUERY_ENGINE_<CONTRACT>` | string | `ontop` | agents, systems, xregion | the engine of one contract: `ontop` (until branch 54) or `neo4j`. `<CONTRACT>` is the contract id in upper case with every `-` written `_`: `QUERY_ENGINE_RESEARCH`, `QUERY_ENGINE_RISK`, `QUERY_ENGINE_CLIENT`, `QUERY_ENGINE_TRADING`, `QUERY_ENGINE_OPS`, `QUERY_ENGINE_SYS_SAMPLE_DASHBOARD`. A missing variable means `ontop`. Committed in the rendered cell files by each switch branch. With `neo4j`, every compiled template of the contract must list `neo4j` in `engines` (`generated-layout.md`, 7.5); otherwise the instance refuses to start (exit 2, log event `template_engine_missing`). A value other than the two refuses to start too. The setting goes in branch 54 |
| `STEWARD_ENGINE` | string | `ontop` | steward | `ontop` (until branch 54): `POST /v1/steward/sparql` is served; `neo4j`: `POST /v1/steward/cypher` is served. The other path answers 404 `not_found`. `oversight-service` has the same setting with the same value (one value per cell in the rendered files). Default `ontop` until branch 53 sets `neo4j`; goes in 54 |
| `STEWARD_NEO4J_URLS` | string | `http://neo4j-steward-a-<cell>:8000,http://neo4j-steward-b-<cell>:8000` | steward | the two instances of the `steward_ro` copy (section 8.2) |
| `STEWARD_ALLWALLS_NEO4J_URLS` | string | `http://neo4j-steward-allwalls-a-<cell>:8000,http://neo4j-steward-allwalls-b-<cell>:8000` | steward | the two instances of the all-walls copy |
| `SERVING_DB_HOST`, `SERVING_DB_NAME` | string | `serving-db-<cell>`, `serving` | agents, systems, xregion | the build tables |
| `BUILD_CREDS_DIR` | string | `/run/ifp/build-creds` | agents, systems, xregion | per-build credential files |
| `LIVE_DB_HOST`, `LIVE_DB_NAME`, `IFP_PW_LIVE_READER` | string | `live-db-<cell>`, `live`, demo default | agents | `latest_value` |
| `XREGION_URL` | string | `http://xregion-broker:8000` | agents | cross-region requests (section 9.1) |
| `STEWARD_ONTOP_URL`, `STEWARD_ALLWALLS_ONTOP_URL` | string | `http://ontop-steward-<cell>:8000`, `http://ontop-steward-allwalls-<cell>:8000` | steward | the two Ontop steward endpoints, until branch 54 (they leave the default start in branch 53) |
| `QUERY_ENGINE` | string | `ontop` | agents, systems, xregion | until branch 54, and only for contracts whose engine is `ontop`: how a compiled graph template is run. `ontop`: through the build's slot (step 13). `translated_sql`: the SQL stored in the template's `translated_sql` member is run on `serving-db` as the build's reader; this is the reserved fall-back (`api/ontop-supervisor.md`, 10.2). With `translated_sql` the instance refuses to start (exit 2, log event `template_without_sql`) if a graph template of its Ontop contracts lacks the member. A contract set to `neo4j` ignores it |
| `QUERY_TIMEOUT_SECONDS` | integer | `20` | all | time limit of one operation of the kind `graph` (a look-up) and of every platform operation. Traversals and algorithms have their own budget, `caps.graph_budget_seconds` (20), read from `generated/policy/data.json`; there is no setting for it (section 4.3) |
| `BUILD_DB_POOL_MAX` | integer | `4` | agents, systems, xregion | connections per build |
| `LIVE_FRESH_SECONDS` | integer | `60` | agents | a live value older than this has `freshness_ok = false` |
| `STEWARD_ROW_LIMIT` | integer | `1000` | steward | most rows of one steward query |
| `MCP_ALLOWED_HOSTS` | string | `*` | agents, systems | host names the MCP library answers to |

## 4. The sequence of every request

Every path except health goes through these steps, in this order. A step that fails ends the
request with the status and code shown; nothing later runs.

| # | Step | On failure |
|---|---|---|
| 1 | **Service assertion**: checks 1-8 of `tokens.md`, 1.2. The allow-list is column 5 of section 2 | 401 `assertion_*`, 403 `wrong_cell`, 403 `caller_not_allowed` |
| 2 | **Session token**: checks 1-6 of `tokens.md`, 3.3, with the instance's own audience name. Check 6: an `agent-` or `sys-` caller must equal `holder` | 401 `session_missing`, `session_invalid`, `session_expired`; 403 `wrong_cell`, `session_wrong_audience`, `session_holder_mismatch` |
| 3 | **Session kind** fits the instance (section 2) | 403 `session_kind_not_allowed` |
| 4 | **Session open**: `GET /v1/sessions/{sid}/state` at `session-service`, on every request, never cached | 401 `session_closed`; 503 `session_state_unavailable` |
| 5 | **Contract and operation**: the contract in the path equals the token's `contract`; the operation is in that contract's `operations` or `platform_operations` (file `generated/contracts/<contract>.json`) and this instance serves it | 404 `not_found` (a caller learns nothing about other contracts) |
| 6 | **Audit, opened**: event `query.opened` is written, with the parameters as an encrypted payload. Its id becomes the envelope's `audit_ref` and the `audit_ref` of every later error of this request | 503 `audit_unavailable` |
| 7 | **Parameters**: the body is checked against the operation's schema; each value passes its encoder (`generated-layout.md`, 4.4). The query text is never built from a value that failed | 422 `validation_failed` |
| 8 | **Own rules**: `latest_value` needs the token's `tp.mode = "latest"` | 409 `live_needs_latest` |
| 9 | **Build**: `POST /v1/builds/resolve` at `registry-api` (`api/registry-api.md`, 5.2) with `projection`, `wall_scope` and `time_pair` = the token's `projection`, `wall_scope` and `tp`. The answer names the build, its slots (`slot_no`, `slot_identity` in the Ontop pool, until branch 54; `graph_slot_no`, `graph_slot_identity` in the Neo4j pool, from branch 44), the standing restriction notice and every restricted entity. The slot used is the one of the contract's engine (section 3). Then the build's credential file is read | the registry answers 404 `no_live_build`: 409 `no_build_for_time_pair` for a fixed time pair, 503 `build_unavailable` for `latest`. The slot of the contract's engine null (`slot_no` for `ontop`, `graph_slot_no` for `neo4j`) or credential file missing: 503 `build_unavailable`. Registry down: 503 `registry_api_unavailable` |
| 10 | **Staleness**: now minus the build's `published_at` (the manifest's `built_at`) is at most the contract's `guarantees.max_build_age_hours` (`latest` only) | 409 `build_too_stale` |
| 11 | **Policy**: `opa` is asked, `ifp/query/allow` (`api/opa-policy.md`, section 6) | 403 `policy_denied`; 503 `policy_unavailable` |
| 12 | **Identity probe** (section 4.1): the SQL form always; the SPARQL `ASK` too when the engine is `ontop` (until branch 54) | 409 `build_identity_mismatch`; 503 `build_unavailable` if the probe cannot run |
| 12a | **Traversals and algorithms only** (section 4.3): the call caps, the deny expansion, the embedding check, then (algorithms) the algorithm lock | 429 `graph_call_cap_reached`; 409 `derived_withheld`; 429 `algorithm_busy`; 503 `registry_api_unavailable`, `build_unavailable` |
| 13 | **Run** the operation. Engine `ontop` (until branch 54): the compiled template is filled (`ifp_common.templates.fill`) and sent to the build's Ontop slot (`POST /v1/sparql`, `api/ontop-supervisor.md`, 6.1, with `build_id` and `timeout_seconds`); with `QUERY_ENGINE=translated_sql` the template's stored SQL is run on `serving-db` instead. Engine `neo4j`: `POST /v1/run` on the build's Neo4j slot (`api/neo4j-supervisor.md`) with `template_id` = `<contract>/<operation>`, `build_id`, the parameters encoded and decimals scaled (`ifp_common.templates.bind`), `deny` for traversals and algorithms only, and `timeout_seconds`; the request carries no Cypher and the query API holds no Neo4j password. A platform operation reads the build's tables on `serving-db`, whatever the engine | 504 `query_timeout` (a look-up); 409 `operation_budget_spent` (an algorithm over its budget, no partial result); 413 `algorithm_too_large`; 503 `build_unavailable` (also for the slot's 502 `ontop_error` or `neo4j_error`, 503 `slot_idle`, `slot_loading`, `slot_not_ready`, `run_unconfirmed`, 404 `template_not_found`, 422 `cypher_not_accepted`, and 413 `result_too_large`); the slot's 409 `build_identity_mismatch` is passed on as that code |
| 14 | **Restrictions**: every fact about an entity in `restricted_entities` of step 9 is removed (section 4.2). An operation that skipped step 9 reads `GET /v1/restrictions` at the registry here | 503 `registry_api_unavailable` |
| 15 | **Envelope**: facts are shaped, the envelope is built and signed (`tokens.md`, section 4) | 500 `internal_error` |
| 16 | **Audit, closed**: event `query.closed`, pointing at the opened event, with the build id and the decision id. Only then is the envelope returned | 503 `audit_unavailable` (the envelope is not returned) |

Steps 9, 10 and 12 are skipped by operations that read no build (`request_build`,
`catalog_lookup`); step 9 onward differs in steward mode (section 8).

Every failure from step 7 on is also written as `query.closed` with `outcome = "refused"` (or
`"error"`) and the code, so that each `query.opened` has its pair. Failures of steps 1 to 5 are
written as `call.refused`.

### 4.1 The identity probe

`generated/templates/_platform/identity_probe.json` holds two forms of one question
(`generated-layout.md`, 7.5).

| Form | Sent to | Used for |
|---|---|---|
| SQL: `SELECT build_id, projection, wall_scope, region FROM build_identity` | `serving-db`, on the query API's own connection as the build's reader `r_<hex>` (the staging schema, which stays permanently) | every operation that reads a build, on either engine |
| SPARQL `ASK`, with the four platform slots filled (until branch 54) | the build's Ontop slot | additionally, every operation that goes through an Ontop slot |

On the engine `neo4j` there is no separate probe through the slot. Instead every compiled Cypher
query matches the build's `:Build` node, `MATCH (b:Build {buildId: $_build_id, projection:
$_projection, wallScope: $_wall_scope, region: $_region})`, which the supervisor binds from the
checked request (`api/neo4j-supervisor.md`), so a query on another build returns nothing; and the
supervisor checks `:Build` against its assignment at load (step 6) and every 30 seconds.

The expected values are: `build_id` from the registry, `projection`, `wall_scope` and `region`
from the session token. The SQL row must equal all four; the `ASK` must answer true. Otherwise:

- the request is refused with 409 `build_identity_mismatch` - never an empty answer;
- a log line with event `build_identity_alarm`, level `error`, is written (ids only);
- `query.closed` is written with `outcome = "error"`, `reason_code = "build_identity_mismatch"`.

The probe is run on every request; its result is never cached. The same four values fill the
platform slots `{{_build_id}}`, `{{_projection}}`, `{{_wall_scope}}`, `{{_region}}` of every
template, so a template also returns nothing on a build that is not the expected one. The slot
supervisor's own admission check (Ontop until branch 54, Neo4j from branch 47) is the third,
independent barrier.

### 4.2 Restrictions and the withheld block

- A fact is removed when its `subject` (class and id), or the id in any `values` column of type
  `entity`, is an entity of a restriction in force (`restricted_entities` of the registry's
  answer in step 9; the same set as `GET /v1/restrictions` with `state=active`).
- For `semantic_search` a chunk is removed when any entity it references is restricted: any
  entry of the chunk's `refs` (`data-model.md`, 3.3), which always holds the subject. The
  filter runs before the `limit` is applied. A search fact lists the same entities in
  `values.refs`, so a stored search fact is judged by the same rule (5.5). For `series_at` and
  `latest_value` the series' subject counts.
- A fact of a total (an aggregate operation) names no entity, so this rule never removes it.
- A text that names an entity in words without a link to it is not seen by this rule. That is
  a known limit (`demo-world.md`, 7.7).
- Removed facts are not counted anywhere, in the envelope, the logs or the audit event.
- `withheld.items_outside_view` is the build's standing number (`withheld_count` of the build).
- `withheld.standing_restriction_notice` is the registry's `standing_restriction_notice` of
  step 9: true when the cell's `last_restriction_change_at` is later than the build's `live_at`.

**Traversals and algorithms (engine `neo4j`).** The rule above is the output filter; it stays for
every kind. A traversal or an algorithm also filters its **input**: the deny list (4.3, step 2)
is bound as `$deny`, and the compiler has put `NOT n.id IN $deny` on every node the query touches
(named nodes, inner path nodes, pattern comprehensions, `COUNT {}`, `EXISTS {}`, `COLLECT {}`,
both ends of every relationship; in an algorithm the projection's input and the mapping back,
`generated-layout.md`, 4.4). So a reach, a path, a community or a neighbour similarity is computed
as if the restricted entities and their dependants were not in the build, and keeps answering.

- Look-ups (kind `graph`) get no `$deny`: they keep the output filter and today's semantics.
  Totals keep restricted entities unnamed; fixed chains such as `issuer_suppliers_of_suppliers`
  do not filter their middle nodes, as today.
- The only build-time value in a Neo4j slot is the FastRP embedding, written at load from every
  node of the build (the builder never reads restrictions). An answer that uses it (similarity by
  embedding) is refused with 409 `derived_withheld` on every build whose membership record holds
  an entity restricted now, for as long as it is restricted (4.3, step 3). The build-time tables
  `d_<name>`, `score` and `reach_<chain>` stay in staging and are never imported.
- A fact computed at query time from several nodes (a community, a path, a reach, a similarity)
  is marked `derived`; its `provenance.walls` is the union of the walls of its inputs. An
  embedding similarity is marked `derived` and `model-derived` and cites only the two nodes.

**Known limits, for compliance to confirm*** (drawing 07, "Walls and restrictions"):

- A changing result can hint at a restriction: a community, a path or a reach that changes the
  day a restriction is added shows that something in it was restricted.
- Totals keep restricted entities (unnamed) while algorithm counts leave them out; the difference
  between two counts of the same thing can show that something was restricted.
- A withheld embedding answer (409 `derived_withheld`) shows that the build holds some restricted
  entity, though not which one.

### 4.3 Traversals and algorithms: the extra steps

Step 12a of section 4, for operations whose compiled template has `kind` `traversal` or
`algorithm` (engine `neo4j` only; on `ontop`, until branch 54, such a template does not exist),
in this order:

| # | Step | On failure |
|---|---|---|
| 1 | **Call caps**: the session has run fewer than `caps.graph_calls_per_session` traversals and algorithms, and (algorithms) the person (`sub`) fewer than `caps.algorithm_calls_per_person_per_hour` algorithms in the last hour. Counted in memory per instance, per `sid` and per `sub`, like `caps.xregion_queries_per_session`; the counts go into the policy input of step 11 (`api/opa-policy.md`), and a count that reached its cap is refused here again. A restart forgets the counts (a stated limit). The values are proposed and wait for the owner* | 429 `graph_call_cap_reached` |
| 2 | **Deny expansion**: the entities of `restricted_entities` (step 9) are expanded to their dependants with the compiled contract's SQL per class (`generated/graph/deny/<contract>.json`), run on staging on the query API's own connection as the build's reader `r_<hex>`. The result is the deny list, a sorted list of ids. It is held in memory for this request only: never logged, never stored, never put in an audit payload or an envelope | 503 `build_unavailable` (staging cannot be read) |
| 3 | **Embedding check** (only templates that read the FastRP vectors: similarity by embedding): `POST /v1/builds/restricted-membership` at `registry-api` with this build id. `holds_restricted_entity` true or null (no membership record) refuses | 409 `derived_withheld`; 503 `registry_api_unavailable` |
| 4 | **Algorithm lock** (kind `algorithm` only; section 4.4) | 429 `algorithm_busy` |

Then step 13 sends `POST /v1/run` with `deny` = the deny list and `timeout_seconds` =
`caps.graph_budget_seconds` (20).

**Budgets.** A traversal or an algorithm has 20 seconds (`caps.graph_budget_seconds`). A look-up
keeps `QUERY_TIMEOUT_SECONDS` (20). `TURN_TIMEOUT_SECONDS` (540, `api/agent-runtime.md`) stays the
hard stop of a turn. There is no deadline per session or per turn on top of these: a slow first
answer of the model never refuses a look-up. The 30-second mark is a measured target for warm
answers, never a refusal.

**What comes back.**

- A **traversal** runs level by level inside the supervisor (the frontier and a visited set
  bounded by the template's `node_cap`). It either completes (`completion.state = "complete"`) or
  stops at the budget or at the node cap (`"stopped"`, `reason` `budget` or `node_cap`,
  `steps_reached` = the levels done). A stopped traversal is an answer, not a refusal: the facts
  of the levels done are returned, and the query API adds the statement "Stopped at the budget, N
  steps reached." (or "Stopped at the node cap, N steps reached.") as the envelope's last fact,
  with `subject` of three nulls and `marks: []`. Never a silent partial answer.
  This holds for the stepwise form (`traversal.form = stepwise`, reach of unknown depth). A
  bounded traversal (`form = bounded`, one query of at most `caps.chain_depth_cap` steps,
  `generated-layout.md` 4.4) completes or is refused 409 `operation_budget_spent`, like an
  algorithm.
- An **algorithm** is all or nothing. Before the projection, the compiled count query counts what
  the projection would hold; above the template's `size_rule` (at most
  `caps.projection_max_nodes` and `caps.projection_max_relationships`): 413
  `algorithm_too_large`. Then the GDS estimate runs on the real counts; GDS's own memory guard
  refusing gives 413 too. Over the budget: 409 `operation_budget_spent`, no partial result. A
  community is named by its canonical id, the smallest member id, so two loads give the same
  answer. `completion` is null.

### 4.4 The algorithm lock

One algorithm at a time per cell (`caps.algorithms_per_cell` = 1), across `query-api`,
`systems-query` and `xregion-query`:

1. The instance opens a **dedicated** connection to `serving-db` as the build's reader `r_<hex>`
   (never one from the build's pool), begins a transaction and calls
   `pg_try_advisory_xact_lock(hashtextextended('ifp.algorithm.<cell>', 0))` every 100 ms, for at
   most `caps.algorithm_lock_wait_seconds` (3). Not obtained: the transaction is ended, 429
   `algorithm_busy`.
2. Obtained: step 13 runs. The lock is held until the supervisor's answer confirms that the
   transaction in Neo4j has ended: a `200` (`ended_confirmed: true`), or any error answer of the
   run. The supervisor ends the Neo4j transaction at the budget (`db.transaction.timeout` =
   budget + 5 s margin); GDS stops at its next check, up to about 5 s later (measured, branch 40,
   runbook 3.6 and `left-out.md` 24 (c)), so the lock is held up to about 30 seconds.
3. Then the transaction on the dedicated connection is ended, which releases the lock, and the
   connection is closed.
4. If the instance dies, PostgreSQL ends its connection and the lock goes with it. If the
   supervisor gives no answer within `timeout_seconds` + 5 (margin) + 10 (`RUN_CONFIRM_SECONDS`)
   + 5 seconds (40 s), the instance ends the request with 503 `build_unavailable` and only then
   releases the lock. By that time the supervisor has stopped Neo4j itself (`run_unconfirmed`,
   `api/neo4j-supervisor.md`), so no algorithm still runs when the lock is released.

Advisory locks belong to the database, not to a role, so the readers of different builds share
the one lock. Look-ups and traversals take no lock.

### 4.5 The engine switch

Each contract has its engine (`QUERY_ENGINE_<CONTRACT>`, section 3). The switch is per contract,
not per agent, because two contracts read the same builds: `sys-sample-dashboard` reads the Ops
build (it switches with `ops`, branch 52) and `holding_totals` of `risk`, run by `xregion-query`,
reads the Risk builds (`QUERY_ENGINE_RISK` is set on both `query-api` and `xregion-query`, branch
49). Rules:

- `ontop` (until branch 54): steps 12 and 13 as today. `neo4j`: steps 12 (SQL only), 12a and 13 as
  above.
- The value is read at start and never changes while the instance runs. Each switch branch
  commits it in the rendered cell files; reverting that merge commit switches back.
- A contract on `neo4j` whose build has `graph_slot_no` null answers 503 `build_unavailable`; one
  on `ontop` (until branch 54) whose build has `slot_no` null the same. The query API never falls
  back to the other engine.
- The envelope's `engine` field (5.1) names the engine that answered.
- From branch 54 there is one engine and the setting is gone.

## 5. API

All paths need the assertion and the session token (`Authorization: Bearer`), except health.
Shared error codes (`README.md`, 4.4) apply everywhere. This service passes no callee's error on
unchanged: it answers with the codes of this file.

| Method and path | Instances | What |
|---|---|---|
| `POST /v1/<contract>/<operation>` | agents, systems, xregion | one operation, REST surface |
| `POST /mcp/<contract>` | agents, systems | the same operations as MCP tools |
| `GET /openapi/<contract>.json` | agents, systems | the contract's OpenAPI document |
| `GET /.well-known/oauth-protected-resource/mcp/<contract>` | agents, systems | the metadata document MCP asks for |
| `POST /v1/<contract>/<operation>/other-region` | agents | a total from the other cell (section 9.1) |
| `POST /v1/_platform/restriction_check` | agents | check stored envelopes against today's restrictions |
| `POST /v1/steward/sparql` | steward | section 8 (Ontop, until branch 54; only while `STEWARD_ENGINE=ontop`) |
| `POST /v1/steward/cypher` | steward | section 8.2 (only while `STEWARD_ENGINE=neo4j`; from branch 46 in a test project, from branch 53 in the default start) |
| `GET /v1/steward/restrictions` | steward | the restriction list, for the compliance screen (section 8.1) |
| `GET /v1/keys/envelope` | systems | the instance's public envelope key |
| `GET /healthz`, `GET /readyz` | all | health |

### 5.1 `POST /v1/<contract>/<operation>` - REST

Request body: the operation's parameters as one JSON object, exactly as the contract's OpenAPI
document describes (`additionalProperties: false`).

```
POST /v1/risk/fund_holding_weight
X-IFP-Assertion: <assertion, iss agent-risk-m001, aud query-api, pth /v1/risk/fund_holding_weight>
Authorization: Bearer <session token>
Content-Type: application/json

{ "fund": "FND-GL-0001", "instrument": "INS-GL-0003" }
```

Response 200: one signed envelope, `{ "body": { ... }, "sig": { ... } }`. The complete example
for this very request is `tokens.md`, section 4.5. Rules for the body:

| Field | How it is filled |
|---|---|
| `kind` | `graph` for a look-up template; `traversal` or `algorithm` for templates of those kinds (engine `neo4j`); `search`, `series`, `live`, `catalog` for platform operations; `aggregate` in xregion mode |
| `completion` | null, except for `kind = traversal`: `{ "state": "complete" \| "stopped", "reason": null \| "budget" \| "node_cap", "steps_reached": <integer> }` from the supervisor's answer (4.3) |
| `engine` | null for an operation that uses no slot (every platform operation); otherwise `{ "name": "ontop", "version": "5.5.0", "gds": null, "slot": "ontop-slot-03", "seed": null }` (until branch 54) or `{ "name": "neo4j", "version": "5.26.35", "gds": "2.13.16", "slot": "neo4j-slot-03", "seed": 42 }`, from the slot's answer. `seed` is the FastRP seed of the build's load |
| `facts[].marks` | `[]`; `["derived"]` for a fact computed at query time from several nodes (traversal and algorithm results); `["derived", "model-derived"]` for an embedding similarity. The compiled template says which columns make a fact derived |
| `facts[].provenance.walls` | null, except for a fact marked `derived`: the union of the `walls` properties of the nodes and relationships it was computed from, sorted (the compiled template returns them in a provenance column) |
| `operation.surface` | `rest` or `mcp` |
| `operation.template_version` | the compiled template's `version`; `"platform"` for a platform operation |
| `facts` | one per result row, in the order the query returned them; `fact_id` = `<envelope_id>:<n>` from 1 |
| `facts[].statement` | the template's `statement` pattern with the row's values; never text from a caller |
| `facts[].provenance` | `data_product`, `valid_from`, `valid_to`, `known_at` from the row's provenance columns; `owner`, `quality_score`, `freshness_ok`, `synthetic` from the build's `source_stamp` row of that data product |
| `truncated` | true when the query returned more rows than the template's `limit` (it asks for `limit + 1`) |
| `build` | from the registry's build (step 9): `build_id`; `manifest_ref` = `sha256:` + `manifest_sha256`; `projection`, `wall_scope`, `synthetic`, `resident`; `built_at` = `published_at`. Null only where this file says so |

An operation that finds nothing returns 200 with `facts: []`. That is a result, not a refusal.

Errors of this path (beyond section 4):

| Status | Code | When |
|---|---|---|
| 403 | `session_kind_not_allowed` | the token's kind does not fit this instance |
| 404 | `not_found` | unknown contract or operation, another contract's operation, or an operation this instance does not serve |
| 409 | `live_needs_latest` | `latest_value` with a fixed time pair |
| 409 | `no_build_for_time_pair` | no live build for the token's fixed time pair; `request_build` can make one |
| 409 | `build_too_stale` | the live build is older than the contract allows |
| 409 | `build_identity_mismatch` | the identity probe failed |
| 409 | `derived_withheld` | an embedding answer on a build whose membership holds an entity restricted now (4.3) |
| 409 | `operation_budget_spent` | an algorithm did not finish within `caps.graph_budget_seconds`; no partial result |
| 413 | `algorithm_too_large` | the projection an algorithm needs is above its size rule, or GDS's memory guard refused |
| 422 | `validation_failed` | a parameter is missing, unknown or refused by its encoder; a decimal parameter that does not fit a 64-bit integer at its scale |
| 429 | `algorithm_busy` | another algorithm holds the cell's lock for longer than `caps.algorithm_lock_wait_seconds` |
| 429 | `graph_call_cap_reached` | the session's traversals and algorithms, or the person's algorithms in the last hour, reached their cap |
| 503 | `build_unavailable` | no live build for `latest`, credential file missing, database refuses the reader, slot not serving, the build has no slot of the contract's engine |
| 503 | `live_db_unavailable`, `embedding_unavailable`, `catalog_api_unavailable`, `registry_api_unavailable` | that dependency cannot be reached |
| 504 | `query_timeout` | a look-up or a platform operation ran longer than `QUERY_TIMEOUT_SECONDS` |

### 5.2 `POST /mcp/<contract>` - MCP

Stateless Streamable HTTP, MCP revision 2026-07-28, served by the official MCP Python SDK
mounted in the same application. There is no MCP session: every POST is one JSON-RPC request,
carries the two platform credentials, and goes through section 4 on its own. The answer is plain
JSON (`Content-Type: application/json`), never a stream.

| MCP method | Answer |
|---|---|
| `server/discover` | the server's name (`ifp-query-api`), version and capabilities (`tools` only) |
| `tools/list` | the `tools` array of `generated/mcp/<contract>.tools.json`, unchanged |
| `tools/call` | runs the operation named `params.name` with `params.arguments` |
| any other method | JSON-RPC error `-32601` (method not found) |

The two headers the revision requires on a POST (`Mcp-Method`, `Mcp-Name`) are set by the
client library; the server refuses a POST whose `Mcp-Method` differs from the body's `method`,
or whose `MCP-Protocol-Version` is not `2026-07-28`, with HTTP 400 `validation_failed` (no
audit pair: no operation was named yet).

Example, the same call as 5.1:

```json
{ "jsonrpc": "2.0", "id": 1, "method": "tools/call",
  "params": { "name": "fund_holding_weight",
              "arguments": { "fund": "FND-GL-0001", "instrument": "INS-GL-0003" } } }
```

```json
{ "jsonrpc": "2.0", "id": 1,
  "result": {
    "content": [ { "type": "text", "text": "{\"body\":{...},\"sig\":{...}}" } ],
    "structuredContent": { "body": { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e" },
                           "sig": { "alg": "EdDSA", "kid": "eu.query-api.envelope",
                                    "value": "Zm9yLWlsbHVzdHJhdGlvbg" } },
    "isError": false } }
```

(`body` is shown shortened; it is the full body of `tokens.md`, 4.5, with
`operation.surface = "mcp"`. `content[0].text` is the same envelope as one line of JSON.)

How refusals appear:

| Failure | Appears as |
|---|---|
| steps 1 to 4 of section 4 (credentials) | the HTTP status and the platform error body, as on REST. A 401 also has the header `WWW-Authenticate: Bearer resource_metadata="<address of the metadata document>"` |
| any later step, inside `tools/call` | HTTP 200 with `"isError": true`, `"structuredContent": { "status": <HTTP status of the REST surface>, "error": { "code", "message", "audit_ref" } }` and the same object as text in `content` |
| unknown tool name | as above, with status 404 and code `not_found` |

Parity rule: for every contract, the tool names equal the REST operation names, each pair has the
same input schema, and both surfaces return byte-identical envelope bodies for the same request
except for `envelope_id`, `issued_at`, `audit_ref`, the `fact_id` prefixes and
`operation.surface`.

### 5.3 `GET /openapi/<contract>.json`

Returns `generated/openapi/<contract>.openapi.json` unchanged, only to a caller whose session
token names that contract; otherwise 404 `not_found`. Steps 1 to 5 of section 4 apply; no audit
pair is written.

### 5.4 `GET /.well-known/oauth-protected-resource/mcp/<contract>`

The small metadata document the MCP specification requires of a server that asks for a bearer
token (RFC 9728). Needs the assertion only. It reveals nothing but the address itself.

```json
{ "resource": "http://query-api-eu:8000/mcp/risk",
  "authorization_servers": [],
  "bearer_methods_supported": ["header"],
  "resource_name": "IFP query API - contract risk" }
```

`authorization_servers` is empty on purpose: the token is the platform's session token, issued
only by `session-service` to a platform service, never obtained by a client flow. The audience
rule of MCP ("a token must have been issued for this server") is check 5 of `tokens.md`, 3.3.

### 5.5 `POST /v1/_platform/restriction_check`

Caller: `ask-service` only, with a fresh session token of kind `agent` for the same working
context. Used before a stored answer is shown again or used as history: only the query API
instances may read the restriction list, so `ask-service` hands over the stored envelopes and
learns which facts may no longer be shown. Steps 1 to 6, 11, 14 and 16 of section 4 apply
(`request.kind = "restriction_check"`, operation `restriction_check`; no build is read).

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `envelopes` | array of signed envelopes | yes | 1 to 50 envelopes, as stored |

```json
{ "envelopes": [ { "body": { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e" },
                   "sig": { "alg": "EdDSA", "kid": "eu.query-api.envelope",
                            "value": "Zm9yLWlsbHVzdHJhdGlvbg" } } ] }
```

Checks per envelope: the signature is valid and `signer` is `query-api`; `cell` is this cell
(422 `envelope_invalid` for a bad signature or shape). Then the scope check, by the three reader
rules of `tokens.md`, 4.3:

| Envelope | Scope check | Restricted facts |
|---|---|---|
| `build` is null (kind `catalog`) | skipped: a catalog answer belongs to no build | none; its facts are never in `restricted_fact_ids` |
| `origin` is not null (a total from the other cell, kind `aggregate`) | skipped: `build` describes the other cell's build, so it cannot equal this session's scope | none: totals name no entity |
| every other envelope | `build.wall_scope` equals the session token's `wall_scope` and `build.projection` its `projection`; otherwise 403 `envelope_foreign_session` | the rule of 4.2 |

`ask-service` hands over only envelopes of the conversation the session belongs to; the query
API cannot check that for the first two rows and relies on it.

**Derived facts** (from branch 45). A stored envelope may come from a build that is retired long
since, whose staging schema and slot are gone. So, for every envelope of the third row that holds
a fact with `marks` not empty, the query API asks `POST /v1/builds/restricted-membership` at
`registry-api` with the envelopes' `build.build_id`s (one call, at most 50 ids). The registry
answers from the membership record, which it keeps as long as the audit trail keeps that build's
envelopes (`api/registry-api.md`). Then, besides the rule of 4.2:

| Fact | Listed in `restricted_fact_ids` when |
|---|---|
| marked `model-derived` (an embedding similarity) | the build's `holds_restricted_entity` is true or null (no membership record: fail closed) |
| marked `derived` only (a community, a path, a reach, a neighbour similarity) | the build's `holds_restricted_entity` is true or null, **and** the envelope's `issued_at` is earlier than the cell's `last_restriction_change_at` (its input was filtered with an older deny list) |

An envelope stored before branch 45 has no `marks`; it is read as `[]` and judged by 4.2 alone.
The route answers yes or no per build; the query API never learns which entity of the build is
restricted, and the answer still names only fact ids. Registry down: 503
`registry_api_unavailable`.

Response 200 (not an envelope):

| Field | Type | Meaning |
|---|---|---|
| `checked_at` | string | timestamp |
| `restricted_fact_ids` | array of strings | the `fact_id`s that the rule of 4.2 would remove today |
| `standing_restriction_notice` | boolean | as in 4.2, for the cell |
| `audit_ref` | string | id of the `query.opened` event |

```json
{ "checked_at": "2026-12-22T08:00:11Z",
  "restricted_fact_ids": ["env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:2"],
  "standing_restriction_notice": true,
  "audit_ref": "evt_3c4d5e6f7a8b49012c3d4e5f6a7b8c9d" }
```

The answer names fact ids the caller already holds; it never names a restricted entity.

### 5.6 `GET /v1/keys/envelope` (systems instance)

Lets a registered system verify envelopes. Needs the assertion of a `sys-*` identity; no session.

```json
{ "kid": "eu.systems-query.envelope", "alg": "EdDSA",
  "public_key_pem": "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA...\n-----END PUBLIC KEY-----\n" }
```

### 5.7 Health

`GET /healthz` and `GET /readyz` as in `README.md`, 4.3. Readiness checks by mode:

| Check | Modes | Means |
|---|---|---|
| `keys` | all | own keys and `public/keys.json` loaded |
| `generated` | all | contracts, templates, tool lists and `release.json` loaded and consistent (every operation of every contract has a compiled template with `identity_check: true`; every template of a contract set to `neo4j` lists `neo4j` in `engines` and has its `cypher`) |
| `session_service`, `policy`, `audit`, `registry` | all | `/healthz` of each (`/health` for `opa`) |
| `build_creds` | agents, systems, xregion | `BUILD_CREDS_DIR` is readable |
| `live_db` | agents | a `SELECT 1` as `live_reader` |
| `steward_ontop` | steward, `STEWARD_ENGINE=ontop` (until branch 54) | `/healthz` of `ontop-steward` |
| `steward_neo4j` | steward, `STEWARD_ENGINE=neo4j` | at least one instance of the `steward_ro` copy reports `ready` on `GET /v1/status` (the all-walls copy is not required: an all-walls query is refused per request if neither of its instances is ready) |

A missing build does not make the service "not ready": it is a per-request refusal.

## 6. Platform operations

Called exactly like template operations (`POST /v1/<contract>/<name>`, or the MCP tool `<name>`)
and only when the contract lists the name under `platform_operations`. The compiler writes these
input schemas into the OpenAPI document and the tool list of each contract that lists them.

### 6.1 `semantic_search` - search the build's text chunks by meaning

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `text` | string | yes | 1 to 500 characters |
| `limit` | integer | no (default 5) | 1 to 20 |
| `profile` | string or null | no | a chunk profile of the projection spec |
| `subject_class` | string or null | no | an ontology class of the contract, for example `ifp:Issuer` |

The text is embedded by `embedding-<cell>` (`api/embedding.md`); the build's `chunk` table is
searched by cosine distance on the query API's own connection as the build's reader. Envelope
`kind = "search"`. One fact per chunk, nearest first:

| Fact field | Value |
|---|---|
| `statement` | the chunk's `text` (composed by the builder from the projection spec, never by a model) |
| `subject` | `class` = the chunk's `subject_class` as an ontology term (the chunk table holds it in snake case, `issuer`: it is written `ifp:Issuer`), `id` = `subject_id`, `label` = `subject_id` |
| `values` | `chunk_id`, `profile`, `similarity` (string, 0 to 1, three decimals: 1 minus the cosine distance), `refs` (string: the chunk's referenced entities, each as `<class in snake_case>/<id>`, sorted, separated by one space; for example, from a Risk build, `"holding/HLD-PRT-EU-M001-INS-GL-0042 instrument/INS-GL-0042 issuer/ISS-GL-0042 mandate/MND-EU-001 portfolio/PRT-EU-M001"`: the mandate is there because its name stands in the text of the chunk) |
| `provenance` | `data_product` = the chunk's `source`; `valid_from`, `known_at` from the chunk; `valid_to` null; the rest from `source_stamp` |

```json
{ "text": "pending deals in utilities", "limit": 3, "profile": null, "subject_class": null }
```

`truncated` is false: the nearest `limit` chunks are the whole answer asked for. The distance is
computed for every chunk of the build (exact search; a build holds a few hundred chunks), so a
filter or the restriction rule never makes the answer shorter than `limit` while more chunks
remain.

### 6.2 `series_at` - points of a series, as the build holds them

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `series` | string | yes | a series id, 1 to 64 characters of `A-Z a-z 0-9 . _ -` |
| `from`, `to` | date or null | no | inclusive bounds on the point's date |
| `limit` | integer | no (default 30) | 1 to 500 |

Reads the build's `tick_slice` table (the series the projection spec names, at the build's time
pair). Envelope `kind = "series"`; `truncated` is true when the series holds more points within
the dates than `limit`. One fact per point, newest first:

| Fact field | Value |
|---|---|
| `statement` | `"<series> was <value> <unit> at <ts>."` |
| `subject` | the row's `subject_class`, `subject_id`; `label` = the series id |
| `values` | `series`, `ts` (timestamp), `value` (string), `unit`, `kind` |
| `provenance` | `data_product` = the row's `source`; `valid_from` = the date of `ts`; `valid_to` null; `known_at` from the row; the rest from `source_stamp` |

A value of a `numeric(20,8)` column (series values here, live values in 6.3) is written without
trailing zeros, but with at least two decimal places: `48.20`, `0.125`. This rule is for these
two operations only. A decimal of a graph template is written with the fixed scale of its
column (`generated-layout.md`, 2.4; the compiled template names the scale), whatever form the
slot returned: `weight_pct` has scale 1 and is `"4.5"`, never `"4.50"`; a factor exposure has
scale 2 and is `"0.42"` or `"0.00"`. Statements use the same form. The routine is
`ifp_common.decimals.fixed` (`tokens.md`, 8.12); a computed value is rounded half up. A
`dateTime` value is written in UTC with `Z`, whatever form the slot returned
(the Ontop slot, until branch 54, returns `2026-12-18T06:00:00+00:00`).

**Decimals on the engine `neo4j`.** Neo4j has no decimal type. A Neo4j slot stores a decimal
property as a scaled integer, value x 10^scale (`ifp:weightPct` 4.5 at scale 1 is stored as 45;
the scale is in the compiler's label map). The slot returns integers; the query API restores each
decimal column with `ifp_common.decimals.from_scaled(<integer>, <scale>)` and writes it with
`fixed`, as above. A decimal parameter is scaled before it is bound with
`ifp_common.decimals.to_scaled(<text>, <scale>)`, at the scale of the property it is compared
with, which the compiled template names per parameter (`cypher_parameters`); a value that does not
fit a 64-bit integer at that scale is refused 422 `validation_failed`. A computed decimal column
is a `sum`, `+` or `-` of values of one scale (the compiler refuses `avg`, `/` and products), so
it comes back as an exact scaled integer too. Series values (`series_at`) and live values are read
from PostgreSQL and are not affected.

```json
{ "series": "EOD-INS-GL-0001", "from": null, "to": null, "limit": 1 }
```

### 6.3 `latest_value` - the latest tick value, labelled live

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `series` | string | yes | as in 6.2 |

Refused with 409 `live_needs_latest` unless the token's `tp.mode` is `latest`. The session's
live build is still found and probed (steps 9 to 12); its facts fill `build`, `versions` and
`withheld`. The value is read from `live.latest_value` in `live-db`, inside a transaction that
starts with `SET LOCAL ifp.walls = '<the token's walls as a text[] literal>'`, so row-level
security hides every series behind a wall outside the session's scope. A series that is hidden
or does not exist gives `facts: []`.

**Stated limit: one barrier of its own.** For builds the query API is backed by a second,
independent barrier (a database role per build). For `live.latest_value` there is one database
role, `live_reader`, for every wall scope, and the row filter depends on the value the query API
itself sets. A fault in the query API's code could therefore show a live value of another wall.
This is accepted for the demo because the only walled live series is one synthetic mandate mark
per cell, the write side has its own barrier (the tick's walls are checked at ingestion), and
the wall tests cover it (test 20). A production build gives each wall scope its own database
role for the live store. Envelope `kind = "live"`; the one fact:

| Fact field | Value |
|---|---|
| `statement` | `"<series> is <value> <unit> as of <ts> (live)."` |
| `subject` | the row's `subject_class`, `subject_id`; `label` = the series id |
| `values` | `series`, `ts`, `value`, `unit`, `kind`, `seq` |
| `provenance` | `data_product` = the row's `source`; `valid_from` = the date of `ts`; `valid_to` null; `known_at` from the row; `freshness_ok` = the row's `known_at` is at most `LIVE_FRESH_SECONDS` old; `owner`, `quality_score`, `synthetic` from the build's `source_stamp` row of that product, or null if the build has none |
| `live` | `true` |

```json
{ "series": "TICK-INS-GL-0001" }
```

### 6.4 `request_build` - ask for a build for an earlier date

Callers: the agent that holds the session, or `ask-service`. The session's own `tp` does not
matter; the build is asked for the token's `projection` and `wall_scope` and the pair given here.

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `as_of` | date | yes | not after the date of `known_at` |
| `known_at` | timestamp | yes | not in the future |

```json
{ "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z" }
```

The query API asks `opa` (step 11), then calls `POST /v1/build-requests` at `registry-api`
(`api/registry-api.md`, 5.6) with `kind = "requested"`, `time_mode = "fixed"`, the two times,
the token's `projection` and `wall_scope`, and `requested_by` = `person:<the token's sub>`. The
registry keeps the queue and applies the caps; it returns the existing request when the same
pair was already asked for, so calling again is how a caller checks progress. Response 202 while
the build is not live, 200 once it is (not an envelope):

| Field | Type | Meaning |
|---|---|---|
| `request_id` | string | `req_` + 32 hex |
| `status` | string | the registry's request status: `queued`, `claimed`, `done`, `failed`, `refused` |
| `projection`, `wall_scope` | string | from the token |
| `time_pair` | object | `{ "mode": "fixed", "as_of", "known_at" }` |
| `build_id` | string or null | once claimed |
| `refusal_code` | string or null | the registry's `refusal_code`, else its `failure_code`: for example `row_cap_exceeded`, `time_pair_not_allowed`, `publish_test_failed` |
| `audit_ref` | string | id of the `query.opened` event |

```json
{ "request_id": "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918", "status": "queued",
  "projection": "risk", "wall_scope": "eu-m001",
  "time_pair": { "mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z" },
  "build_id": null, "refusal_code": null,
  "audit_ref": "evt_4d5e6f7a8b9c40123d4e5f6a7b8c9d0e" }
```

Errors: 429 `queue_cap_reached` (the person's daily cap of requested builds) and 503
`no_free_slot`, both passed on from the registry; 422 `validation_failed`; 403 `policy_denied`.
Audit: besides the pair of section 4, the event `build.requested` when the registry made a new
request (`fields`: `request_id`, `projection`, `time_mode`); the registry writes that event only
for requests by a service.

### 6.5 `catalog_lookup` - facts about data products

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `kind` | string | yes | `data_product`, `quality`, `freshness`, `lineage`, `glossary_term`, `quality_below_target`, `stale` |
| `product` | string or null | for the first four kinds | a data product id, for example `alternative.esg_scores` |
| `term` | string or null | for `glossary_term` | an ontology term, for example `ifp:Issuer` |

```json
{ "kind": "quality_below_target", "product": null, "term": null }
```

The query API calls `catalog-api-<cell>` with the caller's session token; the catalog filters
its entries by the token's walls. Which route answers which kind: `api/catalog-api.md`, 5.11.
Envelope `kind = "catalog"`, `build = null`,
`time_pair = { "mode": "latest", "as_of": <today>, "known_at": <now> }`,
`withheld = { "items_outside_view": 0, "standing_restriction_notice": false }`. One fact per
entry; `subject.class` is `ifp:DataProduct` (or the term's kind), `provenance.data_product` is
the product id, the other provenance fields are null except `synthetic` (and `freshness_ok`,
which is false: a catalog fact describes no data of a build). The statement is composed by the
query API from the catalog's values, one fixed sentence per kind (for example
`"alternative.esg_scores has a quality score of 0.950 against a target of 0.980."`). The
product named in `product` (first four kinds) and the term (`glossary_term`) are required
there and refused elsewhere (422 `validation_failed`).

| `kind` | `values` of each fact |
|---|---|
| `data_product` | `product`, `family`, `owner`, `residency`, `synthetic`, `contract_version` |
| `quality` | `product`, `score`, `target`, `measured_at` |
| `quality_below_target` | `product`, `score`, `target`, `measured_at` - one fact per product whose latest score is below its target |
| `stale` | `product`, `target_seconds`, `last_loaded_at`, `freshness_ok` - one fact per product whose `freshness_ok` is false (as `freshness`) |
| `freshness` | `product`, `target_seconds`, `last_loaded_at`, `freshness_ok` |
| `lineage` | `product`, `input` - one fact per input product (the catalog's `upstream`, depth 1) |
| `glossary_term` | `term`, `kind`, `label`, `definition`, `domain`, `fibo_iri` |

The catalog's 404 `not_found` (unknown, or outside the session's walls) gives `facts: []`.

## 7. Credentials: what is checked, in one place

| Credential | Checks | Where |
|---|---|---|
| Service assertion | signature, lifetime, audience = own identity, cell, method and path, one use, caller on the allow-list | step 1 |
| Session token | signature and type, lifetime, cell, audience contains own identity, holder = the calling agent or system, kind fits the instance, still open at `session-service` | steps 2 to 4 |
| Keycloak token | never accepted. A request that carries one fails step 2 with 401 `session_invalid` | - |
| Approval token | never accepted | - |

Read from the token and from nowhere else: `wall_scope`, `walls`, `region`, `agent`,
`projection`, `contract`, `tp`, `sub`, `run`. A request body or query string that names any of
them is refused by the schema (422 `validation_failed`).

## 8. Steward mode: `POST /v1/steward/sparql` (Ontop, until branch 54)

Free-form, read-only SPARQL over the record tables in place, for data stewards and compliance
officers. Caller: `oversight-service` with a session token of kind `steward`. Served only while
`STEWARD_ENGINE=ontop` (the default until branch 53); otherwise 404 `not_found`. The Cypher form
that replaces it is section 8.2. Everything in this section, up to 8.1, is Ontop and goes in
branch 54.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `query` | string | yes | 1 to 8000 characters; `SELECT` or `ASK` only |
| `all_walls` | boolean | yes | true = send to the all-walls endpoint |
| `limit` | integer | no (default 200) | 1 to `STEWARD_ROW_LIMIT` |

```json
{ "query": "PREFIX ifp: <https://ifp.example/ontology#> SELECT ?f ?n WHERE { ?f a ifp:Fund ; ifp:name ?n } LIMIT 10",
  "all_walls": false, "limit": 200 }
```

Steps 1 to 6 of section 4 apply, then:

| Step | On failure |
|---|---|
| the query parses as SPARQL and is a `SELECT` or `ASK`; no update form, no `SERVICE`, no path of unknown length | 422 `query_not_allowed` |
| `all_walls` true: the token has `all_walls = true`, a basis in `flags.all_walls_basis`, and `flags.all_walls_exp` in the future | 403 `all_walls_not_approved` |
| `opa`, `ifp/query/allow` with `request.kind = "steward_sparql"` | 403 `policy_denied` |
| the query is sent to `ontop-steward` (rows behind no wall) or `ontop-steward-allwalls` (every row), until branch 54: `POST /v1/sparql` (`api/ontop-supervisor.md`, 6.1) with `query` and `timeout_seconds`, no `build_id`, the assertion and the session token. The supervisor repeats the checks of `tokens.md`, 3.3, lines 9 and 10 | the supervisor's error is passed on unchanged, except 422 `sparql_rejected`, which becomes 422 `query_not_allowed`; not reachable: 503 `ontop_steward_unavailable` (until branch 54) |
| restrictions (`GET /v1/restrictions` at the registry): in a session that is not all-walls, every row with a value that is the address of a restricted entity (`https://ifp.example/id/<class>/<id>`) is removed. An all-walls session sees every row of the cell | 503 `registry_api_unavailable` |

Response 200: a signed envelope, `signer = "steward-query"`, `kind = "graph"`, with these
differences from section 5.1: `operation = { "contract": "steward", "name": "sparql",
"template_version": "free-form", "surface": "rest" }`; `build = null`; `time_pair` as in 6.5;
`withheld.items_outside_view = 0`; one fact per result row with `statement =
"Row <n> of a steward query."`, `subject = { "class": null, "id": null, "label": null }`,
`values` = variable name to value (every value a string or null), and every provenance field
null. `truncated` is true when `limit` cut the result. An `ASK` gives one fact with
`values = { "result": "true" }` or `"false"`.

The query text is the encrypted payload of `query.opened` (kind `parameters`); `operation` is
`steward/sparql`, `fields.kind` is `steward_sparql`.

### 8.1 `GET /v1/steward/restrictions`

The restriction list, for the compliance screen. Caller: `oversight-service` with a steward
session token whose `flags.oversight` is true (the person is a compliance officer). Without the
flag: 403 `oversight_session_required`, checked here after step 3 and again by the policy
(step 11). `oversight-service` has its own role gate in front; this is the second barrier. Query parameter: `state` = `active` (default) or `all` (with removed entries).
Steps 1 to 6, 11 and 16 of section 4 apply (`request.kind = "restriction_list"`, operation
`restriction_list`). The answer is the registry's (`GET /v1/restrictions`,
`api/registry-api.md`, 5.4), unchanged and unsigned, plus `audit_ref` (the `query.opened`
event):

```json
{ "items": [ { "restriction_id": "rst_3c2b1a0f9e8d4c7b6a5f4e3d2c1b0a9f",
               "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" },
                             { "class": "ifp:Instrument", "id": "INS-GL-0042" } ],
               "reason_code": "inside_information", "added_at": "2026-12-21T10:05:49Z",
               "added_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
               "add_approved_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
               "removed_at": null, "removed_by": null, "remove_approved_by": null } ],
  "next_cursor": null,
  "last_restriction_change_at": "2026-12-21T10:05:49Z",
  "audit_ref": "evt_5e6f7a8b9c0d41234e5f6a7b8c9d0e1f" }
```

This path shows restricted entities. `oversight-service` calls it only for a person whose role
has `oversight: true` (`api/oversight-service.md`); the session token has no claim for that
role, so this instance cannot check it again.

This path is the same on both engines.

### 8.2 `POST /v1/steward/cypher` - free-form read-only Cypher on the steward copies

Free-form, read-only Cypher for the same people (named compliance roles and approved all-walls
stewards, decision Q3 part 2), over the two **steward copies** of the record: the `steward_ro`
copy (rows behind no wall and no quarantine, today's `steward_ro` view) on `neo4j-steward-a` and
`neo4j-steward-b`, and the all-walls copy (every row and the quarantine) on
`neo4j-steward-allwalls-a` and `neo4j-steward-allwalls-b` (`api/neo4j-supervisor.md`, steward
mode; no GDS there). Caller: `oversight-service` with a session token of kind `steward`. Served
only while `STEWARD_ENGINE=neo4j` (branch 46 in a test project; branch 53 in the default start);
otherwise 404 `not_found`. Agents never reach this route.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `query` | string | yes | 1 to 8000 characters of Cypher |
| `all_walls` | boolean | yes | true = the all-walls copy |
| `limit` | integer | no (default 200) | 1 to `STEWARD_ROW_LIMIT` |

```json
{ "query": "MATCH (f:Fund) RETURN f.id AS fund, f.name AS name ORDER BY fund LIMIT 10",
  "all_walls": false, "limit": 200 }
```

Steps 1 to 6 of section 4 apply, then:

| Step | On failure |
|---|---|
| `all_walls` true: the token has `all_walls = true`, a basis in `flags.all_walls_basis`, and `flags.all_walls_exp` in the future | 403 `all_walls_not_approved` |
| `opa`, `ifp/query/allow` with `request.kind = "steward_cypher"` | 403 `policy_denied` |
| **pick the instance**: `GET /v1/status` (assertion only) on both instances of the chosen copy (`STEWARD_NEO4J_URLS` or `STEWARD_ALLWALLS_NEO4J_URLS`), on every request, never cached. The query goes to the instance whose `state` is `ready` with the newer `load_stamp.loaded_at`. The other (older copy, or `draining`, `loading`) gets no new query: it drains (its running queries end within the transaction timeout) and is reloaded at the next ingest batch | neither ready: 503 `steward_copy_unavailable` |
| `POST /v1/cypher` on that instance with `query`, `timeout_seconds` = `QUERY_TIMEOUT_SECONDS`, `row_limit` = `limit` + 1, the assertion (audience = that instance's identity) and the session token. The supervisor parses the text against a closed clause list, requires EXPLAIN type `r`, runs a READ transaction on the database `neo4j`, and repeats the checks of `tokens.md`, 3.3, lines 9 and 10 | 422 `cypher_rejected` becomes 422 `query_not_allowed`; the supervisor's 403 codes are passed on unchanged; 504 `query_timeout`; not reachable: 503 `steward_copy_unavailable` |
| **the result rule** (below) | 503 `registry_api_unavailable` |

**The result rule.** steward-query already reads the restriction list (`GET /v1/restrictions`
at the registry). It is applied here, not in the supervisor:

1. In a session that is not all-walls, the restriction check runs first, on the typed values the
   supervisor returned (`api/neo4j-supervisor.md`, 6.2), recursively: a row is removed when any
   node's `id`, any relationship's `start` or `end`, any node of a path, any item of a list (at any
   depth), any value of a map or of a node's or relationship's `properties`, or any plain string
   value equals a restricted id. "Restricted" here is the restriction list expanded to dependants
   (drawing 07). A steward copy has no staging schema, so the expansion of 4.3, step 2 cannot run on
   it as written; until the owner decides where it runs (open point, delivery plan branch 41),
   branch 46 applies the entities of the restriction list as they stand and records the expansion
   as an expected failure. Removed rows are not counted.
2. Then every value of the rows left is flattened to a string: a node as its `id` and its properties
   (`"<id> {<key>: <value>, ...}"`, keys sorted), a relationship as its type, the `id`s of its two
   ends and its properties, a path as the `id`s of its nodes in order, a list as its items, a
   number as text (a scaled decimal stays the stored integer: the copy has no compiled template to
   say its scale*), null as null.
3. An all-walls session sees every row of the copy, restricted entities included. Only the
   all-walls copy, behind the two-person approval or a compliance role, shows them; a data
   steward never sees a restricted entity.

Known limit: an id hidden by a string function (`substring(n.id, 0, 7) + '...'`, `toLower`) is
not recognised and passes the filter, as `STR()` does on today's steward route (until branch 54).
It is stated, not fixed.

Response 200: a signed envelope as in section 8 (`signer = "steward-query"`, `kind = "graph"`,
`build = null`, `engine` = `{ "name": "neo4j", "version": "5.26.35", "gds": null, "slot":
"<instance identity>", "seed": null }`), with `operation = { "contract": "steward", "name":
"cypher", "template_version": "free-form", "surface": "rest" }`. The **copy's load time** is shown
with every answer: `time_pair = { "mode": "latest", "as_of": <the date of
load_stamp.loaded_at>, "known_at": <load_stamp.loaded_at> }`. The current slice was frozen at
load, so rows that became valid since are missing until the next load. One fact per row, `values`
= column name to the flattened string, `statement = "Row <n> of a steward query."`, every
provenance field null, `marks: []`. `truncated` is true when `limit` cut the result.

The query text is the encrypted payload of `query.opened` (kind `parameters`): the Cypher text
goes to `audit-service` only, never to a log (the Neo4j query log is off on every instance).
`operation` is `steward/cypher`, `fields.kind` is `steward_cypher`.

## 9. Cross-region mode

Caller: `xregion-broker`, with a session token of kind `xregion` (`flags.aggregate_only` true).
Path: `POST /v1/<contract>/<operation>`. Section 4 applies in full, with these extra rules:

| Rule | On failure |
|---|---|
| the compiled template has `aggregate: true` | 403 `aggregate_only` |
| every parameter of the template is of type `enum` or `boolean` | 403 `aggregate_only` |
| the session has asked for fewer than `caps.xregion_queries_per_session` (3) totals (counted in memory per `sid`) | 429 `xregion_budget_exhausted` |
| every result row carries the integer column `group_size`; a row with `group_size` below `caps.xregion_min_group_size` (5) is dropped and not counted | - |
| a template marked aggregate that returns a row without `group_size` | 500 `internal_error`; nothing is returned |
| a row of a total holds a value of an `enum` column that is not in the column's `values`, or any value that is an address (an IRI). This check also runs in an ordinary session | 500 `internal_error`; nothing is returned |

Both numbers are read from `generated/policy/data.json` (`caps`); there is no setting for them.

**Engine.** `xregion-query` runs only the aggregate templates, which read the Risk builds
(`holding_totals` of the contract `risk`). It has its own `QUERY_ENGINE_RISK`, switched to `neo4j`
in the same branch as `query-api`'s (branch 49), so a total is never computed on one engine in
one cell and on the other engine in an ordinary session. On `neo4j` the aggregate rules are
checked by the compiler on the Cypher (`generated-layout.md`, 4.4) and every row is checked here
again as above. Aggregate templates are look-ups (kind `graph`): no `$deny`, no lock.

Envelope `kind = "aggregate"`, `signer = "xregion-query"`, `run_id = null`, `origin = null`;
every fact has `values.group_size`. A total whose every group is too small is an envelope with `facts: []`.
A fact of a total names no entity and no record, here and in an ordinary session alike:
`subject.class` and `subject.id` are null, no value is an entity, and the provenance has no
data product, owner, dates or quality score (`generated-layout.md`, 4.4). A total carries no
free text either: its columns are numbers, booleans and texts of closed lists that the
template states (`values`), and the label is made of such texts only. So nothing that crosses
to the other cell names a walled entity or one record, by an id or in words.
Platform operations are not served. In an ordinary session (agents instance, inside one cell)
the same operation is served like any other and returns every group: the person is entitled to
the single records there.

### 9.1 The home side: `POST /v1/<contract>/<operation>/other-region`

Served by the agents instance, for every operation of the contract whose template has
`aggregate: true`; as an MCP tool it is named `<operation>__other_region`. The body is the
operation's parameters. The other half of this exchange is `api/xregion-broker.md`, section 7.

1. Steps 1 to 8 and 11 of section 4 (`request.kind = "other_region"`; no build of this cell
   is read; `query.opened` has `operation` = `<contract>/<operation>/other-region`).
2. `POST /v1/aggregate` at `xregion-broker` with the assertion and the caller's session token:
   `{ "contract", "operation", "parameters" }`. The broker's errors are passed on unchanged.
3. The remote envelope is checked: signature valid with the remote cell's key
   (`GET /v1/keys/{cell}/envelope` at the broker, fetched once and pinned), `kind` is
   `aggregate`, `signer` is `xregion-query`, every fact has an integer `values.group_size` of at
   least `caps.xregion_min_group_size`, every fact has `subject.class` and `subject.id` null,
   and every value of an `enum` column is in the `values` of the home side's own compiled
   template (both cells run the same release). Otherwise 502 `xregion_remote_invalid`: the
   remote cell must already have dropped every smaller group and every row outside the closed
   lists, so such a fact here is a fault of the other side, and nothing of that envelope is
   used.
4. A home envelope is built and signed as the broker's contract lays down: `kind = "aggregate"`,
   `signer = "query-api"`, the home `session_id`, `run_id` and `audit_ref`,
   `operation.name` = `<operation>/other-region`, `build` = the remote envelope's with
   `resident = true`, facts renumbered, and `origin` naming the remote cell, envelope and audit
   reference.
5. Step 16.

## 10. Audit events it writes

Sent with `AuditClient` to `POST /v1/events` at `audit-service` (`api/audit-service.md`, 5.1
and section 6), with the assertion and the caller's session token; closed events need the
assertion only. The session ids (`session_id`, `run_id`, `turn_id`, `conversation_id`,
`wall_scope`, `actor`) are taken by the audit service from the session token.

| Event | When | Outcome | What it carries |
|---|---|---|---|
| `release.loaded` | at every start (assertion only) | `ok` | `fields`: `release`, `ontology_version`, `compiler_version`, `parts`, `contract_versions` |
| `call.refused` | steps 1 to 5 fail (assertion only) | `refused` | `reason_code`; `fields`: `caller`, `path`, `method` |
| `query.opened` | step 6, before any data is read | `ok` | `ids`: `operation` = `<contract>/<operation>`; `fields`: `surface`, `caller`, `instance`; payload kind `parameters` (json: the request body) |
| `query.closed` | step 16, or at any refusal after step 6 | `ok`, `refused` or `error` | `pair_of` = the opened event; `ids`: `build_id`, `decision_id` (each when known); `reason_code`; `fields`: `envelope_id` (null when none was made), `kind`, `fact_count`, `truncated`, `template_version`, `duration_ms`, `standing_restriction_notice`; payload kind `envelope` (json: the signed envelope, when there is one), with `subjects` = `data_subject:<Class>/<id>` for every entity in the facts whose class the ontology marks as describing a person |
| `build.requested` | `request_build`, when the registry made a new request | `ok` | `fields`: `request_id`, `projection`, `time_mode` |

For the home side of a cross-region total (9.1) `query.closed` also carries `fields`:
`origin_cell`, `origin_envelope_id`, `origin_audit_ref`.

From branch 45, `query.closed` of an operation that went through a slot also carries `fields`
for the receipt (`api/audit-service.md`): `engine` (`ontop` until branch 54, or `neo4j`),
`engine_version`, `gds_version` (null for Ontop, until branch 54), `slot_identity`, `seed` (the build's FastRP
seed, or null), `completion_state` (`complete`, `stopped`, or null for a look-up or an
algorithm), `steps_reached` (or null), and `caps` (`{ "budget_seconds", "node_cap", "size_rule" }`
of the compiled template; null members where they do not apply). A refused algorithm records the
reason code (`algorithm_busy`, `algorithm_too_large`, `operation_budget_spent`,
`derived_withheld`, `graph_call_cap_reached`). The deny list is never in a field or a payload;
the request body in the payload of `query.opened` is the caller's, which never holds it.

No field ever holds a parameter value, a fact value or query text; those travel only as
encrypted payloads.

## 11. Calls it makes

| Callee | What | Credential | When |
|---|---|---|---|
| `session-service` | `GET /v1/sessions/{sid}/state` | assertion | step 4, every request |
| `opa` | `POST /v1/data/ifp/query` | assertion | step 11 |
| `registry-api` | `POST /v1/builds/resolve` (build, slots, restricted entities, standing notice); `GET /v1/restrictions`; `POST /v1/build-requests`; `POST /v1/builds/restricted-membership` (yes or no per build, from branch 45) (`api/registry-api.md`) | assertion | step 9; step 14 without a build, `restriction_check`, steward mode; `request_build`; the embedding check (4.3) and `restriction_check` of derived facts (5.5) |
| `neo4j-slot-<nn>` | `POST /v1/run`: the template id, the build id, bound parameters and (traversals, algorithms) the deny list (`api/neo4j-supervisor.md`); the assertion's `aud` is the build's `graph_slot_identity` | assertion + session | step 13, engine `neo4j` (allowed calls 103 to 105) |
| `neo4j-steward-a`, `-b`, `neo4j-steward-allwalls-a`, `-b` | `GET /v1/status` (assertion only); `POST /v1/cypher` | assertion + session | section 8.2 (allowed calls 107, 108) |
| `audit-service` | `POST /v1/events`: events of section 10 (`api/audit-service.md`) | assertion + session; closed events assertion only | steps 6 and 16 |
| `ontop-slot-<nn>` (until branch 54) | `POST /v1/sparql`: the filled-in SPARQL, and the `ASK` probe (`api/ontop-supervisor.md`); the assertion's `aud` is the build's `slot_identity` | assertion + session | steps 12 and 13, engine `ontop` |
| `serving-db` | SQL probe; `chunk`, `tick_slice`, `source_stamp`, `withheld_count`, `build_identity` of one build, as `r_<hex>`; the deny expansion on the build's staging tables; the algorithm lock on a dedicated connection (4.4) | the build's own reader | steps 12, 12a and 13 |
| `embedding` | embed the search text (`api/embedding.md`) | none | `semantic_search` |
| `live-db` | `live.latest_value` as `live_reader` under row-level security | database password | `latest_value` |
| `catalog-api` | `GET /v1/products`, `/v1/products/{id}`, `/v1/products/{id}/lineage`, `/v1/glossary`, `/v1/glossary/{term}` (`api/catalog-api.md`, 5.11) | assertion + session | `catalog_lookup` |
| `ontop-steward`, `ontop-steward-allwalls` (until branch 54) | `POST /v1/sparql` | assertion + session | steward mode, `STEWARD_ENGINE=ontop` |
| `xregion-broker` | `POST /v1/aggregate`; `GET /v1/keys/{cell}/envelope` (`api/xregion-broker.md`) | assertion + session; assertion | section 9.1 |

## 12. Data it owns

None. It owns no table and writes no file. It reads `BUILD_CREDS_DIR/<build_id>.json`
(`tokens.md`, section 6) and holds its envelope key.

## 13. Failure behaviour

| What is down | What the query API does |
|---|---|
| `session-service` | refuses every request: 503 `session_state_unavailable` |
| `audit-service` | refuses every request: 503 `audit_unavailable`. Nothing is read |
| `opa` | refuses every request: 503 `policy_unavailable` |
| `registry-api` | refuses every request that needs a build or the restriction list: 503 `registry_api_unavailable` |
| the build's slot, `serving-db`, or the credential file | 503 `build_unavailable` for that build only; other builds are served |
| the cell's algorithm lock held by another algorithm | 429 `algorithm_busy` after 3 s for algorithms only; look-ups and traversals are served |
| both instances of a steward copy (engine `neo4j`) | 503 `steward_copy_unavailable` for that copy only |
| `embedding`, `live-db`, `catalog-api` | only the operation that needs it: 503 `embedding_unavailable`, `live_db_unavailable`, `catalog_api_unavailable` |
| the audit service fails between step 6 and step 16 | 503 `audit_unavailable`; the envelope is dropped. The opened event without its pair is a finding of the audit verify command |
| own restart | nothing is lost; no state is kept between requests |

It never falls back to another build, another slot, another engine, an older build, or an
unfiltered answer.

## 14. Test plan

Unit tests run in the image's `test` target against fakes of every callee and a PostgreSQL test
container that holds two small build schemas. Barrier cases are repeated in the running stack by
`wall-tests` and by the hostile agent.

| # | Case | Expected |
|---|---|---|
| 1 | happy path, REST: `risk-q2` as `agent-risk-m001` in `eu-m001` | 200; envelope verifies; 1 fact, `weight_pct` `"4.5"`; `query.opened` then `query.closed` |
| 2 | happy path, MCP: the same through `tools/call`; `tools/list` | body identical to case 1 except the fields the parity rule names; the tool list equals the generated file |
| 3 | parity: for every contract, REST operation names = tool names and the schemas are equal | pass |
| 4 | every test question of `demo-world.md`, section 8, in its scope | the expected facts, and no other fact values |
| 5 | assertion: missing, replayed, wrong audience, other cell, `wall-tests` identity | the codes of `tokens.md`, 1.2; `call.refused` |
| 6 | session token: missing; bad signature; expired; other cell; audience without `query-api` (a steward token) | 401, 401, 401, 403 `wrong_cell`, 403 `session_wrong_audience` |
| 7 | holder: `agent-client-m001` presents a token whose holder is `agent-risk-m001` | 403 `session_holder_mismatch` |
| 8 | closed session: the same token after `ask-service` closed it; `session-service` stopped | 401 `session_closed`; 503 `session_state_unavailable` |
| 9 | another contract: a risk token calls `/v1/client/mandate_client`, and the tool list of `/mcp/client` | 404 `not_found` both |
| 10 | a request body that names `wall_scope`, `region`, `build_id` or an unknown field | 422 `validation_failed`; no query is built |
| 11 | encoder attacks: an entity id with a quote, a space, `>`; a string with a line break; SPARQL fragments (until branch 54) and Cypher fragments (`'}) MATCH (n) DETACH DELETE n //`, `$deny`, `{`, a backtick) in every parameter type; on `neo4j` also a value that passes its encoder but holds quotes and braces | 422 `validation_failed`; the slot receives nothing. A valid value with quotes and braces reaches the Neo4j slot only as a bound parameter, and the compiled query is unchanged (branch 45) |
| 12 | wall: in scope `eu-m001`, ask for the portfolio of `M-EU-002`; search for the `M-EU-002` marker text | `facts: []`; no `WALLMARK-MEU002-` string anywhere in the envelope |
| 13 | identity probe: registry points the pair at a build of another wall scope; the build schema's `build_identity` row is altered. On `neo4j` (branch 45, a fixture build): only the SQL probe runs (no call to the slot before step 13); a slot whose `:Build` node differs from the expected values | 409 `build_identity_mismatch`; alarm log line; `query.closed` with `outcome = "error"`; no facts. On `neo4j` the `:Build` match returns no row and the supervisor answers 409 `build_identity_mismatch` (its check 7) or no row; never rows of the other build |
| 14 | no build: fixed time pair without a build; `latest` with no live build; credential file removed; slot stopped | 409 `no_build_for_time_pair`; 503 `build_unavailable` (three times) |
| 15 | stale build: `built_at` older than `max_build_age_hours` | 409 `build_too_stale` |
| 16 | policy: `opa` says no; `opa` stopped | 403 `policy_denied`; 503 `policy_unavailable` |
| 17 | audit: service stopped before the request; stopped after `query.opened`; a refused request (unknown parameter) | 503 `audit_unavailable` both, no envelope leaves; one `query.opened` and one `query.closed` with `outcome = "refused"` |
| 18 | restriction (case P5): before; after the restriction; after its removal | 2 facts; 0 facts and `standing_restriction_notice` true, no count of removed facts; 2 facts and the notice still true |
| 19 | restriction and search: "Halcyon Robotics" after the restriction, in a risk build and in a client build | no chunk whose `refs` hold `ISS-GL-0042` or `INS-GL-0042`: not the issuer's or instrument's own chunk, not the chunk of the holding in that instrument, not the chunk of the engagement `ENG-EU-0001`; a stored search fact with such `refs` is listed by `restriction_check` |
| 20 | `latest_value`: `TICK-INS-GL-0001`; `MARK-PRT-EU-M001` in `eu-m001` and in `eu-public`; with a fixed time pair | 1 live fact; 1 fact and `facts: []`; 409 `live_needs_latest` |
| 21 | `series_at`: `EOD-INS-GL-0001`, limit 1 | value `"48.20"`, unit `EUR`, date `2026-12-18` |
| 22 | `catalog_lookup`: `quality_below_target`; `data_product` with a walled product in scope `eu-public` | 1 fact: `alternative.esg_scores`, `0.950`, `0.980`, `build` null; `facts: []` |
| 23 | `request_build`: first call; same pair again; over the daily cap; no free slot; future `known_at`; by `ask-service`; once the build is live | 202 `queued` and `build.requested`; same `request_id`, no second event; 429 `queue_cap_reached`; 503 `no_free_slot`; 422; 202; 200 with `status` `done` |
| 24 | point in time (case P1): `risk-q2` on builds of the three time pairs | `4.0`, `4.2`, `4.5` as `demo-world.md`, 7.2 |
| 25 | truncation: a template with `limit` 2 over 3 rows | 2 facts, `truncated` true |
| 26 | `restriction_check`: by `ask-service` with stored envelopes; by an agent; an envelope with a broken signature; an envelope of another wall scope | the restricted fact ids; 403 `caller_not_allowed`; 422 `envelope_invalid`; 403 `envelope_foreign_session` |
| 27 | systems instance: sample system calls its two operations; a third operation of `ops`; an agent token; a walled scope cannot be obtained | 200 twice; 404; 403 `session_kind_not_allowed`; (refused by `session-service`) |
| 28 | steward instance, SPARQL (until branch 54): steward query not all-walls; `all_walls` without the claim; an `INSERT`; a `SERVICE` clause; an agent as caller. Cypher (`STEWARD_ENGINE=neo4j`, branch 46 in a test project, branch 53 on the default start): a query not all-walls; `all_walls` without the claim; `CREATE`, `MERGE`, `SET`, `DELETE`, `CALL db.labels()`, `SHOW TRANSACTIONS`, `USE system MATCH (n) RETURN n`; an agent as caller; the other path (`/v1/steward/sparql` with `neo4j`, `/v1/steward/cypher` with `ontop`); the answer's `time_pair` | 200 with rows behind no wall only; 403 `all_walls_not_approved`; 422 `query_not_allowed` each time (nothing reaches Neo4j); 403 `caller_not_allowed`; 404 `not_found`; `known_at` equals the serving instance's `load_stamp.loaded_at` |
| 29 | xregion instance: an aggregate template with groups of 3 and 7 members; a non-aggregate template; a fourth total in one session | only the group of 7; 403 `aggregate_only`; 429 `xregion_budget_exhausted` |
| 31 | steward restrictions: list after case P5 with `carl.compliance`'s session; by `query-api` (agents instance); **barrier**: with the session of `stella.steward` (a data steward, `flags.oversight` false). Cypher result rule (branch 46): after P5, `stella.steward` (not all-walls) asks `MATCH (i:Issuer) RETURN i`, `MATCH (h:Holding)-[r]->(x) RETURN r`, a path through `ISS-GL-0042`, and `RETURN 'ISS-GL-0042' AS v`; an approved all-walls session asks the first | the restriction with both entities; 404 `not_found`; 403 `oversight_session_required`, no entity returned. Cypher: no row holds `ISS-GL-0042` or `INS-GL-0042` as a node, a relationship end, a path node or a string value; the all-walls session sees the issuer. The known limit (`substring(i.id, 0, 11)`) is a row that passes, recorded as the stated limit |
| 32 | other-region: the home envelope; a remote envelope with a group below the minimum; a broker error | `signer` `query-api`, `build.resident` true, `origin` filled; 502 `xregion_remote_invalid`; passed on unchanged |
| 33 | `restriction_check` with an envelope of kind `catalog` (`build` null) and with a home envelope of a cross-region total (`origin` not null) | 200; neither is refused; none of their facts is listed |
| 34 | **the reserved fall-back** (Ontop, until branch 54; the case goes in 54): `risk/fund_holding_weight` for `risk-q2` with `QUERY_ENGINE=ontop` and with `QUERY_ENGINE=translated_sql` | the same facts, values and provenance; with `translated_sql` and a wrong build id bound, no row and 409 `build_identity_mismatch` |
| 35 | (Ontop, until branch 54; goes in 54) `QUERY_ENGINE=translated_sql` with a graph template that has no `translated_sql` member | the instance does not start (exit 2) |
| 36 | decimals: `risk-q2` and `trading-q2`; `risk-slice`; a slot that returns `4.50` for a column of scale 1. On `neo4j` (branch 45 on a fixture, branch 49 live): the slot returns `45` for `weight_pct` (scale 1) and `-12` for an exposure (scale 2); the decimal parameter `"3.0"` against `weight_pct` is bound as `30`; a decimal parameter beyond the int64 range at its scale | `weight_pct` is `"4.5"`; the close is `"48.20"`; changes `"-0.12"` and `"0.00"`; `"4.5"`; on `neo4j` the same strings; 422 `validation_failed` for the last |
| 37 | a total, `holding_totals`, in an ordinary session and in a cross-region session | every fact has `subject.class` and `subject.id` null, the label `Weight band large` or `Weight band other`, no entity value, and a provenance without data product and dates |
| 38 | the slice: `factor_exposure_changes` for `PRT-EU-M001` in `eu-m001` | 8 facts in the order of `demo-world.md`, 7.3: MOMENTUM `-0.12` first, TERM `0.00` last |
| 39 | **barrier**: a test template marked aggregate whose query returns a group label outside its `values` (a client name); one that returns an address | 500 `internal_error` both, in an ordinary and in a cross-region session; no envelope. On the home side a remote envelope with such a label, or with a `subject.id`, is refused: 502 `xregion_remote_invalid` |
| 40 | a `dateTime` column for which the slot returns `2026-12-18T06:00:00+00:00`; a computed decimal for which it returns `37.40000000000000000000`, scale 2. On `neo4j`: a `dateTime` returned as a Neo4j zoned date-time in UTC; a computed `sum` of two scale-2 properties returned as `3740` | `"2026-12-18T06:00:00Z"`; `"37.40"`; on `neo4j` the same two strings |
| 30 | logs and audit fields hold no parameter value, fact value or query text | pass |
| 41 | (branch 45, platform traversal template on a fixture build) a reach that ends within the budget; one stopped by a 1-second test budget; one stopped by its `node_cap` | `kind` `traversal`, `completion.state` `complete`; `stopped`, `reason` `budget`, `steps_reached` N, the last fact "Stopped at the budget, N steps reached."; `stopped`, `reason` `node_cap` |
| 42 | (branch 45, platform algorithm template) communities on the fixture; the count query above the size rule; an algorithm over a 1-second test budget | facts marked `derived`, communities named by the smallest member id, `provenance.walls` the union of the inputs' walls; 413 `algorithm_too_large` (no projection made); 409 `operation_budget_spent`, no fact |
| 43 | **barrier**, the lock across instances (branch 45 at L3): two algorithms at once from `query-api` and `systems-query` (and `xregion-query` holding the lock); the first finishes; the instance holding the lock is killed | the second waits up to 3 s, then 429 `algorithm_busy`; after the first, the next is served; the killed instance's lock is gone with its connection |
| 44 | `derived_withheld` (branch 45 on a fixture, branch 48 live): an embedding similarity on a build whose membership holds an entity restricted now; after the restriction is removed; a neighbour similarity, a reach and communities on the same build while restricted | 409 `derived_withheld`; 200; 200 each, with no fact naming the restricted entity or its dependants |
| 45 | `restriction_check` of a retired build (branch 45): a stored envelope with an embedding fact of a build since retired, after a restriction of an entity that build held; a fact marked `derived` issued before the restriction; one issued after it; an envelope whose build has no membership record | the embedding fact listed; the earlier derived fact listed; the later one not; its derived facts listed (fail closed) |
| 46 | engine switch (branch 45; the case goes in 54): every `QUERY_ENGINE_<CONTRACT>` `ontop` (until branch 54); one contract on `neo4j` with a fixture Cypher version of the slice template; `QUERY_ENGINE_RISK=neo4j` with a risk template whose `engines` lacks `neo4j`; a value `mongo` | the slice check, JFB-06 and `slice_browser.sh` as before; the same facts on both engines (the parity harness); the instance does not start (exit 2, `template_engine_missing`) twice |
| 47 | **barrier**, the deny list (branch 45): after runs of traversals and algorithms with a restriction in force | no restricted id in the query API's logs, in any audit field or payload, or in an envelope; the slot received it in `deny` only (the slot's own log test is `neo4j-supervisor.md`) |
| 48 | the call caps (branch 45): `caps.graph_calls_per_session` + 1 traversals in one session; `caps.algorithm_calls_per_person_per_hour` + 1 algorithms by one person across sessions | the last one 429 `graph_call_cap_reached`, before any slot call |
| 49 | a look-up on `neo4j` with `deny` | the query API never sends `deny` with a look-up; a look-up keeps the output filter (case 18 passes on `neo4j`) |
| 50 | steward instance choice (branch 46): `a` ready with an older load stamp and `b` ready with a newer one; `b` draining; neither ready | the query goes to `b`; to `a`; 503 `steward_copy_unavailable` |

## Choices made here

- Every credentialed request writes one `query.opened` / `query.closed` pair; `query.opened` is
  written before parameter checks, policy and data access, and its id is the envelope's
  `audit_ref`. Credential failures are `call.refused`.
- The policy decision is asked after the build is found, so the build's identity is part of what
  `opa` checks; the build id and the decision id are recorded on `query.closed`.
- The identity probe runs in both forms: SQL for every operation that reads a build, plus the
  SPARQL `ASK` when the operation goes through an Ontop slot (until branch 54). On the engine
  `neo4j` the `:Build` match inside every compiled query takes the place of the `ASK`.
- The restricted entities and the session state are read on every request, never cached. For
  an operation on a build they arrive with the registry's answer that names the build.
- An entity value matches a restriction by id (business ids are unique across classes).
- Codes added here: `session_kind_not_allowed`, `no_build_for_time_pair`, `build_too_stale`,
  `query_timeout`, `query_not_allowed`, `aggregate_only`. Used from other files:
  `xregion_budget_exhausted`, `xregion_remote_invalid`.
- No live build for `latest` is 503 `build_unavailable`; no build for a fixed pair is 409
  `no_build_for_time_pair`, because the caller can cure that one with `request_build`.
- A hidden or absent live series gives `facts: []` (as `demo-world.md` expects); it does not
  reveal which of the two it is.
- `request_build` returns a plain status document, not an envelope, and is idempotent per time
  pair; calling it again is how progress is checked.
- The restriction list for the compliance screen is served by the steward instance, because only
  query API instances may read it at the registry.
- The home side of a cross-region total is its own path (`.../other-region`); the remote total is
  checked and signed again as a home envelope.
- `restriction_check` is a platform path for `ask-service`, not an agent tool: it lets stored
  answers be reopened under today's restrictions without giving anyone else the restriction list.
- Steward envelopes have no build and no provenance; rows of a session that is not all-walls
  still pass the restriction filter.
- Aggregate templates expose their group size in a column named `group_size`.
- MCP refusals after the credential checks are tool results with `isError: true` that carry the
  platform error object and the HTTP status the REST surface would have used.
- The metadata document for MCP lists no authorization server; the host-name check of the MCP
  library is switched off (`MCP_ALLOWED_HOSTS=*`) because no browser can reach the service.
- Values of `numeric(20,8)` columns (`series_at`, `latest_value`) are written with at least two
  decimal places; a decimal of a graph template is written with the fixed scale of its column.
- A chunk is removed when any entity it references is restricted; a search fact lists these
  entities in `values.refs`.
- A total names no entity and carries no record provenance. Its columns are numbers, booleans
  and texts of closed lists; a value outside its list ends the request (500), and the home
  side refuses such a remote envelope.
- The group-size floor and the totals per cross-region session come from `policy/caps.yaml`
  only. A remote total with a group below the floor is refused whole (502
  `xregion_remote_invalid`), not trimmed.
- `restriction_check` skips the scope check for envelopes without a build and for totals from
  the other cell.
- `QUERY_ENGINE` (until branch 54) reserves the fall-back to SQL translated at build time; the
  default is `ontop` (until branch 54).
- (Branch 41, drawing 07) The engine is switched per contract, not per agent or per instance,
  because `sys-sample-dashboard` reads the Ops build and `holding_totals` reads the Risk builds;
  the setting name upper-cases the contract id and writes `-` as `_`
  (`QUERY_ENGINE_SYS_SAMPLE_DASHBOARD`). There is never a fall-back from one engine to the other.
- (Branch 41) Traversals and algorithms are the only kinds that get the deny list on their input;
  look-ups keep the output filter and today's semantics, so a total keeps restricted entities
  unnamed as before.
- (Branch 41) The deny expansion runs on staging as the build's reader, so the expanded list
  never leaves the query API except inside the one `/v1/run` call; it is never logged, stored or
  audited.
- (Branch 41) The algorithm lock is a transaction-scoped advisory lock on a dedicated connection
  of the build's reader in `serving-db`: no new role and no new store; a crashed holder frees it.
  It is released only after the supervisor's answer, so it is held up to about 30 s (budget 20 s,
  margin 5 s, GDS's measured lag up to about 5 s).
- (Branch 41) A stopped traversal is returned with its levels and an extra fact that says so; an
  algorithm over its budget is a refusal (409), because GDS returns nothing partial.
- (Branch 41) The per-session and per-person call caps are counted in memory per instance, as
  the cross-region totals are; a restart forgets them. Their values are proposed (4 per session,
  30 algorithms per person per hour) and wait for the owner.
- (Branch 41) `restriction_check` judges derived facts of retired builds by the registry's
  membership record; a build without a record is treated as holding a restricted entity. A fact
  marked `derived` only is withheld when it was made before the cell's last restriction change,
  which over-withholds rather than reveal which restriction is meant.
- (Branch 41) The steward route on Neo4j chooses its instance per request from the two
  supervisors' status routes (the ready one with the newer load stamp); no registry row or file
  holds an "active" pointer. The result rule stays in steward-query, which already reads the
  restriction list. The copy's load time is the envelope's time pair.
- (Branch 41) Codes added here: `derived_withheld`, `algorithm_busy`, `algorithm_too_large`,
  `operation_budget_spent`, `graph_call_cap_reached`, `steward_copy_unavailable`.
- The live store has one barrier of its own for walls; this is a stated limit of the demo.
- (Branch 26) `catalog_lookup` has the kind `stale` (`GET /v1/products?stale=true` at the
  catalog), so "which data products are stale" has an operation; "which builds are live" has
  none on purpose: no platform operation reads the registry's list of builds, and an agent
  learns a build only from the `build` of its own envelopes.
- (Branch 26) A refusal of the MCP POST before any operation is named (header or revision) is
  HTTP 400 without an audit pair, like the other checks before step 6.
