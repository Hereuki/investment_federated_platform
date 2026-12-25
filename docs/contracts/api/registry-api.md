# registry-api: builds, slots, the build queue and restrictions

Terms used here:

- **Build**: one finished copy of a projection for one wall scope and one time pair, in its own
  schema of `serving-db`. A **standing** build is rebuilt and kept live; a **requested** build is
  made once for an earlier date and expires.
- **Slot**: one container that serves one build at a time. A cell has two **pools** of slots
  while Neo4j replaces Ontop (drawing 07): the Ontop pool (`ontop-slot-<nn>`, until branch 54)
  and the Neo4j pool (`neo4j-slot-<nn>`, from branch 44). From branch 54 there is one pool, of
  Neo4j slots.
- **Pool**: `ontop` (until branch 54) or `neo4j`. Each pool numbers its slots from 1.
- **Engine of a projection**: which pool its builds are published to: `ontop` (until branch 54),
  `both` (while its agent switches) or `neo4j` (setting `REGISTRY_ENGINE_<PROJECTION>`).
- **Membership record**: the sorted entity ids one build holds, sent by the builder at publish
  and kept as long as the audit trail keeps that build's envelopes (from branch 44).
- **Generation**: a counter per slot that grows by one on every change of what the slot serves.
- **Build request**: an entry in the queue the projection builder works through.
- **Restriction**: an entry of the query-time deny list: entities whose facts must be removed
  from every answer, in every wall scope.

## 1. Purpose

`registry-api` holds the **dynamic** state of one cell: which builds exist and which is live,
which slot serves which build, the queue of build requests, and the restriction list. It holds
no contract, template or policy text (those are baked into images), builds nothing, and never
touches `serving-db`, a slot file or a credential file.

## 2. Runs as

| Item | Value |
|---|---|
| Container | `registry-api-<cell>` |
| Image | `ifp/registry-api` (`services/registry-api/`); holds `generated/policy/data.json`, `generated/contracts/`, `generated/release.json` |
| Networks | `<cell>-control`, `<cell>-platform-db` |
| Keys | `private/registry-api/assertion.key`; the public folder |
| Waits for | `keys-init-<cell>` completed, `platform-db-<cell>` healthy |
| Log output | `attach: false` in `topology.yaml`: a foreground `docker compose up` does not show this container's lines. The builder asks for work every 2 seconds and every request is one log line, which would push the welcome text off the screen (`test-plans/job-welcome.md`, JWL-08). `docker compose logs registry-api-<cell>` shows them |

Who may call it (`topology.yaml`, `allowed_calls`). Every caller sends the service assertion
only, except that restriction changes also need an approval token.

| Caller | Routes |
|---|---|
| `ask-service` | 5.1 (which agents have a live build for a context); 5.2 without the restricted entities; 5.7 (state of a build request) |
| `query-api`, `systems-query`, `xregion-query` | 5.2 (live build, slot, restricted entities); 5.4; 5.17 (does a build hold a restricted entity, from branch 44) |
| `query-api` | also 5.6 and 5.7 (build requests made for a person) |
| `steward-query` | 5.4 (restrictions) |
| `oversight-service` | 5.1 and 5.3 (builds and slots); 5.5 (add or remove a restriction, with approval) |
| `projection-builder` | 5.3, 5.6, 5.7, 5.8 to 5.14 (the builder protocol); 5.16 (the membership record of a build, from branch 44) |
| `first-builds` | 5.6, 5.7 (queue the standing builds; poll them) |

`topology.md` section 6: rows 33, 49 and 99 (the query API instances) and 72 (the builder) name
the two routes added in branch 44.

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| common settings | | | `IFP_SERVICE=registry-api` |
| `PLATFORM_DB_HOST` | string | required | `platform-db-<cell>` |
| `PLATFORM_DB_PORT` | integer | `5432` | |
| `DB_NAME` | string | `registry` | |
| `IFP_PW_REGISTRY_OWNER` | string | required | role `registry_owner`, migrations only |
| `IFP_PW_REGISTRY_APP` | string | required | role `registry_app` |
| `AUDIT_URL` | string | required | `http://audit-service-<cell>:8000` |
| `REGISTRY_SLOT_COUNT` | integer | `10` | rows of `reg.slot` with `pool = 'ontop'`; must equal the number of Ontop slot containers (until branch 54; the sizes per state are in the table below). From branch 54 it counts the Neo4j pool, which is then the only one |
| `REGISTRY_GRAPH_SLOT_COUNT` | integer | `0` | rows of `reg.slot` with `pool = 'neo4j'`; must equal the number of Neo4j slot containers (from branch 44; goes in 54) |
| `REGISTRY_ENGINE_<PROJECTION>` | string | `ontop` (until branch 54) | one per projection: `REGISTRY_ENGINE_RESEARCH`, `REGISTRY_ENGINE_RISK`, `REGISTRY_ENGINE_CLIENT`, `REGISTRY_ENGINE_TRADING`, `REGISTRY_ENGINE_OPS`. `ontop`: its builds go to the Ontop pool; `both`: to both pools (while its agent switches); `neo4j`: to the Neo4j pool. Committed in the rendered cell files by each switch branch (from branch 44; goes in 54). An unknown value stops the start (exit 2) |

