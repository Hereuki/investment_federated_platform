# Changes after the review of the contracts

> **Drawing 07 (2026-12-25).** This is a history file. Where it says Ontop, SPARQL, the steward
> endpoints or the translator, it describes the design of that time. Ontop was removed in branch 54,
> when Neo4j had replaced it (`docs/design/decisions.md` 4a; `docs/plan/delivery-plan.md`, phase H);
> the rows below are the record, and the current contracts describe the Neo4j design.

The contracts in this folder were written by four writers. Two reviewers then checked them: one
looked for places where two files disagree ("fit"), the other for requirements of the design
that no contract covered ("coverage"). They reported 46 findings: 5 blockers, 26 major and 15
minor. This file lists each finding and what was done. A **blocker** is a finding that would stop
the first start or break a requirement of the owner. A **stated limit** is a weakness that is
written down on purpose instead of being hidden.

Result: 46 of 46 findings were applied. None was rejected. Where a finding offered two ways out,
the choice is named in the row. Section 3 lists what is still open for the builders.

Section 4, "After the skeleton", was added later: what the first build of the whole stack
showed, and what was decided for each gap it found.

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
| Health checks written with `bash` built-ins (Keycloak, embedding container) | they depend on `bash` being in the pinned images; confirm at the first build. The skeleton test catches a failure. *Closed by the skeleton: both images have `bash`, and since section 4 every HTTP probe but three is written this way* |
| `additional_contexts` with `service:` and `start_interval` | need Docker Compose 2.22 or newer and Docker Engine 25 or newer. `preflight` runs inside the stack and cannot check the Compose version |
| The temporary Keycloak administrator (`bootstrap-admin`) | the command's flags must be confirmed on the pinned Keycloak version. Test K15 is an operator check, not an automatic test |
| Memory plan | the limits add up to exactly the ceiling of 48 GiB (49152 MiB). There is no headroom; a new container needs a limit taken from another. *Still so after section 4; measured use is in `topology.md`, section 7* |
| Accepted alerts of the query translator's image | the table lists what is known; findings of an image scanner must be added when the image is first scanned. None was invented |
| Fall-back "translate at build time" | reserved, not built: the compiled SQL is committed for one operation (`risk/fund_holding_weight`) so that the equivalence test exists |
| Model pins (`pins.json`) | must hold real revision, size and hash values before the first start; `tools/pin_models.py` writes them |
| Stated limits | the live store and the "what may be sent to a model" check have one barrier each; the other cell's envelope key is trusted at first use; one requested build is live at a time per cell |

## 4. After the skeleton

The walking skeleton (branch 01) was built against these contracts, put together, reviewed and
fixed. Three reports named where the contracts were silent, wrong, or not followed: the
integrator's 43 gaps, the reviewer's findings (M1 to M3, m1 to m11, and ten differences between
the built parts and the `api/` contracts), and the fixer's seven gaps and open points. Every one
is in the tables below, with one of three decisions:

- **(a)** the contract takes over what the skeleton does. "Where" names the contract file.
- **(b)** the contract stays; the skeleton changes later. "To do in branch NN" says what.
- **(c)** nothing to do, and why.

Section 4.1 holds the points that needed a decision and a measurement. Every figure there was
measured on one machine (Windows 11, Docker Desktop, 12 processors, 62.7 GB for Docker, swap
on, Engine 29.10.2, Compose v5.8.1) on the idle skeleton: 102 standing containers, every
in-house service a stub. A figure marked "estimate" was not measured.

### 4.1 Settled with measurements

**Health check load.** The contract had a Python one-liner as the probe of every in-house
container and an interval of 10 seconds.

