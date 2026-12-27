# Query plans

Drawing 08 (`architecture/08-query-plans-proposal`). Branch 56b. When no approved query fits a
question, the agent's model may write a **query plan**: a small JSON document in the words of its
contract (classes, relations, properties). The platform checks the plan, compiles it into a
read-only Cypher template inside the slot supervisor, runs it on the build of the session's
scope and time pair, and labels every fact it gives. The model never writes Cypher, and no
Cypher crosses the network.

This file is the single source for the plan's format, its vocabulary, the checks, the
compilation and the codes. The services' contracts point here:

| Contract | What it adds |
|---|---|
| `api/query-api.md` 6.6 | the platform operation `query_plan` |
| `api/neo4j-supervisor.md` 6.5 | `POST /v1/plan` in slot mode |
| `api/llm-gateway.md` 5.4 | the fallback step of a `guided` run |
| `api/agent-runtime.md` 7 | step 5 of `guided` mode, the fallback |
| `api/ask-service.md` 6.1 | the candidate operations, ranked by embedding |
| `api/web.md` 5.4.1 | the label of an answer built from a plan |
| `tokens.md` 4.4 | the mark `plan` |
| `generated-layout.md` 4.7 | `generated/plans/<contract>.json` and the tool |
| `api/opa-policy.md` 6.3 | `kind = "plan"` |

## 1. When a plan may be written

- Only for a contract that lists `query_plan` under `platform_operations` (`contract.yaml`): that
  is the switch, per contract, read at release time. The query API refuses `query_plan` with 404
  `not_found` for any other contract, and the policy refuses the kind `plan` for it
  (`operation_not_in_contract`). Since branch 56b the five agents' contracts list it.
- `caps.query_plan_steps` (`policy/caps.yaml`, 3) bounds the model steps of the fallback of a
  `guided` run (`api/llm-gateway.md` 5.4).
- Never across regions: there is no `query_plan__other_region`. Never in steward mode, never on
  the systems instance (`systems-query`).
- Approved queries come first. A `guided` run reaches the fallback only when steps 2 and 3 of
  `api/agent-runtime.md` 7 chose nothing; a `model` run is told, in its answer rules, to prefer
  an approved operation that answers the question exactly.

## 2. The vocabulary of a contract

The compiler writes `generated/plans/<contract>.json` for each contract that lists `query_plan`:

```json
{
  "contract": "research",
  "version": 1,
  "classes": {
    "Issuer": { "term": "ifp:Issuer", "label": "Issuer", "name": "name",
                "properties": { "countryCode": { "type": "string" }, "lei": { "type": "string" },
                                "name": { "type": "string" } } },
    "EsgAssessment": { "term": "ifp:EsgAssessment", "label": "EsgAssessment", "name": null,
                       "properties": { "totalScore": { "type": "decimal", "scale": 0 }, "...": {} } }
  },
  "relations": {
    "classifiedAs": { "term": "ifp:classifiedAs", "type": "CLASSIFIED_AS", "from": "Issuer", "to": "SectorNode" }
  },
  "limits": { "max_follow": 3, "max_depth": 3, "max_filters": 4, "max_properties": 6, "max_ids": 20,
              "max_limit": 100, "default_limit": 50, "max_in_values": 20, "max_string": 200 }
}
```

