# Changes after the review of the contracts

The contracts in this folder were written by four writers. Two reviewers then checked them: one
looked for places where two files disagree ("fit"), the other for requirements of the design
that no contract covered ("coverage"). They reported 46 findings: 5 blockers, 26 major and 15
minor. This file lists each finding and what was done. A **blocker** is a finding that would stop
the first start or break a requirement of the owner. A **stated limit** is a weakness that is
written down on purpose instead of being hidden.

Result: 46 of 46 findings were applied. None was rejected. Where a finding offered two ways out,
the choice is named in the row. Section 3 lists what is still open for the builders.

## 1. Findings

### 1.1 Reviewer "fit" (files that disagreed)

| # | Severity | Finding | What was done | Where |
|---|---|---|---|---|
| 1 | blocker | The health check of the embedding container used a tool the image does not have | fixed: the check uses `bash` built-ins (`/dev/tcp`), start period 300 s | `topology.yaml`, `api/embedding.md`, `api/jobs.md` |
| 2 | blocker | The catalog refused (422) the source stamps of a product without a score or a load, so no build could be published | fixed: a registered product answers with nulls; 422 only for an unregistered product; `quality_score` and `last_loaded_at` may be null | `api/catalog-api.md` 5.6, `data-model.md`, `tokens.md` 4.4, `api/projection-builder.md` |
| 3 | major | Standing builds were never rebuilt | fixed: a refresh loop in the builder (`BUILDER_REFRESH_SECONDS`, `STANDING_REBUILD_AFTER_HOURS` 84, reasons `age` and `new_data`), column `reason` on a build request | `api/projection-builder.md` 9, `api/registry-api.md` 5.6, `data-model.md`, `topology.yaml` |
| 4 | major | The portal's path rule refused glossary terms such as `ifp:Issuer` | fixed: the rule allows upper-case letters, `:` and `%`; the path is passed on as received | `api/portal.md` 7.7, test P33 |
| 5 | major | The steward views could not read their tables (rights of the caller) | fixed: steward roles get SELECT on the tables under their views; rejected records are read through an owner-rights view for the all-walls role only | `data-model.md` 2 and 2.9 |
| 6 | major | The compiled contract file `contracts/<contract>.json` had no schema; the image table was incomplete | fixed: schema and example; image table completed | `generated-layout.md` 7.1, 7.10, 7.11 |
| 7 | major | Who verifies Keycloak tokens with which keys was unclear; the `azp` rule refused every cross-region session | fixed: key table per verifier; `azp` exception for `POST /v1/xregion-sessions` only | `tokens.md` 2.1, 2.5, 8.7, `api/keycloak-realm.md` 9 |
| 8 | major | A long conversation ended in 413 | fixed: the gateway drops the oldest turns of the history and reports `history_turns`; 413 is left for one hand-back that cannot fit, which ends the run as `failed` (`transcript_too_large`) | `api/llm-gateway.md` 6.2, 6.4, `api/ask-service.md`, `api/agent-runtime.md` |
| 9 | major | A refusal by the model was described in three ways | fixed: one code, `model_refused`; `ask-service` files the turn as `refused` with a receipt reference | `api/llm-gateway.md` 7.3, `api/ask-service.md` 6, `api/audit-service.md`, `api/portal.md` 8.4 |
| 10 | major | The README named a folder that does not exist; three containers had no contract | fixed: README section 2 maps every service and job to its file; new contracts for the systems door, the sample system and the outbound proxy | `README.md` 2, `api/api-door.md`, `api/sample-system.md`, `api/llm-egress.md` |
| 11 | major | The cross-region envelope field `origin`, the tool name and other additions existed only in the broker's contract | fixed: the additions are made in the shared files; one naming rule for the tool and the envelope | `tokens.md` 3.3, 4.3, 4.6, 8.3, `generated-layout.md` 7.4, `api/query-api.md` 9.1, `api/llm-gateway.md` 6.4 |
| 12 | major | Readers compared the scope of an envelope whose `build` is null | fixed: one table of reader rules (null `build`, `origin` set, else scope equality) | `api/query-api.md` 5.5, `api/llm-gateway.md` 6.2, `tokens.md` 4.3 |
| 13 | major | The rule "decimals are strings with eight places" contradicted the examples | fixed: eight places only for series and live values (`numeric(20,8)`); other decimals keep the scale of their column | `api/query-api.md` 6.2 |
| 14 | major | Steward calls relayed by the portal timed out after 10 s | fixed with the first way offered: `RELAY_TIMEOUT_SECONDS` 150 in the portal and in `ask-service` | `api/portal.md` 3 and 7.7, `api/ask-service.md` 5.9 |
| 15 | minor | A too-small group from the other cell: refuse or trim? Two settings for one number | fixed: the home side refuses the whole result (502 `xregion_remote_invalid`); the three cross-region numbers have one source, `policy/caps.yaml` | `api/query-api.md` 9, `api/xregion-broker.md` 7, `api/session-service.md`, `generated-layout.md` 5 |
| 16 | minor | "Built at" was `live_at` in one place and `published_at` in another | fixed: `built_at` = `published_at` everywhere; examples aligned | `tokens.md` 4.3, `api/ask-service.md`, `api/registry-api.md` 5.1, `api/portal.md`, `data-model.md` |
| 17 | minor | `no_free_slot` missing from the error table; a build status `queued` that no row can have; `requested_by` too narrow | fixed | `api/registry-api.md`, `data-model.md` |
| 18 | minor | Two requested builds of one test could not both be live; no way to end one early | fixed: `POST /v1/builds/{build_id}/expire` and the builder command `expire`; the test runs its pairs one after the other | `api/registry-api.md` 5.14, `api/projection-builder.md`, `demo-world.md` 7.2 |
| 19 | minor | Credential wording of allowed calls; an unused call; a missing door route | fixed: "assertion; + session where the path needs it"; the call `steward-query` to `catalog-api` is removed; the door forwards `/.well-known/oauth-protected-resource/*` | `topology.yaml`, `api/api-door.md` |
| 20 | minor | The welcome banner's "local model" line had no source | fixed: an informational readiness check `local_model`, reported but never changing the status | `api/jobs.md` 6, `api/portal.md` 7.1, `api/ask-service.md` 5.8, `README.md` 4.3 |
| 21 | minor | Small disagreements between portal, `ask-service`, web and agent runtime | fixed: follow-up `agent` rule, missing codes, `cross_region` in the receipt example, test 16 | `api/portal.md`, `api/web.md` 6, `api/agent-runtime.md` |