| | Before | After |
|---|---|---|
| Probe of an in-house container | `python -c "import urllib.request ..."` | `bash` built-ins: open the port, send `GET /healthz`, read the status line |
| Probe of an Ontop container | `python /opt/ifp/supervisor/healthcheck.py` | the same bash probe against `/readyz` |
| Probe of Kafka | `kafka-broker-api-versions.sh` (starts a Java program) | bash: one ApiVersions request of the Kafka protocol |
| Interval after the start phase | 10 s | 30 s |
| Start phase | every 2 s inside 30 s (300 s for five slow starters) | every 2 s inside 120 s (300 s for the same five) |
| Unhealthy after | 12 failures (2 minutes) | 4 failures (2 minutes) |
| Processor time of one probe, with its `docker exec` | Python 0.76 s; Ontop script 0.77 s; Kafka tool 7.3 s measured with the container's own checks running, about 4.6 s net (estimate) | bash 0.12 s (in-house), 0.21 s (Ontop); `docker exec true` alone: 0.11 s |
| Idle load, sum of `docker stats` CPU over the 102 containers, samples 20 s apart | 597, 563, 1047, 511, 913, 812, 158 % (7 samples, mean 657 %: 6.6 of 12 processors) | 56, 88, 141, 110, 80, 42, 49 %; 22, 31, 51, 49, 58, 124, 31 %; after a second start 72, 56, 58 % (17 samples, mean 66 %: two thirds of one processor) |
| Idle memory, sum over the 102 containers | 9.2 to 9.4 GiB | 9.1 to 9.2 GiB |
| `kafka-<cell>` memory peak of 512 MiB | 512 (its limit; 6 MiB in swap) | 340 and 346 |

The "before" samples were taken with nothing else running on the machine; during the "after"
samples other work used between one and twelve processors, so the "after" figures are not
flattered. The probes were measured while the stack was up, so each figure includes some
waiting for a busy machine; their ratio is what matters. How Docker times its checks was
measured too and is written in `topology.md`, section 5.5. No image changed: `bash` is already
in every image that needs it.

**Start time.** `docker compose up --build -d` on kept volumes and images took 163 s before
the change (nothing else running on the machine). After it: 301 s for the first start, which
also made every container anew from the changed files while other work used several
processors, and 184 s for the next one, with other work using about one processor. The check
still runs every 2 seconds while a container starts, so the change gives no reason for a
slower start; a comparison under equal conditions was not made.

**Memory.** `audit-anchor-<cell>` 32 -> 64 MiB; `identity-db` 256 -> 192 MiB; the total stays
49,152 MiB.

| Tried with `--memory X --memory-swap X` (no swap), a probe every 2 s and 8 `docker exec` at once | 32 MiB | 40 MiB | 48 MiB | 64 MiB |
|---|---|---|---|---|
| `audit-anchor` (plain-socket stub), Python probe | killed | killed | ok, peak 43 | ok, peak 43 |
| `audit-anchor`, bash probe | ok, peak 24 | - | ok, peak 24 | ok, peak 24 |
| a FastAPI stub (`llm-egress`), Python probe | - | - | killed | ok, peak 60 |
| a FastAPI stub, bash probe | - | - | ok, peak 41 | ok, peak 42 |