- `classes`: the classes of the contract's `terms.classes` that the projection holds, by local
  name; `label` and the properties (local name, type, scale) come from
  `generated/graph/label_map.json`. `name` is `"name"` when the class has the property
  `ifp:name`, otherwise null (the fact's label is then the id).
- `relations`: the relations of `terms.relations` that the projection holds and whose two ends
  are both in `classes`, by local name.
- Property types a plan may use: `string`, `integer`, `decimal` (scaled integers in the graph,
  `scale` from the label map), `date`, `boolean`. Every class also has `id` (string).
- The file is part of the release; the query API and the supervisor load it at start and stop
  the start if it is missing or does not match `label_map.json`.

## 3. The plan, version 1

```json
{
  "start":  { "class": "Issuer", "ids": ["ISS-GL-0001"], "where": [ { "property": "countryCode", "op": "eq", "value": "DE" } ] },
  "follow": [ { "relation": "assesses", "class": "EsgAssessment", "direction": "in", "depth": 1, "where": [] } ],
  "return": "start",
  "properties": ["countryCode", "EsgAssessment.totalScore"],
  "count": false,
  "group_by": null,
  "sort": { "property": "EsgAssessment.totalScore", "order": "asc" },
  "limit": 10
}
```

| Field | Required | Rule |
|---|---|---|
| `start.class` | yes | a class of the vocabulary |
| `start.ids` | no | 1 to `max_ids` ids (pattern of an entity id), usually from the facts of an earlier step |
| `start.where`, `follow[].where` | no | filters on that node, at most `max_filters` in the whole plan |
| `follow` | no | 0 to `max_follow` steps; each goes from the node before it |
| `follow[].relation` | yes | a relation of the vocabulary that joins the class before it and `follow[].class` |
| `follow[].class` | yes | the class at the other end |
| `follow[].direction` | when needed | `out` (the node before is the relation's `from`) or `in`; required when both ends have the same class (`peerOf`, `suppliesTo`, `partOfSector`), otherwise inferred and, if given, must agree |
| `follow[].depth` | no | 1 (default) to `max_depth`; above 1 only when both ends have the same class |
| `return` | no | `start` or `last` (default `last`): the node each fact is about |
| `properties` | no | 0 to `max_properties` names: a property of the returned node, or `<Class>.<property>` of another node of the plan whose class appears once in it; the name and id of the returned node are always given |
| `count` | no | true: one fact with the number of distinct returned nodes, or one per group with `group_by` |
| `group_by` | no | with `count` only: a property of the returned node, or `<Class>.<property>` |
| `sort` | no | `property` as in `properties` (it is added to them when missing), or `count` when counting; `order` `asc` (default) or `desc`; without `sort` the facts are in id order (counts: largest first) |
| `limit` | no | 1 to `max_limit` (default `default_limit`) |

A filter is `{ "property", "op", "value" }`:

| `op` | Types | `value` |
|---|---|---|
| `eq`, `ne` | all | one value of the property's type |
| `lt`, `lte`, `gt`, `gte` | integer, decimal, date | one value |
| `contains`, `starts_with` | string | a string, compared without regard to case |
| `in` | string, integer | a list of 1 to `max_in_values` values |

Values: strings at most `max_string` characters; a decimal as a JSON number or a decimal string,
with at most the property's `scale` decimals; a date as `YYYY-MM-DD`. No other key is allowed
anywhere (`additionalProperties: false`). The JSON schema of the tool (section 6) encodes the
shapes; the checks of section 4 encode the rest.

## 4. The checks

`ifp_common.query_plan.check(plan, vocabulary)` returns the plan in its canonical form (defaults
filled, directions inferred, names resolved) or raises `PlanInvalid(reason)`. The query API runs
it before it calls the slot, and the supervisor runs it again on what it receives. The reasons
are words, never caller text:

`shape`, `unknown_class`, `unknown_relation`, `relation_does_not_join`, `direction_needed`,
`direction_wrong`, `depth_not_allowed`, `unknown_property`, `ambiguous_class`, `op_not_allowed`,
`value_type`, `too_many_follows`, `too_many_filters`, `too_many_properties`, `too_many_ids`,
`too_many_values`, `group_needs_count`, `sort_not_returned`, `limit`.

The query API answers 422 `plan_invalid` with `error.detail.reason` (and the reason in the
message); the agent runtime hands it back to the gateway as `error_reason` beside the code, and a
model sees `the operation was refused: plan_invalid (<reason>)` and may write a corrected plan in
its next step.

## 5. The compilation

`ifp_common.query_plan.compile(plan, vocabulary)` turns a checked plan into a template dict of
the same shape as `generated/templates/<contract>/<operation>.json` (`kind: graph`,
`deny: true`, `engines: [neo4j]`, `identity_check: true`, `operation: query_plan`), with the
bound parameters beside it. The rules:

1. The first line is the build match every template has:
   `MATCH (_b:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, region: $_region})`.
2. One path: node `n0` for `start`, then for each follow `-[r<k>:TYPE]->(n<k>:Label)` (or `<-`);
   with `depth` above 1, `-[r<k>:TYPE*1..<depth>]->`. Labels and types come only from the
   vocabulary, never from the plan's text.
3. `WHERE`: `n0.id IN $p_ids` for `start.ids`; each filter as `n<k>.<property> <op> $p<i>`
   (`contains`/`starts_with` on `toLower` of both sides); `NOT n<k>.id IN $deny` for every node
   of the path. Every value is a parameter; a decimal is bound as the scaled integer.
4. `RETURN DISTINCT` the returned node's `id` (`subject`), its name (`label`) when the class has
   one, each property as `c<j>`, and the returned node's provenance tags as `_prov_source`,
   `_prov_valid_from`, `_prov_valid_to`, `_prov_known_at`; then `ORDER BY` the sort column, the
   subject id, and `LIMIT limit + 1`.
5. With `count`: `RETURN count(DISTINCT n<r>) AS count` (one row), or
   `RETURN <group> AS grp, count(DISTINCT n<r>) AS count ... ORDER BY count DESC, grp`; the
   template is then `aggregate: true` with a `group_size` column, as a count template is
   (`generated-layout.md` 4.4).
6. The text is parsed and rendered by `ifp_common.cypher` and must pass the steward clause list
   (`STEWARD_CLAUSES`, no function outside `TEAM_FUNCTIONS`); the supervisor checks it again with
   `EXPLAIN` (query type `r`) before it runs it in a READ transaction with the graph timeout, the
   row limit and the byte cap of every template.
7. The statement of a fact is written by the compiler from the plan, never by the model:
   `"{label} ({Class}); <property> {c1}, <property> {c2}."` (no properties: `"{label} ({Class})."`);
   counts: `"{count} {Class} in this view."` and `"{grp}: {count} {Class}."`.

The compiled text and its SHA-256 are deterministic for a plan and a vocabulary: the same plan
compiles to the same text in the query API and in the supervisor.

## 6. The tool

The compiler adds `query_plan` to the tool list and the OpenAPI document of the contract
(`api/query-api.md` 6.6). Its description lists the vocabulary in one compact line per class and
relation (for example `Issuer(id, name, countryCode, lei)`,
`suppliesTo: Issuer -> Issuer (out: the customers; in: the suppliers)`), so that a small model
sees the words it may use; its input schema is the plan's JSON schema with `class` and
`relation` as enums of the vocabulary. The local model's reply in the fallback step is held to
that schema by the llama.cpp server's grammar for tool calls.

## 7. Facts, envelope and label

The envelope is that of a template operation (`api/query-api.md` 5.1), kind `graph`, with
`operation = { contract, name: "query_plan", template_version: "plan-1", surface, plan }` where
`plan = { "sha256": <of the canonical plan>, "canonical": <the canonical plan> }` (`operation` is an
open object, so the envelope keeps exactly the fields of `tokens.md` 4.3). Every fact carries the
mark `"plan"` in `marks` (`tokens.md` 4.4 gains the mark). The web shows the answer with the label "Built for this
question, not a reviewed query" and the plan under the facts (`api/web.md` 5.8). Restrictions,
the withheld block, citations and the time pair are as for every answer.

## 8. Audit

`query.opened`: `ids.operation = "<contract>/query_plan"`, payload
`{ "kind": "parameters", "json": <the plan as received> }`, as for every operation. `query.closed`:
the fields of every query plus `plan_sha256` and `cypher_sha256`; two payloads, the envelope
(`kind: envelope`) and the compiled text (`{ "kind": "parameters", "json": { "compiled_cypher": <text> } }`,
no new payload kind). So a reader of the trail sees the plan, the exact Cypher that ran and the
facts it gave.

## 9. Codes

| Code | Status | Where | When |
|---|---|---|---|
| `plan_invalid` | 422 | query API, supervisor | a check of section 4 failed (`detail.reason`) |
| `plan_not_compiled` | 422 | supervisor | the compiled text did not pass the clause list or `EXPLAIN` said it is not read-only (never expected: a fault of the compiler) |
| `not_found` | 404 | query API | the contract does not list `query_plan`, or plans are switched off |

## 10. Limits of version 1

No filter on a relation's attributes; no optional paths; no arithmetic; one path per plan (no
branches). A question needing more is answered in several steps (`api/llm-gateway.md` 5.4) or
refused. Plans used often are to be read by a person and promoted to approved templates (left-out
item 27).