### 1.2 Reviewer "coverage" (requirements nobody covered)

| # | Severity | Finding | What was done | Where |
|---|---|---|---|---|
| 22 | blocker | Totals across regions, which the owner requires, were behind an optional profile | fixed: the broker and both cross-region query instances are part of the default start; the memory plan was redone to stay at the ceiling | `topology.yaml`, `topology.md`, `api/xregion-broker.md`, `api/query-api.md` 9 |
| 23 | blocker | Health checks of Keycloak and the embedding container could not run in their images | fixed: `bash` built-ins; a skeleton test fails unless every standing container is healthy | `topology.yaml`, `topology.md`, `api/keycloak-realm.md`, `api/embedding.md` |
| 24 | blocker | The owner's conditions for the query translator (accepted alerts written down, a fall-back kept) were missing, and one line contradicted them | fixed: section "Dependency risk" with the accepted alerts and the reserved fall-back (translation at build time, `translated_sql`, setting `QUERY_ENGINE`) | `api/ontop-supervisor.md` 10, `generated-layout.md` 7.5, `api/query-api.md` |
| 25 | major | No screen for a cross-region question | fixed: the switch "Add totals from the other cell" with its fixed notice, receipt and fact wording | `api/web.md` 5.3, `api/portal.md` 7.9 |
| 26 | major | The database check passed before the database accepted network connections | fixed: `pg_isready` over TCP; every service retries its first connection for 60 s | `topology.yaml`, `README.md` 3 |
| 27 | major | With one command, nothing built the shared base images first | fixed: build-only jobs for the base images and `additional_contexts` in each build; needs Compose 2.22 or newer | `topology.yaml`, `topology.md`, `README.md` 3 |
| 28 | major | One timing for every health check; slow starters were killed | fixed: per-container overrides and `start_interval` | `topology.yaml` |
| 29 | major | No loop brought a cell back to its eight standing builds after a failure | fixed with finding 3: the refresh loop also asks again for a standing build that is missing (reason `repair`) | `api/projection-builder.md` 9, `api/registry-api.md` |
| 30 | major | The date "as of" of a standing build moved with the clock, so planted expected values would drift | fixed: `IFP_DEMO_DATE` (2026-12-18) fixes `:as_of` and the series window | `demo-world.md` 1, `data-model.md` 2.8, `api/projection-builder.md`, `topology.yaml` |
| 31 | major | A projection that lists the tick stream would copy ticks into a build | fixed: no projection may list a stream product (compiler code `stream_source_in_plan`); ticks reach an answer only through the live store | `generated-layout.md` 7.6, `demo-world.md` 3 |
| 32 | major | A standing Keycloak administrator with a demo password | fixed: no administrator exists while the stack runs; a temporary one is an operator action | `api/keycloak-realm.md` 9.5, `topology.yaml` |
| 33 | major | The broker's list of "what others must add" was stale | fixed: all additions are made; the section now says where each lives | `api/xregion-broker.md` 12 |
| 34 | major | The helper `KeycloakVerifier` could not verify with keys fetched through the session service | fixed: `KeycloakVerifier(issuer, jwks_source, audience, allowed_azp, cache_seconds)` and `session_service_jwks` | `tokens.md` 8.7 |
| 35 | major | Restriction events carried entity names to readers who must not see them | fixed: the event carries a count; restriction and approval events are read only with an oversight session (`flags.oversight`) | `api/registry-api.md`, `api/audit-service.md` 5.5, `api/opa-policy.md`, `tokens.md`, `api/oversight-service.md` |
| 36 | major | The outbound proxy had no contract | fixed: new contract; it forwards to exactly one host and port | `api/llm-egress.md` |
| 37 | major | The wall table could be written by the loader; the live store has one barrier | fixed: the table is written by the owner role only. The live store's single barrier is recorded as a stated limit | `data-model.md` 2.4, `api/ingest.md`, `api/query-api.md` |
| 38 | major | No screen for the second person who approves all-walls access | fixed: screen `/steward/approvals` and the request forms | `api/web.md` 5.8, 5.9 |
| 39 | minor | A turn the model refused was filed as answered | fixed with finding 9 | `api/ask-service.md` 6 |
| 40 | minor | `sources_left_out` had no source | fixed: the registry stores it with the build and returns it on resolve | `api/registry-api.md` 5.11, `data-model.md`, `api/ask-service.md` |
| 41 | minor | The cut-off sentence for a view with left-out sources was missing | fixed | `data-model.md` 2.8, `api/projection-builder.md` |
| 42 | minor | "Each session" of all-walls access was not defined | fixed: one approved window of at most 1800 s; a new window needs a new approval by a named second person | `api/session-service.md` |
| 43 | minor | A requested build could take the last idle slot | fixed: a requested build needs two idle slots, a standing build one | `api/registry-api.md` 5.6, `api/opa-policy.md` |
| 44 | minor | README section 2 did not list the files | fixed with finding 10 | `README.md` 2 |
| 45 | minor | Six small mismatches (image table, audit example, `path` field, model pins, first-builds limit, an allowed-call purpose) | fixed, all six. The model pins must be real values, written by `tools/pin_models.py` | `generated-layout.md` 7.1, `api/audit-service.md`, `api/jobs.md`, `topology.yaml` |
| 46 | minor | Known weaknesses were not written down | fixed: lists "Stated limits" | `tokens.md` 7, `api/portal.md`, `api/llm-gateway.md` |

