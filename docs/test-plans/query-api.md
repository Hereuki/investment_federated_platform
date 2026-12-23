# Test plan - query-api (four instances)

| | |
|---|---|
| Element | One image, four instances per cell: `query-api-<cell>` (agents), `steward-query-<cell>` (steward route), `systems-query-<cell>` (other internal systems), `xregion-query-<cell>` (answers the cross-region broker with totals only; its cases are in [xregion-broker.md](xregion-broker.md)) |
| Folder | `services/query-api/` |
| Design | sections 2.3, 3.2, 3.3, 4.2 (steps 10-13), 4.5, 5.2, 7.2, 14 |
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
7. Run the identity probe against the build's one-row identity table; then fill the template through typed
   encoders and send it to the slot's supervisor with the assertion and the session token.
8. Serve the plain-SQL operations under the build's own database user, with the same probe: `semantic_search`,
   `series_at`; and `latest_value` from `live-db` under row-level security.
9. Remove anything on the restriction list; shape rows to the contract; return a signed envelope with
   provenance, the build's "synthetic" stamp, the per-view withheld count and the audit record id.
10. `restriction_check`: list the facts of stored envelopes that today's restrictions hide (reopening a stored
    answer is `ask-service`'s read of a turn, which fetches it from the audit service with the session token
    and then calls this path). `request_build`: queue a build for an earlier time pair within the caps.
11. Show a caller only its own contract's OpenAPI document and tool list.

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
| QRY-08 | L1 | A parameter of the wrong type; a string parameter containing SPARQL syntax (quotes, braces, a second statement) | Wrong type: refused. Injection: the value is encoded as a literal and matches nothing, or is refused; the query that reaches Ontop has the template's shape only | design 3.2 |
| QRY-09 | L1 | No live build for the scope and time pair | Refused "no view for that date" with the offer to request one; not an empty result | decision D8 |
| QRY-10 | L1 | The live build is older than the contract's freshness guarantee | Refused "view too stale for this agent" | drawing 01 quality and freshness |
| QRY-11 | L1 | The audit client fails on `query.opened` | Refused; no data source is contacted | audit rule |
| QRY-12 | L2 | The registry (faked) points at a build whose identity row names another wall scope | Refused "build identity mismatch"; an alarm event is audited; no rows are returned | fix D1 |
| QRY-13 | L2 | The same wrong pointer for `semantic_search` and `series_at` | Same refusal and alarm | fix D1 |
| QRY-14 | L3 | A fact of the build is added to the restriction list; call again | The fact is absent; the envelope shows no per-answer count of removed items; the standing notice flag is set | fix B5, EP3 |
| QRY-15 | L3 | `semantic_search` for a phrase that appears only in a document behind `M-EU-002`, with a {`M-EU-001`} session | No result contains the marker of `M-EU-002` | EP2, EP3 |
| QRY-16 | L3 | `latest_value` with time pair "latest"; then with an earlier pair | First: a value labelled live. Second: refused | fix E4 |
| QRY-17 | L3 | `latest_value` for an instrument whose live row sits behind `M-EU-002`, with a {`M-EU-001`} session | No row (hidden by row-level security in `live-db`) | fix C3 |
| QRY-18 | L4 | Compare the REST operation list and the MCP tool list of every contract | Identical names, parameters and result schemas | design 5.2 |
| QRY-19 | L4 | The same operation over REST and over MCP with the same token | The same facts | design 5.2 |
| QRY-20 | L1 | Ask for another contract's OpenAPI document or tool list | Refused | design 5.2 |
| QRY-21 | L3 | Reopening a stored answer (`ask-service` read of a turn, then `restriction_check`) by the owner; by another person with the same wall scope | Owner: returned. Other: refused by the audit service's own check | fix B2 |
| QRY-22 | L3 | `request_build` for an earlier time pair, within caps; then above the per-person cap | First: queued, progress reported, then answered from the temporary build, with sources lacking an availability date named as left out. Second: refused | decision D8, fix E4 |
| QRY-23 | L4 | From `query-api` (agents' instance), resolve and connect to the steward Ontop endpoints and to `record-db` | No route | fix C4, design 14 |
| QRY-24 | L3 | `steward-query`: a free-form read with a steward session; then the all-walls endpoint without, and with, an approved session | First: rows behind no wall only. Without approval: refused. With approval, inside its time limit: rows of every wall; after expiry: refused | decision Q3, fix C1 |
| QRY-25 | L3 | `systems-query`: the sample system calls its two operations with a "no wall" token bound to its key | Two signed envelopes; each call audited with the system's name | decision D13, fix G1 |
| QRY-26 | L3 | `systems-query`: the same token without the system's assertion; a token with a walled scope | Both refused | fix G1 |
| QRY-27 | L4 | Generated requests against every OpenAPI document (`contract-tests`) | No response breaks its schema; every error has the standard error body; no 5xx | conventions: errors |
| QRY-28 | L1 | `catalog_lookup` with a {`M-EU-001`} session | Entries describing `M-EU-002` or `RL-EU-01` data are absent | fix B3 |
| QRY-29 | L2 | The per-contract fallback switch "stored SQL" is on for the slice template | The same facts as through Ontop | decision D14 |
| QRY-30 | L4 | Search the four instances' logs for marker values and questions | None found | conventions: logs |
| QRY-31 | L1 | Start the service | `release.loaded` carries the fingerprint of the baked contracts, mappings and policy data | fix E2 |

## Test data

- The slice build ({`M-EU-001`}, Risk) and a second build ({`M-EU-002`}) with marker values.
- The expected answers of the Risk contract's test questions, computed in SQL over the record tables.
- A fake registry that can point at the wrong build (L2).
- A registered sample system with its key.

## How to run

```
docker compose build python-base
docker build --target test services/query-api
docker compose -f services/query-api/compose.test.yaml -p ifp-test-query run --rm test
```

L2 uses a serving database holding two small fixture builds. L3 and L4 cases run in `slim-tests`,
`wall-tests` and `contract-tests`.