**The pools per migration state** (per cell, EU and US alike; the delivery plan's slot table).
The registry makes the rows of both pools at start; the switch branches change the two counts
in the rendered cell files together with the slot containers.

| State | `REGISTRY_SLOT_COUNT` (Ontop pool, until branch 54) | `REGISTRY_GRAPH_SLOT_COUNT` (Neo4j pool) | Slot containers |
|---|---|---|---|
| up to branch 43 | 10 (8 live + 2 spare) | 0 | 10 |
| from branch 44 | 10 | 2 extra spares, idle | 12 |
| at a switch's gate (agent with n live builds) | as before | as before + n second slots | 12 + n (at most 14) |
| after 47 (Research) | 8 | 4 (2 + 2 extra) | 12 |
| after 49 (Risk) | 6 | 6 | 12 |
| after 50 (Client) | 4 | 8 | 12 |
| after 51 (Trading) | 3 | 9 | 12 |
| after 52 (Ops) | 2 (the spares only) | 10 | 12 |
| from branch 54 | 10, now the Neo4j pool | - (setting gone) | 10 |

`caps.slots_per_cell` (10) is the cap "inside the cap": the Ontop pool (until branch 54) plus the
Neo4j slots of the switched agents. The 2 extra Neo4j spares and the second slots of a switching agent are
outside it until branch 54 (owner, 25 Dec 2026).

Read from `generated/policy/data.json` (key `ifp`): `wall_scopes` (id, slug, walls, region,
cell), `standing_builds`, `contracts` (which projections exist), and `caps`
(`requested_build_ttl_hours`, default 24).

## 4. Rules that hold on every route

| Rule | Detail |
|---|---|
| Wall filter | Every route that returns builds takes a `wall_scope` parameter. The caller must fill it from the session token it holds (never from a person's request). A build is returned only if its `walls` are all among the walls of that scope (`reg.build.walls <@ scope walls`); the all-walls scope `<cell>-all` returns every build. Callers are trusted platform services; an agent or a system cannot reach this service |
| Wall filter, the one exception | 5.17 (`restricted-membership`) takes build ids and no `wall_scope`. It returns one boolean per build id and no build data at all (no projection, scope, entity or count), so it needs no wall filter. Its callers are the three query API instances only |
| Who reads restrictions | only `query-api`, `steward-query`, `systems-query`, `xregion-query`. No other caller of this service is ever given a restricted entity. **Amended for drawing 07 (owner's answer 5, from branch 45):** the query API instances expand the list on the build's staging tables and send the expanded ids to the build's Neo4j slot as `$deny`, for traversals and algorithms only, inside the supervisor's call (`api/neo4j-supervisor.md`). The slot holds them in memory for that call only: they are never logged or stored (query log and parameter logging off, proven by a log test inside each slot). The builder still never reads restrictions (test 11) |
| Membership record (from branch 44) | the sorted entity ids of each build (5.16), kept as long as the audit trail keeps that build's envelopes (`docs/design/left-out.md` item 1). Retiring a build does not delete it. It is a store of walled ids of every scope of the cell: it is part of the erasure process (left-out item 6) and of the barrier suite's platform-db store search (part 5) |
| Not secret | `last_restriction_change_at` and the boolean `standing_restriction_notice` |
| State changes | each is one database transaction. A change that must be audited writes its audit event **before** it commits; if `audit-service` cannot be reached the change is rolled back and the answer is 503 `audit_unavailable` |
| Unknown ids | 404 `not_found` |

Status of a build (`reg.build.status`):

```
queued -> building -> testing -> live -> previous -> retired
                 \-> failed  <-/
```

| Status | Meaning |
|---|---|
| `building` | claimed by the builder; its schema is being filled |
| `testing` | locked, assigned to a slot, publish tests running |
| `live` | answers questions. At most one per (`projection`, `wall_scope`) with `time_mode = latest` |
| `previous` | the build that was live before the last switch; kept (schema and reader role, no slot) for rollback. At most one per pair |
| `retired` | dropped from `serving-db` |
| `failed` | never went live; `failure_code` says why. `retired_at` is set once its remains are dropped |

`queued` is the state of a request that has no build yet (`reg.build_request.status`); a row of
`reg.build` is created when the request is claimed.

A build as returned by every route below (fields are always present; null when not set):

```json
{
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "projection": "risk",
  "wall_scope": "eu-m001",
  "walls": ["M-EU-001"],
  "region": "EU",
  "kind": "standing",
  "time_mode": "latest",
  "as_of": "2026-12-21",
  "known_at": "2026-12-21T08:40:11Z",
  "cutoff": "2026-12-21T08:40:11Z",
  "status": "live",
  "slot_no": 3,
  "slot_identity": "ontop-slot-03",
  "graph_slot_no": null,
  "graph_slot_identity": null,
  "manifest_sha256": "1f0e9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e",
  "synthetic": true,
  "resident": true,
  "items_outside_view": 117,
  "sources_left_out": [],
  "request_id": "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918",
  "created_at": "2026-12-21T08:40:11Z",
  "published_at": "2026-12-21T08:40:58Z",
  "live_at": "2026-12-21T08:41:31Z",
  "retired_at": null,
  "expires_at": null,
  "failure_code": null
}
```

(In this example `slot_identity` `ontop-slot-03` is a slot of the Ontop pool, until branch 54; a build
on a Neo4j slot has `graph_slot_no` and `graph_slot_identity` `neo4j-slot-<nn>`.)

`sources_left_out` is the manifest's list of the same name: the ids of the data products a build
for an earlier date had to leave out because they do not state when their rows became
available (for example `["internal.engagements"]`). It is `[]` for a standing build and until
the build is published. Callers that show a view to a person (`ask-service`) pass it on.

`slot_identity` is `ontop-slot-` + the slot number with two digits (until branch 54: the Ontop
pool); it is the audience of the assertion a caller sends to that slot. The manifest document is
returned only by 5.3 (one build).

**The slot fields during the migration** (from branch 44; the example above is a Risk build
before its switch, so its Neo4j fields are null):

| Field | Meaning |
|---|---|
| `slot_no`, `slot_identity` | the build's slot in the Ontop pool (`ontop-slot-<nn>`, until branch 54). Null for a build of a projection whose engine is `neo4j`, and null after its agent's switch |
| `graph_slot_no`, `graph_slot_identity` | the build's slot in the Neo4j pool (`neo4j-slot-<nn>`, from branch 44). Null while the projection's engine is `ontop` (until branch 54) |

| Engine of the projection | `slot_no` | `graph_slot_no` |
|---|---|---|
| `ontop` (until its switch; until branch 54) | set | null |
| `both` (during its switch branch) | set | set: the build has a second slot, outside the cap |
| `neo4j` (after its switch) | null | set |
| from branch 54 | the Neo4j number (`slot_identity` = `neo4j-slot-<nn>`) | field gone |

A query API instance reads the field of the engine its contract uses (`QUERY_ENGINE_<CONTRACT>`,
`api/query-api.md`): `slot_no` for `ontop` (until branch 54), `graph_slot_no` for `neo4j`. A null field there is
503 `build_unavailable`, as a null `slot_no` is today.

## 5. API

### 5.1 `GET /v1/live-builds` - which projections are live for a wall scope

Callers: `ask-service`, `oversight-service`. Query: `wall_scope` (required).

Returns the live standing builds whose `wall_scope` **equals** the parameter (one per
projection). Response `200`:

```json
{
  "items": [
    { "projection": "risk", "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", "wall_scope": "eu-m001",
      "published_at": "2026-12-21T08:40:58Z", "live_at": "2026-12-21T08:41:31Z",
      "synthetic": true, "resident": true }
  ],
  "next_cursor": null
}
```

`published_at` is the moment the build's publish tests passed (the manifest's `built_at`). It is
the value every service shows as "built at" and measures a view's age from. `live_at` is the
moment of the switch; it is used only for the standing restriction notice.

An unknown scope gives 404 `not_found`; a scope with no live build gives an empty list (this is
a statement about the platform, not a refusal about data).

### 5.2 `POST /v1/builds/resolve` - the build to answer from

Callers: `query-api`, `systems-query`, `xregion-query`, on every request, never cached; and
`ask-service`, to learn the state and stamps of the build a turn will use.

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `projection` | string | yes | the token's `projection` |
| `wall_scope` | string | yes | the token's `wall_scope` |
| `time_pair` | object | yes | the token's `tp`: `{ "mode": "latest" }` or `{ "mode": "fixed", "as_of": "...", "known_at": "..." }` |

Selection: mode `latest` - the build with `status = live`, `kind = standing`, this projection
and scope. Mode `fixed` - the build with `status = live`, `kind = requested`, the same
projection, scope, `as_of` and `known_at`, and `expires_at` in the future.

Response `200`:

| Field | Type | Meaning |
|---|---|---|
| `build` | object | section 4 |
| `standing_restriction_notice` | boolean | true if `last_restriction_change_at` is later than the build's `live_at` |
| `last_restriction_change_at` | string or null | |
| `restricted_entities` | array or null | every entity of every restriction in force: `{ "class": "ifp:Issuer", "id": "ISS-GL-0042" }`, without duplicates. Always complete for the three query API instances that call this route (`query-api`, `systems-query`, `xregion-query`; the fourth, `steward-query`, reads restrictions through 5.4); always **null** for `ask-service` |

Errors: 404 `no_live_build` (no such build; the caller may offer to request one for a fixed time
pair); 422 `validation_failed`.

From branch 44 the `build` carries `graph_slot_no` and `graph_slot_identity` (section 4). A build
of a projection whose engine is `both` is returned only once it is live, and it is live only
after it passed the publish tests in both pools (5.11). The answer does not say which engine a
contract uses: that is the query API's setting.

Example (a build on the Ontop pool, until branch 54):

```json
{ "projection": "risk", "wall_scope": "eu-m001", "time_pair": { "mode": "latest" } }
```

```json
{
  "build": { "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", "projection": "risk", "wall_scope": "eu-m001",
             "walls": ["M-EU-001"], "region": "EU", "kind": "standing", "time_mode": "latest",
             "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z", "cutoff": "2026-12-21T08:40:11Z",
             "status": "live", "slot_no": 3, "slot_identity": "ontop-slot-03",
             "graph_slot_no": null, "graph_slot_identity": null,
             "manifest_sha256": "1f0e9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e",
             "synthetic": true, "resident": true, "items_outside_view": 117, "sources_left_out": [],
             "request_id": "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918",
             "created_at": "2026-12-21T08:40:11Z", "published_at": "2026-12-21T08:40:58Z",
             "live_at": "2026-12-21T08:41:31Z", "retired_at": null, "expires_at": null, "failure_code": null },
  "standing_restriction_notice": true,
  "last_restriction_change_at": "2026-12-21T10:05:49Z",
  "restricted_entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" },
                           { "class": "ifp:Instrument", "id": "INS-GL-0042" } ]
}
```

(In this example `slot_identity` `ontop-slot-03` is a slot of the Ontop pool, until branch 54; a build
on a Neo4j slot has `graph_slot_no` and `graph_slot_identity` `neo4j-slot-<nn>`.)

### 5.3 `GET /v1/builds`, `GET /v1/builds/{build_id}`, `GET /v1/slots`

Callers: `oversight-service`, `projection-builder`.

| Route | Query | Response |
|---|---|---|
| `GET /v1/builds` | `wall_scope` (required for `oversight-service`: the steward session's scope; optional for `projection-builder`), `status` (repeatable), `projection`, `kind`, `limit`, `cursor` | `{ "items": [ <build> ], "next_cursor": ... }`, newest first, filtered by the wall rule of section 4 |
| `GET /v1/builds/{build_id}` | `wall_scope` as above | the build, plus `manifest` (the manifest document, `data-model.md` 3.4, or null) |
| `GET /v1/slots` | `pool` (optional: `ontop` or `neo4j`; default both pools, from branch 44) | `{ "items": [ { "pool": "ontop", "slot_no": 3, "slot_identity": "ontop-slot-03", "state": "assigned", "build_id": "b_...", "generation": 17, "updated_at": "..." } ], "next_cursor": null }` (an Ontop slot, until branch 54; a Neo4j slot has `"pool": "neo4j"` and `"slot_identity": "neo4j-slot-01"`). Ordered by pool, then slot number. For `oversight-service` the `build_id` of a slot whose build fails the wall filter is null |

Errors: 404 `not_found` (unknown, or outside the wall filter); 422 `validation_failed`
(`oversight-service` without `wall_scope`).

### 5.4 `GET /v1/restrictions` - the restriction list

Callers: `query-api`, `steward-query`, `systems-query`, `xregion-query`. Anyone else:
403 `caller_not_allowed`.

Query: `state` = `active` (default) or `all`. `all` (with removed entries, for the compliance
screen) is allowed for `steward-query` only; otherwise 403 `caller_not_allowed`. The list is
never cut: `limit` and `cursor` are not accepted.

Response `200`:

```json
{
  "items": [
    { "restriction_id": "rst_3c2b1a0f9e8d4c7b6a5f4e3d2c1b0a9f",
      "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" }, { "class": "ifp:Instrument", "id": "INS-GL-0042" } ],
      "reason_code": "inside_information",
      "added_at": "2026-12-21T10:05:49Z",
      "added_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
      "add_approved_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
      "removed_at": null, "removed_by": null, "remove_approved_by": null }
  ],
  "next_cursor": null,
  "last_restriction_change_at": "2026-12-21T10:05:49Z"
}
```

### 5.5 `POST /v1/restrictions` and `DELETE /v1/restrictions/{restriction_id}`

Caller: `oversight-service`. Credential: assertion + approval token in `X-IFP-Approval`
(`tokens.md`, section 5.3).

Add - request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `entities` | array | yes, 1 to 50 | `{ "class": "<ontology term>", "id": "<business id>" }` |
| `reason_code` | string | yes | one of `tokens.md`, section 5.2 |

Remove - no body.

Checks:

| Check | On failure |
|---|---|
| approval token: signature (session key), `typ` `ifp-approval+jwt`, `cell`, `aud` is `registry-api`, `exp`, `requested_by` differs from `approved_by` | 403 `approval_invalid` |
| add: `kind` is `restriction_add`; `target.entities` equals the body's `entities` (same set); `reason_code` equal. Remove: `kind` is `restriction_remove`; `target.restriction_id` equals the path | 403 `approval_invalid` |
| the `apr` is in no `add_approval_id` or `remove_approval_id` | 409 `approval_already_used` |
| remove: the restriction exists; is still in force | 404 `not_found`; 409 `restriction_not_active` |
| the audit event is written | 503 `audit_unavailable`; nothing changed |

Effect, in one transaction: the row is inserted (or `removed_at`, `removed_by`,
`remove_approved_by`, `remove_approval_id` are set); `reg.cell_state.last_restriction_change_at`
is set to now; the audit event `restriction.added` or `restriction.removed` is written. From the
next call of 5.2 on, every query API instance sees the change.

Response `201` (add) or `200` (remove): the restriction as in 5.4, plus `audit_ref`.

Example (add):

```json
{ "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" }, { "class": "ifp:Instrument", "id": "INS-GL-0042" } ],
  "reason_code": "inside_information" }
```

```json
{ "restriction_id": "rst_3c2b1a0f9e8d4c7b6a5f4e3d2c1b0a9f",
  "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" }, { "class": "ifp:Instrument", "id": "INS-GL-0042" } ],
  "reason_code": "inside_information", "added_at": "2026-12-21T10:05:49Z",
  "added_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "add_approved_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
  "removed_at": null, "removed_by": null, "remove_approved_by": null,
  "audit_ref": "evt_7c6b5a4f3e2d4c1b0a9f8e7d6c5b4a3f" }
```

### 5.6 `POST /v1/build-requests` - put a build in the queue

Callers: `first-builds` (standing, at every start), `projection-builder` (a rebuild of a
standing build: its hourly refresh, or a person's `rebuild` command), `query-api` (a build for
an earlier date, for a person).

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `projection` | string | yes | |
| `wall_scope` | string | yes | wall scope id |
| `kind` | string | yes | `standing` or `requested` |
| `time_mode` | string | yes | `latest` (standing) or `fixed` (requested) |
| `as_of` | date or null | with `fixed` | |
| `known_at` | timestamp or null | with `fixed` | |
| `requested_by` | string | yes | `service:first-builds`, `service:projection-builder`, or `person:<Keycloak sub>` (filled by `query-api` from the session token) |
| `reason` | string | standing: yes | why the build is asked for. Standing: `first_start` (`first-builds`), `age` (the live build is older than the threshold), `new_data` (a source was loaded after the live build's cut-off), `manual` (a person's `rebuild` command), `repair` (after a failed build). Requested: the registry sets `question`; a caller may leave the field out |
| `only_if_no_live_build` | boolean | no, default false | standing only. True: if a live build for this projection and scope exists, nothing is queued and the request that made it is returned (`200`, `existing: true`, `status: done`) |
| `rebuild_if_older_than_seconds` | integer or null | no, default null | standing only, read only together with `only_if_no_live_build: true`. If the live build's `published_at` is older than this many seconds, the request is queued all the same. `first-builds` and the builder's refresh send `302400` (84 hours, half of `max_build_age_hours`), so a view is replaced long before it would be refused as too old |

Checks (structure and two early refusals; whether the build **may** be made is decided by the
builder with the policy engine, decision point `ifp/build/allow`):

| Check | On failure |
|---|---|
| projection and wall scope exist in the policy data; the scope belongs to this cell and is not the all-walls scope | 422 `validation_failed` |
| `standing` goes with `latest` and a `service:` requester; `requested` goes with `fixed`, both times, and a `person:` requester | 422 `validation_failed` |
| `first-builds` and `projection-builder` may send `standing` only; `query-api` may send `requested` only | 403 `caller_not_allowed` |
| `requested` only, early refusal: the requester has already made `caps.requested_builds_per_person_per_day` (3) requests of kind `requested` in the last 24 hours | 429 `queue_cap_reached`; no row is made |
| `requested` only, early refusal: fewer than 2 slots are `idle` in a pool the projection publishes to (`REGISTRY_ENGINE_<PROJECTION>`: `ontop` the Ontop pool, until branch 54; `neo4j` the Neo4j pool; `both` each of the two). One idle slot per pool is always kept for a standing rebuild or a rollback | 503 `no_free_slot`; no row is made |
| a request by a service (`standing`): the audit event `build.requested` is written | 503 `audit_unavailable` |

The two early refusals let a person hear "no" at once. The policy engine applies the same rules
again when the builder claims the request, and that decision is the one of record. For a request
by a person, `query-api` writes `build.requested` itself (it holds the session token); the
registry writes it only for requests by a service, so each request has exactly one event.

De-duplication: if a request with the same projection, scope, kind, `as_of` and `known_at` is
`queued` or `claimed`, it is returned again (`200`, `existing: true`). For `requested`: if a live,
unexpired build for the same key exists, the request that made it is returned (`200`,
`existing: true`). Otherwise a new row is made (`201`).

Response:

```json
{
  "request_id": "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918",
  "projection": "risk", "wall_scope": "eu-m001", "kind": "requested", "time_mode": "fixed",
  "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z",
  "requested_by": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
  "reason": "question",
  "requested_at": "2026-12-21T09:20:00Z",
  "status": "queued",
  "claimed_at": null, "finished_at": null,
  "build_id": null, "build_status": null,
  "refusal_code": null, "failure_code": null,
  "existing": false,
  "audit_ref": null
}
```

`audit_ref` is the id of the `build.requested` event when the registry wrote it (a request by a
service); null otherwise.

### 5.7 `GET /v1/build-requests/{request_id}` and `GET /v1/build-requests`

Callers: `first-builds`, `query-api`, `projection-builder`, `ask-service`.

`GET /v1/build-requests/{request_id}`: the object of 5.6 (without `existing` and `audit_ref`).
`build_status` and `failure_code` are copied from the request's build.

`GET /v1/build-requests`: query `status` (repeatable), `kind`, `requested_by`, `projection`,
`wall_scope`, `as_of`, `known_at`, `limit`, `cursor`; newest first. `ask-service` and
`query-api` must give `projection` and `wall_scope` (from the session token).

| Request status | Meaning |
|---|---|
| `queued` | waiting |
| `claimed` | the builder is working on it; `build_id` is set |
| `done` | its build went live |
| `failed` | the build failed; `failure_code` says why |
| `refused` | the policy engine said no; `refusal_code` says why (for example `queue_cap_reached`, `no_free_slot`, `time_pair_not_allowed`) |

### 5.8 `POST /v1/build-requests/claim` - the builder takes the next request

Caller: `projection-builder`. Body `{}`.

If a request is already `claimed` and unfinished (the builder restarted), it is returned again
with `resumed: true`. Otherwise the oldest `queued` request is taken (standing before requested,
then by `requested_at`): its status becomes `claimed`, and a `reg.build` row is created with a
new random `build_id` and status `building`.

Response `200`, or `204` with no body when the queue is empty:

```json
{
  "request": { "request_id": "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918", "projection": "risk",
               "wall_scope": "eu-m001", "kind": "requested", "time_mode": "fixed",
               "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z",
               "requested_by": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
               "reason": "question", "requested_at": "2026-12-21T09:20:00Z" },
  "build_id": "b_7e6d5c4b3a2f4e1d0c9b8a7f6e5d4c3b",
  "walls": ["M-EU-001"],
  "region": "EU",
  "state": { "free_slots": 2, "requested_today": 1 },
  "resumed": false
}
```

`request` also carries `reason`. `state.free_slots` counts slots in state `idle`; from branch 44
it is the smallest count of idle slots among the pools the projection publishes to, so the
policy rule "two free slots" stays one number, and the answer also carries `engine` (the
projection's `REGISTRY_ENGINE_<PROJECTION>`), which the builder uses to know where to publish.
`state.requested_today` counts requests of kind
`requested` by the same `requested_by` in the last 24 hours, this one not counted. Both go into
the policy input unchanged.

### 5.9 `POST /v1/build-requests/{request_id}/refuse`

Caller: `projection-builder`, after the policy engine said no. Body:
`{ "refusal_code": "queue_cap_reached", "decision_id": "<string or null>" }`. The request becomes
`refused`; its build becomes `failed` with the same code and `retired_at` set (nothing was made).
Response `200`: the request. Errors: 409 `request_not_claimed`.

### 5.10 `POST /v1/builds/{build_id}/reserve-slot`

Caller: `projection-builder`, when the build is locked and ready to be served. Body `{}`, or
from branch 44 `{ "pool": "ontop" | "neo4j" }` (default `ontop` until branch 54; from branch 54
the field goes and the one pool is meant).

Takes the idle slot with the lowest number in that pool: `state` becomes `assigned`, `build_id`
is set, `generation` grows by one. The build becomes `testing` with that `slot_no` (pool
`ontop`, until branch 54) or `graph_slot_no` (pool `neo4j`). For a projection whose engine is `both` the builder
calls this route twice, once per pool; the build is `testing` after the first call.

Response `200` (the Ontop pool, until branch 54): `{ "pool": "ontop", "slot_no": 9, "slot_identity": "ontop-slot-09", "generation": 18 }`
(the Ontop pool, until branch 54; the Neo4j pool answers `"pool": "neo4j"`, `"slot_identity":
"neo4j-slot-02"`). The builder writes this `generation` into the slot's assignment file.
Errors: 409 `no_free_slot` (none idle in that pool); 409 `build_state_conflict` (the build is
not `building` or `testing`, already has a slot in that pool, is a `previous` build being rolled
back and already has a slot, or the pool is not one its projection publishes to); 422
`validation_failed` (an unknown pool).

### 5.11 `POST /v1/builds/{build_id}/publish` - switch

Caller: `projection-builder`, after every publish test passed.

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `manifest` | object | yes | the manifest document (`data-model.md`, 3.4) |
| `manifest_sha256` | string | yes | 64 hex; must equal the SHA-256 of the canonical JSON of `manifest` |
| `rollback` | boolean | no, default false | true when a `previous` build is made live again |

Checks: the build is `testing` (or `previous` with a reserved slot when `rollback` is true),
else 409 `build_state_conflict`; the manifest's `build_id`, `projection`, `wall_scope`, `walls`
and `region` equal the row, and the hash matches, else 422 `manifest_mismatch`. From branch 44
also: the build holds a slot in every pool its projection publishes to (`both`: both
`slot_no` and `graph_slot_no`), else 409 `build_state_conflict`; and when it holds a Neo4j slot
its membership record is recorded (5.16), else 409 `membership_missing`. The builder calls this
route only after the publish tests passed in every pool, so a build of a projection in state
`both` is live only when both of its slots passed.

Effect, in one transaction:

1. the row takes `as_of`, `known_at`, `cutoff`, `synthetic`, `resident`, `items_outside_view`
   and `sources_left_out` from the manifest; `published_at` = the manifest's `built_at`; `status` = `live`;
   `live_at` = now; for a requested build `expires_at` = `live_at` + 24 hours;
2. standing build: the build that was live for the same projection and scope becomes `previous`
   and its slots (in every pool) become `draining`; a build that was `previous` before stays
   `previous` until the builder retires it (it appears in 5.14);
3. the request becomes `done`;
4. the audit event `build.switched` is written.

Response `200`:

```json
{
  "build": { "...": "the build, section 4, now live" },
  "replaced": { "build_id": "b_1a0f9e8d7c6b4a5f4e3d2c1b0a9f8e7d", "slot_no": 3 },
  "audit_ref": "evt_2f1e0d9c8b7a4f6e5d4c3b2a1f0e9d8c"
}
```

`replaced` is null when no build was live before. The builder then drains and releases the old
slot (5.13). From branch 44 `replaced` also carries `graph_slot_no` (null when the old build had
none).

**A switch branch** (47, 49, 50, 51, 52; the delivery plan's switch procedure) changes no route:
it sets `REGISTRY_ENGINE_<PROJECTION>` to `both`, so the next standing build of each of the
agent's scopes gets a second slot in the Neo4j pool; then, at the switch, to `neo4j`. At the
first start after the switch the registry sets `slot_no` and `slot_identity` to null on every
build of that projection whose engine is now `neo4j` and puts their Ontop slots (until branch 54)
in `draining`, so the builder releases them (5.13); the switch branch removes those slot
containers and lowers `REGISTRY_SLOT_COUNT`. Undoing a switch is reverting its merge commit:
the setting and the old slots come back together, and the next standing build is published to
the old pool again (possible until branch 54).

**From branch 54** there is one pool: `slot_no` and `slot_identity` take the Neo4j values
(`neo4j-slot-<nn>`), `graph_slot_no`, `graph_slot_identity`, `pool`, `REGISTRY_GRAPH_SLOT_COUNT`
and `REGISTRY_ENGINE_<PROJECTION>` go (a migration moves the values).

### 5.12 `POST /v1/builds/{build_id}/fail`

Caller: `projection-builder`. Body: `{ "failure_code": "publish_test_failed", "step": "test" }`.
`failure_code` is a `snake_case` code without business content (`row_cap_exceeded`,
`publish_test_failed`, `no_free_slot`, `source_not_registered`, `slot_not_ready`,
`dependency_unavailable`, `build_identity_mismatch`, `internal_error`; from branch 44 also
`slot_load_failed` (the Neo4j slot's load sequence failed) and `decimal_out_of_range` (a scaled
decimal outside the 64-bit integer range)); `step` is one of `policy`, `select`, `weight`,
`augment`, `embed`, `publish`, `test`.

Effect: the build becomes `failed`; its slots, if it had any (in either pool), become
`draining`; the request becomes `failed`. The live build is not touched. Response `200`:
`{ "build": { ... }, "slot_no": 9, "graph_slot_no": null }` (each null if none was reserved;
`graph_slot_no` from branch 44). Errors: 409 `build_state_conflict` (the build is `live`,
`previous` or `retired`).

### 5.13 `POST /v1/slots/{slot_no}/release`

Caller: `projection-builder`, after the slot's grace period. Body `{}`. Query `pool` =
`ontop` (default until branch 54) or `neo4j` (from branch 44). The slot must be `draining` (else 409
`slot_state_conflict`). It becomes `idle`, `build_id` NULL, `generation` grows by one. Response
`200`: `{ "pool": "ontop", "slot_no": 3, "generation": 19 }` (pool `ontop` until branch 54). The builder writes an idle
assignment file with this generation; a Neo4j slot then deletes its data volume, transaction
logs and log files (`api/neo4j-supervisor.md`).

### 5.14 `GET /v1/builds/due-for-retire`, `POST /v1/builds/{build_id}/expire` and `POST /v1/builds/{build_id}/retire`

Caller: `projection-builder`.

`POST /v1/builds/{build_id}/expire` (body `{}`) ends the life of a requested build early. It is
called by the builder's command `expire` (`api/projection-builder.md`, section 14), so that a
test or an operator can free the slot without waiting 24 hours. The build must be `live` and of
kind `requested`, else 409 `build_state_conflict`. Effect: `expires_at` = now. The build is then
listed by `due-for-retire` like any expired build and the builder retires it in its next round.
Response `200`: the build.

`GET /v1/builds/due-for-retire` returns `{ "items": [ <build> ], "next_cursor": null }` with:

- `failed` builds whose `retired_at` is null;
- `previous` builds for which a newer `previous` build of the same projection and scope exists;
- `live` requested builds whose `expires_at` has passed (their slot is set to `draining` when
  they are listed, and 5.2 no longer returns them).

`POST /v1/builds/{build_id}/retire` (body `{}`), called after the builder has removed the files
and dropped the schema: `retired_at` = now; `status` = `retired` (a `failed` build keeps
`failed`). Errors: 409 `build_is_live` (a live standing build, or a requested build that has not
expired); 409 `slot_state_conflict` (the build still holds a slot, in either pool). Retiring a
build never deletes its membership record (5.16).

### 5.15 Health and error codes

`GET /healthz`, `GET /readyz` (checks: `platform_db`, `release_recorded`).

| Status | Code | When |
|---|---|---|
| 403 | `approval_invalid` | 5.5 |
| 404 | `no_live_build` | 5.2 |
| 409 | `approval_already_used`, `restriction_not_active` | 5.5 |
| 409 | `no_free_slot`, `build_state_conflict`, `slot_state_conflict`, `request_not_claimed`, `build_is_live` | 5.9 to 5.14 (`no_free_slot` here: reserve-slot found no idle slot in the pool asked for) |
| 409 | `membership_missing` | 5.11: a build with a Neo4j slot has no membership record (from branch 44) |
| 409 | `membership_already_recorded` | 5.16: the build's record was written before with other ids (from branch 44) |
| 422 | `membership_mismatch` | 5.16: `count` or `sha256` does not match the ids, or the ids are not sorted and unique (from branch 44) |
| 429 | `queue_cap_reached` | 5.6: the person's daily cap of requested builds |
| 503 | `no_free_slot` | 5.6: a requested build while fewer than 2 slots are idle. 503, not 409, because the caller did nothing wrong and may try again later |
| 422 | `manifest_mismatch` | 5.11 |
| 503 | `audit_unavailable` | an audited change while `audit-service` is down |
| 503 | `registry_api_unavailable` | `platform-db` cannot be reached, or `release.loaded` is not recorded yet |

### 5.16 `PUT /v1/builds/{build_id}/membership` - the build's entity ids (from branch 44)

Caller: `projection-builder`, once per build, after the lock and before the publish tests of a
build that goes to the Neo4j pool (drawing 07: "send the build's entity ids to the registry").
The builder reads the ids from the build's own staging tables (every `id` of every `n_` table),
never from a restriction.

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `entity_ids` | array of strings | yes | every entity id the build holds, sorted by code point, without duplicates; at most `caps.build_row_cap` (50,000) |
| `count` | integer | yes | the number of ids |
| `sha256` | string | yes | 64 hex: SHA-256 of the ids joined by one line feed (`\n`), UTF-8 |

Checks: the build exists and is `building` or `testing` (else 409 `build_state_conflict`); the
ids are sorted and unique, `count` and `sha256` match (else 422 `membership_mismatch`). Writing
the same ids again answers 200 and changes nothing (a restarted builder may repeat the call);
other ids for a build that has a record give 409 `membership_already_recorded`.

Effect, in one transaction: one row per id in `reg.build_membership`. Response `200`:
`{ "build_id": "b_...", "count": 9786, "sha256": "..." }`.

The record is never deleted by this service: not at retirement, not at failure. It is kept as
long as the audit trail keeps envelopes of that build (`docs/design/left-out.md` item 1;
erasure: item 6). No route returns the ids: only 5.17 reads them, and it answers yes or no.

### 5.17 `POST /v1/builds/restricted-membership` - does a build hold a restricted entity (from branch 44)

Callers: `query-api`, `systems-query`, `xregion-query`. Anyone else: 403 `caller_not_allowed`.
Used by the query API for two things (`api/query-api.md`): an answer that uses the build-time
FastRP vectors on a live build (409 `derived_withheld` when the build holds an entity under a
restriction in force), and `restriction_check` on stored envelopes, retired builds included.

Request: `{ "build_ids": [ "b_...", ... ] }`, 1 to 50 build ids (422 `validation_failed`
otherwise).

Response `200`:

```json
{ "items": [ { "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", "holds_restricted_entity": true },
             { "build_id": "b_7e6d5c4b3a2f4e1d0c9b8a7f6e5d4c3b", "holds_restricted_entity": null } ] }
```

| `holds_restricted_entity` | Meaning |
|---|---|
| `true` | at least one id of the build's membership record is an entity of a restriction in force |
| `false` | none is |
| `null` | the build has no membership record (an unknown id, or a build made before branch 44). Callers treat it as `true` (fail closed) |

One item per id asked, in the order asked. The answer holds no projection, wall scope, entity,
count or time: so it takes no `wall_scope` and applies no wall filter (section 4). It is read on
every call, never cached; a restriction added or removed is seen at the next call.

## 6. Audit events

| Event | When | Before or after |
|---|---|---|
| `release.loaded` | at every start | before the first request is served |
| `build.requested` | 5.6, when a new row is made for a request by a service. `fields`: `request_id`, `projection`, `time_mode`, `reason` | before commit |
| `build.switched` | 5.11 | before commit |
| `restriction.added`, `restriction.removed` | 5.5. `fields` of `restriction.added`: `restriction_id`, `approval_id`, `requested_by`, `approved_by`, `reason_code`, `entity_count`. The event never names the entities: which entities are restricted is read only through the compliance screen (`api/oversight-service.md`, 5.10) | before commit |
| `call.refused` | an incoming assertion fails | after the refusal is decided; the id is the error's `audit_ref` |

Reads write no audit event (the query API instance audits the query they belong to). 5.17 is a
read. Writing a membership record (5.16) writes no event of its own: it is part of the build's
publish, which ends with `build.switched` (it gains the field `membership_count` from branch 44),
or with the builder's own `build.failed`.

## 7. Calls it makes, data it owns, start-up

| Callee | Path | When |
|---|---|---|
| `platform-db-<cell>` | SQL as `registry_owner` | migrations at start |
| `platform-db-<cell>` | SQL as `registry_app` | everything else |
| `audit-service-<cell>` | `POST /v1/events` | section 6 |

Data it owns: database `registry`, schema `reg` (`data-model.md`, section 5.1): `reg.build`,
`reg.slot`, `reg.build_request`, `reg.restriction`, `reg.cell_state`. From branch 44:
`reg.build` gains `graph_slot_no` (null, or a slot number of the Neo4j pool); `reg.slot` gains
`pool` (`ontop` until branch 54, or `neo4j`; key `(pool, slot_no)`); the new table `reg.build_membership`
(`build_id`, `entity_id`; key both; no foreign key that a retirement could cascade) and its
summary `reg.build_member_set` (`build_id`, `count`, `sha256`; one row per build; `data-model.md` 5.1). In branch 54
a migration moves `graph_slot_no` into `slot_no` and drops `graph_slot_no` and `pool`.
Migrations: `services/registry-api/migrations/`, lock key `7802`.

Start-up, before `/healthz` answers 200: read keys; read the policy data; apply migrations;
make sure `reg.slot` has rows 1 to `REGISTRY_SLOT_COUNT` of the Ontop pool (until branch 54) and, from branch 44,
rows 1 to `REGISTRY_GRAPH_SLOT_COUNT` of the Neo4j pool (a row above the count that is `idle`
is removed; one above the count that holds a build stays until the builder releases it, and is
never given a new build), and `reg.cell_state` has its one row. A `REGISTRY_ENGINE_<PROJECTION>`
of `both` or `neo4j` while `REGISTRY_GRAPH_SLOT_COUNT` is 0 stops the start (exit 2).

**Shrinking the Ontop pool at a switch** (branches 47 to 52, until branch 54). A switch lowers
`REGISTRY_SLOT_COUNT` and removes the highest-numbered Ontop slot containers (`topology.md` 9). A
build of another agent may sit on one of those numbers, because a rebuild takes the lowest idle slot
and the old one is released. So, before the switch's step 5, every `live` or `previous` build on an
Ontop slot above the new count is moved: a standing rebuild (the builder's `rebuild` command) puts
its replacement on a lower idle slot, the old build becomes `previous` and its slot drains and is
released; a `previous` build above the count is retired. The switch branch checks with
`GET /v1/slots` that every Ontop slot above the new count is `idle` before the containers go; the
start-up rule above then removes those rows. The same rule holds for the Neo4j pool when a switch's
second slots go.
Then, in the background, write `release.loaded`; until that succeeded every `/v1/` route answers
503 `registry_api_unavailable` and `/readyz` shows `release_recorded: false`.

Failure behaviour:

| Dependency down | Behaviour |
|---|---|
| `platform-db` | every `/v1/` route: 503 `registry_api_unavailable` |
| `audit-service` | reads and the unaudited builder steps (claim, reserve, fail, release, retire) keep working; 5.5, 5.6 and 5.11 answer 503 `audit_unavailable` and change nothing |

## 8. Command line

`docker compose exec registry-api-<cell> python -m app.cli <command>`:

| Command | What it does | Exit code |
|---|---|---|
| `builds [--status S]` | prints the build table (ids, projection, scope, status, slot) | 0 |
| `slots` | prints the slot table (from branch 44 both pools, with the column `pool`) | 0 |
| `queue` | prints the unfinished build requests | 0 |

There is no command that changes a restriction: that needs two people and goes through 5.5.

## 9. Test plan

| # | Case | Expected |
|---|---|---|
| 1 | first start | ten idle slots, generation 0; one `reg.cell_state` row; `release.loaded` written |
| 2 | queue, claim, reserve, publish a standing build | statuses `queued` -> `claimed`/`building` -> `testing` -> `live`; request `done`; `build.requested` and `build.switched` written |
| 3 | publish a second build for the same pair | old build `previous`, its slot `draining`; exactly one `live` row (the partial unique index holds under two concurrent publishes: one gets 409) |
| 4 | third publish | the oldest `previous` appears in `due-for-retire` |
| 5 | reserve with no idle slot | 409 `no_free_slot`; nothing changed |
| 6 | release | slot `idle`, generation + 1 |
| 7 | same build request twice; `only_if_no_live_build` with a live build | second answer `200`, `existing: true`, same `request_id`; one audit event; nothing queued |
| 7a | fourth `requested` build of one person within 24 hours; `requested` with exactly one idle slot; `standing` with exactly one idle slot | 429 `queue_cap_reached`; 503 `no_free_slot`, no row; the standing request is queued (201) |
| 7c | `only_if_no_live_build: true` with `rebuild_if_older_than_seconds: 302400`: the live build was published 1 hour ago; 85 hours ago | `200`, `existing: true`, nothing queued; `201`, a new request with the given `reason` |
| 7d | expire a live requested build; expire a standing build | `expires_at` = now, the build is in `due-for-retire`, resolve gives 404 `no_live_build`; 409 `build_state_conflict` |
| 7e | **barrier**: the audit event `restriction.added` | holds `entity_count`, no entity id |
| 7b | **barrier**: resolve by `ask-service` | `restricted_entities` is null |
| 8 | claim with an unfinished claimed request | the same request, `resumed: true` |
| 9 | resolve, mode `latest` and mode `fixed` | the right build; 404 `no_live_build` for another time pair and for an expired requested build |
| 10 | manifest with another `wall_scope` or a wrong hash | 422 `manifest_mismatch` |
| 11 | **barrier**: `GET /v1/restrictions` by `ask-service`, `oversight-service`, `projection-builder` | 403 `caller_not_allowed` |
| 12 | **barrier**: `GET /v1/builds` with `wall_scope=eu-public` | builds of `eu-m001` are not listed; `GET /v1/builds/{id}` of one gives 404 `not_found` |
| 13 | add a restriction with a valid approval token | 201; row with both people; `last_restriction_change_at` set; `restriction.added` written; the next resolve lists the entities and has `standing_restriction_notice: true` for builds made earlier |
| 14 | **barrier**: add with no token; token with `aud` `audit-service`; kind `restriction_remove`; other entities than approved; `requested_by` equal to `approved_by`; expired | 403 `approval_invalid` each time; no row |
| 15 | the same approval token twice | 409 `approval_already_used` |
| 16 | remove; remove again | 200; then 409 `restriction_not_active`; the notice stays true until a newer build is live |
| 17 | `audit-service` down during add, switch and queue | 503 `audit_unavailable`; database unchanged |
| 18 | `platform-db` down | 503 `registry_api_unavailable` |
| 19 | caller not on a route's list (for example `first-builds` on claim; `query-api` sending `standing`) | 403 `caller_not_allowed` |
| 20 | expired requested build | listed in `due-for-retire`; its slot `draining`; not resolved |
| 21 | retire a live standing build | 409 `build_is_live` |
| 22 | rollback: reserve a slot for the `previous` build, publish with `rollback: true` | it is `live`; the build that was live is `previous`; `build.switched` has `rollback: true` |

### 9.1 Cases added for drawing 07 (two pools until branch 54)

Neo4j replaces the virtual graph. Every one passes in branch 44 unless the column says otherwise; the plan's ids are in `docs/test-plans/registry-api.md`.

| # | Case | Expected | Branch |
|---|---|---|---|
| 23 | first start with `REGISTRY_SLOT_COUNT=10`, `REGISTRY_GRAPH_SLOT_COUNT=2` | ten idle slots of pool `ontop`, two of pool `neo4j`, generation 0 each; `GET /v1/slots` lists both with `pool`; `neo4j-slot-01` and `neo4j-slot-02` as identities | 44 |
| 24 | restart with `REGISTRY_GRAPH_SLOT_COUNT` lowered while a Neo4j slot above it holds a build; then released | the slot stays until released, is never reserved again; after release its row is gone | 44 |
| 25 | `REGISTRY_ENGINE_RISK=both` with `REGISTRY_GRAPH_SLOT_COUNT=0`; an unknown engine value | the start stops (exit 2), twice | 44 |
| 26 | reserve per pool: a build of a projection with engine `ontop` asks for pool `neo4j`; with engine `both` asks for both; asks for the same pool twice | 409 `build_state_conflict`; two slots, `slot_no` and `graph_slot_no` set, status `testing`; 409 `build_state_conflict` | 44 |
| 27 | publish a build of a projection in state `both` that holds only its Ontop slot; then with both slots and no membership record; then with both and the record | 409 `build_state_conflict`; 409 `membership_missing`; `live`, `build.switched` with `membership_count` | 44 |
| 28 | requested build per pool (REG-07 and REG-08 per pool): engine `neo4j` with 1 idle Neo4j slot and 5 idle Ontop slots; engine `both` with 2 idle in one pool and 1 in the other; engine `ontop` with 2 idle Ontop and 0 idle Neo4j | 503 `no_free_slot`, no row; 503 `no_free_slot`; 201 queued | 44 |
| 29 | claim of a request whose projection has engine `both` | `state.engine` is `both`; `state.free_slots` is the smaller idle count of the two pools | 44 |
| 30 | the switch: restart with `REGISTRY_ENGINE_RESEARCH=neo4j` after its builds held both slots | `slot_no` and `slot_identity` null on those builds, their Ontop slots `draining`; resolve returns `graph_slot_no`; the release of a draining Ontop slot works | 47 |
| 31 | membership: write; write the same ids again; other ids; unsorted ids; a wrong `count`; a wrong `sha256`; a `live` build | 200 with the count; 200, nothing changed; 409 `membership_already_recorded`; 422 `membership_mismatch` three times; 409 `build_state_conflict` | 44 |
| 32 | restricted-membership: a build holding `ISS-GL-0042` before the restriction, after it, after its removal; a build without the entity; an unknown build id; 51 ids | `false`, `true`, `false`; `false`; `null`; 422 `validation_failed` | 44 |
| 33 | **barrier**: restricted-membership by `ask-service`, `oversight-service`, `projection-builder`, `steward-query`, `first-builds`; membership write by `query-api` | 403 `caller_not_allowed` each time | 44 |
| 34 | **barrier**: the answer of restricted-membership | holds only `build_id` and the boolean per item: no projection, scope, entity, count or time | 44 |
| 35 | **barrier** (case 11 unchanged): `GET /v1/restrictions` by `projection-builder` after the pools exist | 403 `caller_not_allowed`: the builder never reads restrictions | 44 |
| 36 | retire a build with a membership record; then restricted-membership for it | retired; the record is still there, the answer is `true` or `false`, never `null` | 44 |
| 37 | fail a build of a projection in state `both` that holds two slots | both slots `draining`; the answer names `slot_no` and `graph_slot_no` | 44 |
| 38 | branch 54: the migration that moves `graph_slot_no` into `slot_no` | every live build has `slot_no` = its former `graph_slot_no`, `slot_identity` `neo4j-slot-<nn>`; the columns `graph_slot_no` and `pool` are gone | 54 |

## Choices made here

- Callers present the assertion only (as `allowed_calls` says). The wall filter on build
  listings therefore uses a `wall_scope` parameter that the trusted caller copies from the
  session token it holds.
- The restricted entities travel inside the resolve answer, so a query API instance needs one
  call per request and can never answer from a stale list.
- `registry-api` creates the build id (at claim) and owns the slot generation; the builder
  writes what it is given.
- A `previous` build keeps its schema and reader role but not its slot (ten slots, eight
  standing builds). Rollback reserves a slot again.
- Whether a build may be made is decided by the builder with the policy engine; the registry
  checks structure, gives the two counters the policy needs, and applies the two early refusals
  named below.
- `build.requested` is written here for requests by a service and by `query-api` for requests
  by a person; a request that is only returned again (`existing: true`) writes no second event.
- A person's request is refused early on the daily cap and on "no free slot" (so the query API
  can answer at once); the policy engine repeats both checks when the build is claimed.
- One idle slot is kept for standing builds: a requested build needs two idle slots. With eight
  standing builds and ten slots, one requested build can be live at a time.
- A request carries a `reason`. `rebuild_if_older_than_seconds` lets a caller say "rebuild only
  if the live view is old" in one call, decided inside the registry's transaction.
- A requested build can be expired early through its own route; the audit event of a new
  restriction carries a count, not the entities.
- `ask-service` may resolve a build and read build requests, but is never given a restricted
  entity.
- A failed build keeps the status `failed`; `retired_at` shows that its remains were dropped.
- Own code 404 `no_live_build` (instead of the general `not_found`) because the caller acts on
  it: it may offer to request a build.
- No route lists restrictions to `oversight-service`; the compliance screen reads them through
  `steward-query` (`state=all`).
- (Branch 41, drawing 07) Two pools while Neo4j replaces Ontop (until branch 54), each with its
  own count and its own spares; a requested build needs two idle slots in every pool its
  projection publishes to, so "Build one" works for agents on either engine.
- (Branch 41) The engine of a projection is a registry setting (`REGISTRY_ENGINE_<PROJECTION>`),
  committed in the rendered cell files with the pool sizes, so a switch and its undoing are one
  merge commit each. The query API's engine per contract is a separate setting of its own.
- (Branch 41) A build of a switching projection is live only after it passed in both pools;
  after the switch `slot_no` is null, and from branch 54 `slot_no` takes the Neo4j number.
- (Branch 41) The membership record is one row per entity id, kept beyond retirement as long as
  the audit trail; no route returns the ids. The restricted-membership route answers one boolean
  per build and needs no wall filter; `null` (no record) is read as "holds one" by its callers.
- (Branch 41) Writing the membership record writes no audit event of its own; `build.switched`
  carries the count.