## 2. Gaps the writers reported themselves

| Gap | What was done |
|---|---|
| README pointed to `services/` although the files are in `api/` | fixed (finding 10) |
| A neutral reason for closing a session that filed no answer | added `work_done` and `expired` to the close reasons (`data-model.md`, `api/session-service.md`, `api/audit-service.md`) |
| `model_route` value `stub` | removed; the values are `local` and `hosted` |
| Column `id_token_enc` in the portal's session | removed; the portal keeps no ID token |
| Code `live_feed_unavailable` | removed; no service produces it. The live store answers `live_db_unavailable` |
| Example and caps of `policy/data.json` | completed (`generated-layout.md` 7.8); the caps are eight numbers |
| Format of the catalog lists (`products.json`, `glossary.json`) | defined (`generated-layout.md` 7.11) |
| Reason code for a public row without an approver | kept `missing_wall_tag`, with `reason_detail` `public_approved_by` (`api/ingest.md`) |
| One shared routine to fill a query template | `ifp_common.templates.fill` (`tokens.md` 8.11, `generated-layout.md` 7.1) |
| How a reader learns that a source is below the quality target | the reader compares `provenance.quality_score` with the contract's `min_quality_score` (`generated-layout.md` 7.10) |
| `plan_mode` set in two places | the policy file is the default; a non-empty gateway setting wins (`generated-layout.md` 7.8) |
| OPA decision id, the identity list of the key job, a reference to a file `api/ontop.md` | already consistent; nothing to change |

## 3. Additions that no finding asked for, and what builders must still know

Added so that the fixed files agree:

- The demo had no aggregate operation, although cross-region totals are now part of the default
  start. Added: operation `holding_totals` of the `risk` contract, two planted groups per mandate
  (3 and 17, 6 and 14) and the cross-region test question `risk-x1` (`demo-world.md` 3, 7.3, 8).
- Example epoch numbers in tokens were three days off the example dates; they now match
  `2026-12-21T09:15:00Z`.

Open items:

| Item | Why it is open |
|---|---|
| Health checks written with `bash` built-ins (Keycloak, embedding container) | they depend on `bash` being in the pinned images; confirm at the first build. The skeleton test catches a failure |
| `additional_contexts` with `service:` and `start_interval` | need Docker Compose 2.22 or newer and Docker Engine 25 or newer. `preflight` runs inside the stack and cannot check the Compose version |
| The temporary Keycloak administrator (`bootstrap-admin`) | the command's flags must be confirmed on the pinned Keycloak version. Test K15 is an operator check, not an automatic test |
| Memory plan | the limits add up to exactly the ceiling of 48 GiB (49152 MiB). There is no headroom; a new container needs a limit taken from another |
| Accepted alerts of the query translator's image | the table lists what is known; findings of an image scanner must be added when the image is first scanned. None was invented |
| Fall-back "translate at build time" | reserved, not built: the compiled SQL is committed for one operation (`risk/fund_holding_weight`) so that the equivalence test exists |
| Model pins (`pins.json`) | must hold real revision, size and hash values before the first start; `tools/pin_models.py` writes them |
| Stated limits | the live store and the "what may be sent to a model" check have one barrier each; the other cell's envelope key is trusted at first use; one requested build is live at a time per cell |