With the bash probe 32 MiB would hold for today's stub, but the real `audit-anchor` is an
in-house service like the others and a FastAPI process needs about 42 MiB, so 64 it is.
`identity-db` peaked at 45 MiB of 192 after the sign-in checks (Keycloak's 17 users). The
other 64 MiB containers (`llm-egress`, `sample-system`, `tick-replay`) peak at about 40 MiB as
stubs; that leaves about 20 MiB, which one `docker exec python` inside the container would use
up. On the full stack after the change: no container was restarted or killed for lack of
memory, and `audit-anchor` peaked at 21 MiB.

**Hardening.** `topology.yaml` now states the hardening of every image (`hardening` on the
image entries; the in-house defaults for in-house images), and the renderer reads it there.
Each line was tried in throw-away containers with new volumes (first and second start) and then
on the whole stack: all 102 containers healthy, none restarted, `docker inspect` shows what the
contract says.

| Image | Result |
|---|---|
| `ifp/postgres` (13 containers) | read-only root, `/tmp` and `/var/run/postgresql` in memory, no new privileges, all capabilities dropped but five: CHOWN, DAC_OVERRIDE, FOWNER, SETGID, SETUID. With none: the first start fails (cannot change the owner of the data folder). Without DAC_OVERRIDE: the first start works and the second fails |
| `ifp/keycloak` | read-only root, no capability, no new privileges. Needs a second memory file system at `/opt/keycloak/data/transaction-logs` (owner uid 1000): without it Keycloak starts but logs three warnings `ARJUNA048006` and takes twice as long. With it: no such warning, realm `ifp` with 17 users, `master` with none |
| `ifp/opa` | read-only root, no memory file system, no capability, no new privileges |
| `ghcr.io/ggml-org/llama.cpp` | uid 10001 instead of the image's root, read-only root, `/tmp` in memory, no capability, no new privileges; a chat request was answered |
| `ghcr.io/huggingface/text-embeddings-inference` | the same; embeddings were returned |
| `apache/kafka` | no capability, no new privileges. **Not** read-only: at every start the image writes its configuration into `/opt/kafka/config`, and Kafka writes its own logs into `/opt/kafka/logs`. With both folders on memory file systems it starts, but the logs would then grow inside the 512 MiB limit. Left writable; stated in `topology.md`, 5.6. Two memory file systems were added later for the volume paths the image declares (4.6) |
| `ifp/edge`, `ifp/api-door` | as the skeleton had them (read-only, `/tmp`, no capability, no new privileges); now fields of the contract |
| `ifp/web-dev` (profile `dev`) | not hardened and not tried |

**Stop.** `docker compose stop` on the whole stack:

| | Before | After |
|---|---|---|
| Time | 43 s | 46 s |
| Exit code 0 | 65 | 67 |
| Exit code 143 | 53: the 51 in-house containers that run Uvicorn, 2 Kafka | 54: the same, and Keycloak |
| Exit code 137 (killed) | 3: Keycloak and the two local models, which needed more than Compose's 10 seconds when 102 containers stop at once | 0 |

Decisions: every container gets 30 seconds (`conventions.stop`, rendered as
`stop_grace_period`). The contract wants **exit code 0** from an in-house service
(`README.md`, section 3, "Stop"). The 143 of the in-house containers has one cause, measured in
a container of `ifp/python-base`: Uvicorn 0.58.0, started from its command line, finishes a
clean shutdown and then raises SIGTERM again on purpose. The same application started by a
small launcher that sets its own SIGTERM handler (`sys.exit(0)`) before `uvicorn.run(...)`
exits with 0 after the same clean shutdown. The fix belongs to `libs/ifp_common` and is a to-do
(4.5, branch 03). Kafka's and Keycloak's 143 is the normal answer of a Java program to SIGTERM
and is accepted.

**Embedding status codes.** Measured on the running image (1.10.1): 33 inputs give 422
`Validation`, an empty input gives 400 `Empty`, a malformed request 422 or 400 with a
plain-text body. The contract said 413. `api/embedding.md` now holds the measured codes and one
rule: every 4xx except 429 is a caller error and is never retried.

### 4.2 The integrator's gaps

| # | Gap | Decision | What and where |
|---|---|---|---|
| 1 | The OPA health probe could not fail | (a) | the two-step query is the contract's probe: `topology.yaml` `healthchecks.opa`; `api/opa-policy.md` 2. The renderer's replacement table is gone |
| 2 | `audit-anchor` at 32 MiB is killed without swap | (a), changed | 64 MiB, paid for by `identity-db` 192 (4.1) |
| 3 | OPA's log lines push the welcome text away | (a) | `attach: false` is a field of `opa-<cell>` in `topology.yaml`; `api/opa-policy.md` 2 |
| 4 | `EDGE_WEB_DEV` missing in the env of `edge` | (a) | `topology.yaml`, `edge`; `api/edge.md` 3 |
| 5 | One build-only service per image (`image-<name>`, scale 0) | (a) | `topology.yaml` `conventions.image_builders`; `topology.md` 1 |
| 6 | Health check timing and probe | (a), changed | 4.1 |
| 7 | GB = 2^30: a Docker set to "32 GB" gets the warning | (c) | the rule stays; `api/jobs.md` 1 now says that this happens and is accepted |
| 8 | The example banner row was longer than the 100 characters the same text allows | (a) | the example is what `welcome` prints (two spaces between columns, contexts continued under the last column); the rule for long lines is written: `api/jobs.md` 6, `demo-world.md` 9 |
| 9 | `welcome` exits 1 for a wrong setting | (a) | `api/jobs.md` 6 |
| 10 | The pin tool cannot rewrite a file without a bind mount | (a) | it prints the new file to stdout: `api/jobs.md` 4 |
| 11 | `model-fetch`: what counts as a try | (a) | table of tries: `api/jobs.md` 4 |
| 12 | The `first-builds` stub does not call the registry | (b) | to do in branch 16. The skeleton's behaviour is noted in `api/jobs.md` 5 |
| 13 | `generated/policy/data.json` is a placeholder | (b) | to do in branch 07. Until then `welcome` and the stub read `deploy/keycloak/demo-users.yaml` |
| 14 | `demo-users.yaml` holds more keys than the contract listed | (a) | the keys are listed: `api/keycloak-realm.md` 8.1 |
| 15 | The realm's `requiredActions` list holds only `VERIFY_PROFILE` | (a) | one sentence in `api/keycloak-realm.md` (realm settings). Sign-in of the demo users works (skeleton check) |
| 16 | The door's start script requires all four `DOOR_*`; other methods on route 7 answer 405 | (a) | `api/api-door.md` 3, 4, tests D9 and D9a |
| 17 | `edge`: no code for an error no row names | (a) | `internal_error`: `api/edge.md` 5.4 |
| 18 | `sample-system`: `/readyz` has no `last_round` | (b) | to do in branch 33 |
| 19 | `llm-egress`: unknown paths answer 501, not 404 | (b) | to do in branch 29 |
| 20 | Ontop supervisor: steward modes ready without a Java child | (b) | to do in branch 14. The skeleton's behaviour is noted in `api/ontop-supervisor.md` 7 |
| 21 | `pin: digest` without a digest | (a) | `digest` and `digest_resolved` are fields of the image entry in `topology.yaml`; the renderer's table is gone |
| 22 | `ifp/ontop` gets the in-house defaults; test images count as in-house | (a) | `in_house_defaults: true` on `ifp/ontop`; the test images have entries with `from: ifp/python-base` |
| 23 | `volumes-init` runs as root, stated only in a comment | (a) | `hardening: {user: "0:0", cap_add: [CHOWN, DAC_OVERRIDE, FOWNER]}` on the image entry |
| 24 | Image folders stood in comments after `build:` | (a) | every image has an entry under `images.built` (exact name, or one of two rules); the comments are gone and a test refuses a new one |
| 25 | Restart policy of other images not stated | (a) | `conventions.restart`: `unless-stopped`, jobs `no`, for every container |
| 26 | `networks: []` | (a) | the header of `topology.yaml`: no network at all |
| 27 | `contract-tests-<cell>` did not wait for `keys-init` | (a) | edge added: `topology.yaml`, `topology.md` 5.2 |
| 28 | Demo secret defaults not in `topology.yaml` | (a) | `conventions.demo_secret_defaults` (rule and table); a test compares it with `tokens.md` 7 |
| 29 | `port`, `routes`, `notes`; the labels | (a) | the header of `topology.yaml` (for the reader only); `conventions.labels` |
| 30 | The fixed subnets must be free in Docker | (c) | a stated limit: `topology.md`, "Choices made here" |
| 31 | `ifp/postgres`: starts as root, a guard in front of `pg_isready`, exit codes 64, 65, 66 | (a) | `data-model.md` 1; the capabilities in `topology.yaml` and `topology.md` 5.6 |
| 32 | The distance operator needs its schema for a reader role | (a) | `data-model.md` 3 |
| 33 | Landing roots: `/landing/global` and `/landing/cell` against `SEED_OUT_DIR=/landing` | (a) | no conflict: the first two are the reader's mount points. Written out, with the writer's marker `_seed.json`: `generated-layout.md` 3.6 |
| 34 | The door images hold a copy of the Caddy binary without its file capability | (a) | `api/edge.md` 2 ("Rights") |
| 35 | `ifp/ontop` brings its own Python and runs as uid 10001 | (c) | already covered: `api/ontop-supervisor.md` 2 asks for "Python 3 with `ifp_common`" and uid 10001; the image's README says which build of Python |
| 36 | The web placeholder derives the cell from the port | (c) | a placeholder; branch 23 builds the web application |
| 37 | The local model still begins answers with thinking-style prose | (b) | to do in branch 28. Seen again in this work: with `--reasoning-budget 0` a chat answer began "Okay, the user said". `README.md` section 3 says "thinking switched off"; the flag alone does not do it. **Done in `feat/access-local-model`** (written; the real model's answers are checked at integration, LLC-06): `--reasoning off`, `--reasoning-format deepseek`, `--chat-template-kwargs '{"enable_thinking":false}'` in `topology.yaml`; the gateway sends the switch with every request and keeps any thought out of the answer; `README.md` 3 says how |
| 38 | Dockerfile shape | (a) | `README.md` 3, row "Dockerfile" |
| 39 | `portal-migrate` has no command; it grants `portal_app` its rights | (a) | `api/portal.md` 2 and 10 |
| 40 | The hostile agent starts from `ifp/python-base`; `e2e` is a placeholder | (a) for now | both have entries under `images.built` with what is built today. To do in branch 20 (hostile agent on the agent runtime) and branch 36 (`e2e` on its browser image): change `from` in the entry |
| 41 | Agent images carry `AGENT_IMAGE` | (a) | `api/agent-runtime.md`, settings |
| 42 | Settings rules of the shared library | (a) | `README.md` 3 ("Settings") and 4.2 (a malformed request id is replaced) |
| 43 | `python:3.13-slim` by tag, not by digest | (c) | accepted and stated: `README.md` 3 ("Images"). A digest only where the tag has no version |

### 4.3 The reviewer's findings

| # | Finding | Decision | What and where |
|---|---|---|---|
| M1 | The doors were not hardened | (a) | fixed in the skeleton; now fields of the contract (4.1) |
| M2 | Steward endpoints claimed `endpoint: true` without Ontop | (b) | the skeleton now answers `"checks": {}`; to do in branch 14 |
| M3 | Idle load from the health check | (a), changed | 4.1 |
| m1 | `keys-init` wrote files before refusing a volume | (c) | fixed in the skeleton; the contract already said "nothing written" |
| m2 | The `seed-data` marker ignored the list of products | (a) | fixed in the skeleton; the marker is in `generated-layout.md` 3.6 |
| m3, m4 | Weak points of the skeleton checks | (c) | fixed in the skeleton; tests, not contract |
| m5 | Ontop supervisor answered 503 to everything | (b) | the skeleton now answers 501 where nothing is built; to do in branch 14 |
| m6 | `HEAD /healthz` answered 501 | (a) | both health paths answer `HEAD` like `GET`: `README.md` 4.3 |
| m7 | `model-fetch`: an error of the volume gave a traceback | (a) | fixed in the skeleton; `api/jobs.md` 4 says exit code 3 |
| m8 | Database passwords on a command line at first start | (a) | fixed in the skeleton; `data-model.md` 1 says they are read from the environment |
| m9 | Third-party containers not hardened | (a) | 4.1 |
| m10 | Builders named a base image they do not use | (a) | fixed in the skeleton; `topology.md` 1 |
| m11 | README figures | (c) | measured again in this work and written into the README |
| D1 | `edge.md`: read-only root not done | (a) | = M1 |
| D2 | OPA probe | (a) | = gap 1 |
| D3 | Embedding status codes | (a) | `api/embedding.md` 4.1 and test cases 4, 4a, 4b |
| D4 | Ontop supervisor paths | (b) | = M2, m5 |
| D5 | `llm-egress`, `sample-system` are generic stubs | (b) | = gaps 18, 19 |
| D6 | `keys-init` "nothing written" | (c) | = m1 |
| D7 | `first-builds` writes eight failed builds | (b) | = gap 12 |
| D8 | `contract-tests` and `keys-init` | (a) | = gap 27 |
| D9 | `attach: false`, `EDGE_WEB_DEV` | (a) | = gaps 3, 4 |
| D10 | Doors and realm: no difference found | (c) | |

### 4.4 The fixer's gaps and open points

| # | Gap | Decision | What and where |
|---|---|---|---|
| F1 | No field to harden the doors; `api-door.md` silent on the file system | (a) | `hardening` on the image entries; `api/api-door.md` 2 |
| F2 | No field for the doors' memory file system | (a) | `hardening.tmpfs` |
| F3 | Health interval and probe | (a), changed | 4.1 |
| F4 | Ontop supervisor: three skeleton answers | (b) | to do in branch 14 |
| F5 | The health paths answer `HEAD` | (a) | `README.md` 4.3 |
| F6 | Third-party hardening | (a) | 4.1 |
| F7 | OPA probe, embedding codes, `contract-tests`, `attach`, `EDGE_WEB_DEV` | (a) | as above |
| open | 54 containers end with code 143 | (b) | the contract wants 0; to do in branch 03 (4.5) |
| open | Not run: a start with an empty build cache, profiles `test` and `dev`, a real browser, other machines | (c) | not a contract matter; still not run. Branch 37 owns the clean run |
| open | "error" lines in the `edge` log | (c) | access-log lines for the stubs' 501 |
| open | `/data` and `/config` of the Caddy base image remain as unused folders | (c) | harmless: the root is read-only and Caddy uses `/tmp/caddy` |
| open | The measured figures of the `README.md` were left as they were | (c) | = m11 |

### 4.5 To do, by branch

| Branch | To do |
|---|---|
| 03 `feat/common-tokens-and-envelopes` (follow-up) | **Done in `feat/common-clean-stop`** (`ifp_common/serve.py`, `tests/test_serve.py`); measured on the full stack after the change: `docker compose stop` in 38 s, 118 containers with exit code 0, 3 with 143 (the two Kafka brokers and Keycloak). **Exit code 0 on SIGTERM.** Uvicorn puts back the signal handlers it found and sends itself the signal again after its clean shutdown; with Python's default handler that ends the process as "killed by SIGTERM" (143). Add a launcher to `libs/ifp_common`, for example `ifp_common/serve.py`, run as `python -m ifp_common.serve app.main:app`. It sets its own handler first, `signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))`, and then calls `uvicorn.run("<application>", host="0.0.0.0", port=8000, access_log=False, server_header=False)`. The second delivery of the signal then lands in that handler and the process ends with code 0. Measured with exactly these two lines in a container of `ifp/python-base` under an init process (Uvicorn 0.58.0): `docker stop` returns after about 1.6 s, exit code 0, and the application's shutdown code ran; the same application started as `uvicorn app:app` ends with 143. Then change the `CMD` of every Dockerfile that starts `uvicorn` (the services, the agent runtime, the test stubs); the portal's `python -m portal` calls the same function instead of replacing itself by `uvicorn`. Add a test to the shared library: start, SIGTERM, exit code 0, shutdown code ran. Afterwards `docker compose stop` should show 143 only for Kafka and Keycloak |
| 03 (follow-up) | **Done in `feat/common-clean-stop`** (test stage of `deploy/images/python-base/Dockerfile`). Keep `bash` in `ifp/python-base` (the health probe needs it); add an image test that `bash -c 'exec 3<>/dev/tcp/127.0.0.1/1'` fails cleanly, so a base image without `/dev/tcp` is noticed at build time |
| 07 `feat/policy-opa-bundle` | Write the real `generated/policy/data.json`; add a test that its wall scopes, role agents and standing builds equal those of `deploy/keycloak/demo-users.yaml`; switch `welcome` to the policy data |
| 10 `feat/record-audit-service` | **Done in `feat/record-audit-service`** (`services/audit-anchor/README.md`, "Memory"; the texts are corrected; the real service uses the common stub and settings helper: at 64 MiB without swap with the bash probe it peaks at 42 MiB alone and at 55 MiB with load and a small `docker exec` every second). `services/audit-anchor/`: the README, the comments in `app/main.py`, `app/config.py` and the Dockerfile, and the docstring of one test still say that the limit is 32 MiB and that the health check starts a second Python every ten seconds. The limit is 64 MiB and the probe is bash (4.1). Correct the texts; decide with the measured figures whether the real service can use the common stub and settings helper |
| 14 `feat/serving-ontop-supervisor` | **Done in `feat/serving-ontop-supervisor`** (`services/ontop-supervisor/`, `deploy/images/ontop/`; L1 and L2 in `deploy/images/ontop/TESTPLAN.md`): sections 6.1 to 6.3 as written, the script and its two tests and mentions are gone, the image drops the base image's own health check, and a slot serving a build stops with exit code 0 (L2 `run.sh`). Build sections 6.1 to 6.3 of `api/ontop-supervisor.md` as written (assertion first; `GET /v1/status`; the two checks of `/readyz` in every mode). Remove the health check script: the file `services/ontop-supervisor/supervisor/healthcheck.py` (in the image `/opt/ifp/supervisor/healthcheck.py`), the two test cases that run it in `services/ontop-supervisor/tests/test_supervisor.py`, and its mention in `deploy/images/ontop/README.md` and `TESTPLAN.md` (case 60). The health check is the contract's bash probe. Exit code 0 on SIGTERM after stopping the Java child |
| 15 `feat/serving-embedding-and-model-fetch` | Callers of the embedding server follow the status rule of `api/embedding.md` 4.1 (stub cases 4b); test cases 4 and 4a against the real server |
| 16 `feat/serving-projection-builder` | **Done in `feat/serving-projection-builder`** (`services/first-builds/`: JFB-01 to JFB-05; it ran for real against the real registry and builder in `services/projection-builder/checks/l2.sh`, 8 of 8 EU builds live). Build the real `first-builds` (registry calls, states from the registry) |
| 20 `feat/agents-runtime` | **Done in `feat/agents-runtime`** (`topology.yaml` entry `ifp/agent-hostile` `from: ifp/agent-runtime`, `deploy/compose/global.yaml` rendered again; `tests/hostile-agent/Dockerfile` starts `FROM ifp/agent-runtime`; the images of this branch declare no volume, checked in `agents/_runtime/checks/l3.sh` step 0; no standing container added). The hostile agent image starts from `ifp/agent-runtime`: change `from` in its entry under `images.built` and render again |
| 26 `feat/access-query-api-mcp-and-platform-ops` | **Done in `feat/access-query-api-mcp-and-platform-ops`** (`services/query-api/`, `agents/_runtime/checks/teams/`, `agents/ops/questions.yaml`): (1) the MCP surface answers; `l3.sh` and the L4 check pass the same entries with no change to how an entry is judged (Research and Ops: no expected failure left; `research-q8`, `research-q9`, `trading-q2b`, `ops-q3` answered; the only expected failure left is `trading-q3`, `latest_value`, branch 30). The ARK-07 check was widened: with a working search the guided plan may add facts of the same view. (2) Memory with real MCP answers, the checks now serial with one concurrency step: one MCP run peaks at 103 MiB (L3), two MCP runs at once on `agent-research-public-eu` reach the 128 MiB limit (page cache taken back there 205 to 285 times), `oom_kill` 0, no restart: the limit stays 128 MiB. (3) AOP-04: `catalog_lookup` kind `stale` (`api/query-api.md` 6.5, `api/catalog-api.md` 5.11), question `ops-q7`; AOP-06: no operation lists builds on purpose, the case's expectation changed (`docs/test-plans/agent-ops.md`); AOP-08 `ops-q8`; AOP-12 changed (no refusal for quality, the reader flags it). Found in branch 25. (1) The Research and Ops agents call over MCP: every one of their operations is 501 `not_implemented` today, so their L3/L4 runs are expected failures decided per run from the agent's log (`agents/_runtime/checks/teams/`); once MCP answers, run `sh agents/_runtime/checks/teams/l3.sh` and the L4 check: the same entries must pass with no change there (ARS-03 to ARS-05, AOP-03, AOP-07, and the `series_at`/`catalog_lookup` entries `research-q8`, `research-q9`, `trading-q2b`, `ops-q3`). (2) Memory: one MCP run peaks the container at 103 MiB (REST 72); two MCP runs at once reach the 128 MiB limit (`memory.events` max 300 and more: page cache taken back; `oom_kill` 0; about 85 MiB anonymous sampled) - measure again with real MCP answers and decide the limit. (3) No operation answers AOP-04 ("Which data products are stale?": `catalog_lookup` has `freshness` for one named product only) or AOP-06 ("Which builds are live?": no platform operation lists builds); decide a kind or change the cases |
| 28 `feat/access-local-model` | **Written in `feat/access-local-model`; the measurements wait for integration.** (1) Thinking off: gap 37 above (`topology.yaml` command, `README.md` 3, `api/llm-gateway.md` 7.2; L1 `tests/compose/test_local_model.py`, `services/llm-gateway/tests/test_llama.py`; L3/L4 LLC-06 in `tests/local-model/`). (2) Memory under load: `tests/local-model/checks/l3.sh` (ten slice answers, memory sampled, `memory.peak` and `oom_kill`) and `checks/stack_check.sh` step 4 (ten turns on the platform) print the figures; the limit stays 3,584 MiB until they are measured. Make the local model answer without thinking-style prose, and say in `README.md` 3 how (the flag `--reasoning-budget 0` alone does not do it); measure the model server's memory under load (2,340 of 3,584 MiB idle) |
| 29 `feat/access-hosted-route-and-fake` | **Done in `feat/access-hosted-route-and-fake`** (`services/llm-egress/`: an asyncio server, `CONNECT`, absolute-URI forwarding, 404 `not_found` for unknown own paths, every code of section 5; L1 67 passed). The memory against the 64 MiB limit is read by `services/llm-gateway/checks/l2_hosted.sh` step 4 and `hosted_stack_check.sh` step 4, not run yet (integration). `llm-egress`: 404 `not_found` for unknown own paths, `CONNECT`, the rest of `api/llm-egress.md`; check its memory against the 64 MiB limit (the stub peaks at 38) |
| 33 `feat/systems-door` | **Done in `feat/systems-door`** (`services/sample-system/app/main.py`, `tests/test_app.py`; L1). `sample-system`: `/readyz` with `last_round`, `GET /v1/status`. The image changed and declares no volume (checked in `services/sample-system/checks/l3.sh` step 0); no standing container added. Its 64 MiB limit is to be measured with real rounds at integration |
| 36 `feat/proof-browser-tests` | `e2e`: change `from` in its entry under `images.built` to the browser image and state its hardening if it cannot take the in-house defaults |
| 37 `feat/proof-clean-run-and-runbook` | A first start with new volumes on the hardened Compose files (in this work the databases, Kafka and Keycloak were tried with new volumes in throw-away containers, the whole stack on kept volumes); a start on a host without swap; the profiles `test` and `dev` |
| any branch that adds a standing container | The memory limits add up to exactly 49,152 MiB. Measured headroom is in `topology.md`, section 7 |
| any branch that adds or changes an image | (Branch 25: the five `ifp/agent-<agent>` images declare no volume, checked in `agents/_runtime/checks/teams/l3.sh` step 0.) Look up the volume paths the image declares (`docker image inspect <image> --format '{{json .Config.Volumes}}'`), write them as `declared_volumes` in its entry in `topology.yaml`, and cover each (`topology.md`, 5.6) |

The delivery plan points here: item 6 of its standard gate.

### 4.6 Found by the review of these corrections

The corrections above were reviewed in their turn. What that review found in the contracts:

| Finding | Decision | What and where |
|---|---|---|
| "Named volumes only" did not hold for Kafka: `apache/kafka:4.4.0` declares three volume paths and only one had a named volume, so every start left four volumes without a name behind | (a), changed | the image entry lists what the image declares (`declared_volumes`) and covers the two unused paths with memory file systems: `topology.yaml`, `topology.md` 5.6. The renderer stops when a declared path is not covered; a Compose test and the skeleton check "all healthy" look for it. Tried in a throw-away container with the rendered settings, no capability, 512 MiB and no swap: first and second start healthy, a topic created, no volume without a name |
| The embedding rule "a caller error is never retried" against the builder's "tried again, three times" | (a) | a caller error fails the build at once, with the same code `dependency_unavailable`: `api/embedding.md` 5 and case 4b; `api/projection-builder.md` 4, 13 and case 19a |
| Naming rules stood only in the renderer (the form of the database password variables, `global` and `GLOBAL` for the global part, the path of `identities.json`) | (a) | fields: `conventions.demo_secret_defaults.rule` (name and default), `conventions.global_scope`, `conventions.compose_files.identities`. The header of `topology.yaml` names the rules the renderer applies |
| Design, plan, test plans and traceability still named the removed `admin` container and the old health checks | (c) | corrected there; no contract changed. The old design said that every action of the `admin` tool is audited; the command lines of `api/audit-service.md` 8 and `api/registry-api.md` 8 only read, and write no audit event. Open: whether `verify` should write one |
| One figure stated three ways (the cost of Kafka's own tool as a probe), one peak stated as 44 and as 45 MiB | (c) | one wording everywhere: 7.3 s measured with the container's own checks running, about 4.6 s net (estimate); 45 MiB |
| The steward lens example named the base relation `base` and had no `columns`; Ontop 5.5.0 reads `baseRelation` and needs `columns` (found by the L2 tests of branch 14) | (a) | example corrected: `generated-layout.md` 7.3; the compiler emits the corrected form |
