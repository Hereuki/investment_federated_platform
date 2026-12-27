# Test plan: portal (the Django back end)

Full plans: `docs/test-plans/portal-backend.md` (PRT) and `docs/test-plans/db-portal.md` (DBO).
The contract's own cases (P1 to P36, B1 to B12) are in `docs/contracts/api/portal.md`, section 14.

## Levels and how they run

| Level | Command | What runs |
|---|---|---|
| L1 | `docker build -f portal/api/Dockerfile --target test .` | `tests/`: pytest in the image's test stage. SQLite, in-process fakes of Keycloak and ask-service (`tests/fakes.py`) behind the portal's own clients: the fake Keycloak checks the client secret, PKCE (S256), the redirect address, the exchange's audience and scope; the fake ask-service checks the portal's assertion with its real public key and the exchanged token's `aud` and `azp`, refuses unknown fields, and answers 404 to anybody but a turn's owner |
| L2 | `sh portal/api/checks/l2.sh` | project `ifp-t22-portal` (`compose.test.yaml`): PostgreSQL 18 (`ifp/postgres`, kind `portal`, EU and US), the real Keycloak with the realm file, two migration jobs at once, `portal-eu` twice and `portal-us`, a stand-in of ask-service that checks with the platform's library code (`l2/fake_ask.py`), the scripted browser (`checks/browser.py`) in the runner |
| L3 | `sh portal/api/checks/l3.sh` | project `ifp-t22`: the slim cell of branch 21 (real Keycloak, session-service, OPA, query-api, gateway, agent, ask-service, audit, the eight EU builds) with the real portal; the browser runs `checks/slice_check.py` |
| stack | `COMPOSE="docker compose -p ifp-main" sh portal/api/checks/slice_check.sh` | the running platform, through `edge` (the browser in the network view of `edge`: `localhost:8080` and `:8082` as on the host) |
| stack (branch 35) | `COMPOSE="docker compose -p ifp-main" sh portal/api/checks/slice_check.sh` | all ok in 32 s; PRT-16/PRT-17 and PRT-22 are now counted and hold (no route from `portal-eu` to the 15 probed services, databases, agent, slot or the other cell; 3,155 log lines without question, answer, fact value, token or secret) |

## Cases of the plan

| Id | Level here | Test | Result |
|---|---|---|---|
| PRT-01 | L1, L2 | `test_signin.py::test_prt01_*` (login address and parameters, the sealed login cookie, the callback, cookie attributes, one session cookie named for the cell, a new key per sign-in); `l2/tests/test_l2.py::test_prt01_*` (the real Keycloak's sign-in page, PKCE) | pass |
| PRT-02 | L1, L2 | `test_prt02_the_token_columns_hold_no_readable_token` (both levels): bytea, no JWT, bound to row and column, a fresh nonce each | pass |
| PRT-03 | L1, L2, L3, stack | `test_prt03_*`; `slice_check.py` step 9: every answer, header, cookie and redirect address of the portal searched for JWT-shaped strings and token fields | pass |
| PRT-04 | L1, L2 | `test_prt04_*`: no header, a wrong one, a foreign `Origin`; every changing method | pass |
| PRT-05 | L1, L2 | `test_prt05_*`: no cookie, an unknown one, a malformed one, on every data path: 401, nothing received upstream | pass |
| PRT-06 | L1, L2 | `test_prt06_*`: the body byte for byte, the assertion's `iss aud cell mth pth`, the exchanged token's `aud azp sub` (in L2 checked by the stand-in against the real Keycloak), the request id | pass |
| PRT-07 | L1, L2 | `test_relay.py::test_prt07_*`: stream, cancel, follow-up, read: each upstream call carries the person's token and its own assertion; a new exchange per call. Branch 32: `test_history.py::test_p7_a_follow_up_and_a_reopen_*` (with feedback); L2 `test_l2.py::test_prt07_follow_up_cancel_reopen_and_feedback_*` | L1 pass; L2 pass (integration of phase D) |
| PRT-08 | L1, L2, L3, stack | `test_prt08_*`: another person's turn and its events: ask-service answers 404, the portal relays it; the portal has no ownership check of its own | pass |
| PRT-09 | L1, L2 | `test_prt09_*`: context, region, agent and cross-region passed on as given | pass |
| PRT-10 | L1, L2 | `test_prt10_*`: after a full turn every table dumped: no question, answer, fact value; the title is generated | pass |
| PRT-11 | L1, L2 | `test_history.py::test_prt11_*`, `test_p31_*` (eight bodies: wrong pair, wrong type, `comment`, `text`: 422, nothing reaches the platform), `test_feedback_is_one_row_per_person_and_turn_*`, `test_feedback_errors_of_the_platform_*` (409, 404, 503 passed on, nothing stored); L2 `test_l2.py::test_prt11_*` on PostgreSQL | L1 pass (branch 32); L2 pass (integration of phase D) |
| PRT-12 | L1, L2 | `test_prt12_*`: 1,000 events, dropped at 500 and resumed with `Last-Event-ID`: all in order, none repeated, none stored; in L2 through Uvicorn, and a paced stream arrives as it comes (not buffered) | pass |
| PRT-13 | L1, L2 | `test_prt13_*`: 20 s left: one refresh then the exchange, new tokens stored (the real Keycloak in L2); refresh refused (L2: the Keycloak sign-in ended from another window): 401, row deleted, cookie cleared | pass |
| PRT-14 | L1, L2 | `test_prt14_*`: idle 31 minutes, 8 hours old: 401, row deleted; `last_seen_at` written at most once a minute | pass |
| PRT-15 | L1 | `test_static.py::test_prt15_*`: only `platform_client` imports an HTTP client library; no model library imported or installed; no database driver used directly; no address in the code but the settings' defaults; no Django auth, admin, sessions | pass |
| PRT-16 | stack | `checks/slice_check.sh`: from inside `portal-eu`, connections to the other services, databases, an agent, a Neo4j slot, the other cell; and `tests/wall/check.sh` part 2 (every name and address the portal shares no network with, both cells) | counted since branch 35; passes (barrier suite run of branch 35, `tests/wall/TESTPLAN.md`) |
| PRT-17 | stack | the same probe (`session-service-eu` cannot be reached); `tests/wall/check.sh` part 3: the portal's own key at `session-service` is 403 `caller_not_allowed` | counted since branch 35; passes |
| PRT-18 | L1 | `test_prt18_*`: `portal/api-contract/portal.openapi.json` equals the document of the code, byte for byte; the paths of the contract are in it | pass |
| PRT-19 | L1, L2 | `test_prt19_there_is_no_admin_site` | pass |
| PRT-20 | L1, L2 | `test_prt20_*`: the EU cookie at the US portal (a second Django process in L1; `portal-us` with its own database in L2): not signed in | pass |
| PRT-21 | L2 | `l2.sh` step 1 (two migration jobs at once: one applies, one finds nothing; advisory lock) and `test_prt21_*` (two portal containers serve the same sessions) | pass |
| PRT-22 | stack | `checks/slice_check.sh`: the portal's log searched for the question, answer, fact values, tokens, the secret; `tests/wall/check.sh` part 6 (both portals, every marker value and test question) | counted since branch 35; passes |
| PRT-23 | L2 | `l2/tests/test_l2.py::test_prt23_*` (branch 31): against the real Keycloak and the strict stand-in of ask-service (its 5.9 route echoes what arrived) | pass (integration of phase D) |
| PRT-23 | L1 | `test_stewardship.py::test_prt23_*` (branch 31): relayed like any other call with the assertion and the exchanged token, body byte for byte, query and repeated parameters kept, error answers unchanged, CSRF on POST and DELETE, no web session no call, ask-service down 503, the relay time limit, nothing stored, the path check (404), another method 405; one operationId per operation | passes |
| PRT-24 | L1, L2 | `test_prt24_*`: row deleted, cookie cleared, Keycloak's logout called with the refresh token; in L2 the next sign-in asks for the password again | pass |
| PRT-25 | L1 | `test_prt25_lang_is_sent_to_keycloak_as_ui_locales` (en, fr), `test_prt25_any_other_lang_is_ignored` (de, fr-CA, an injected value, empty) (branch 56a) | pass |
| DBO-01 | L2 | `test_dbo01_*`: roles `portal_owner`, `portal_app`, database `portal`, nothing of another server | pass |
| DBO-02 | L2 | `l2.sh` step 4: restart; the first-start scripts ran once; a web session survived | pass |
| DBO-03 | L2 | `l2.sh` step 1: healthy (the image's `pg_isready`) | pass |
| DBO-04 | L2 | `test_dbo04_*`: the superuser over the network with `POSTGRES_PASSWORD`, `postgres`, an empty password: refused (`deploy/db/portal/02_superuser_local_only.sql`) | pass |
| DBO-05 | L2 | `test_dbo05_*`: PostgreSQL 18 | pass |
| DBO-06 | L1, L2 | `test_dbo06_*` (tables of data-model 7, each migration once, owned by `portal_owner`) and `l2.sh` step 2 (a third run applies nothing) | pass |
| DBO-07 | L2 | `test_dbo07_*`: every column of every table: no `text`, no varchar over 200, no column meant for free text; the CHECK constraints of feedback; `portal_app` creates nothing | pass |
| DBO-09 | L4 | branch 39: `checks/stack_dbo.sh` case dbo09: `pg_dump` of `portal` searched for token-shaped strings, in clear and inside every bytea value (hex); at least one web session with both sealed token columns to judge | written, not run: needs the full stack after the browser suite (the gate) |
| DBO-11 | L1, L4 | L1 (through the table): `tests/compose/test_call_matrix.py::test_dbo_11_*` (members of `<cell>-portal-db`: portal, portal-db, portal-migrate): pass; L4: `checks/stack_dbo.sh` case dbo11 (running containers on the network: exactly `portal-eu`, `portal-db-eu`) | L1 pass (branch 39); L4 written, not run (the gate) |
| DBO-12 | L4 | branch 39: `checks/stack_dbo.sh` case dbo12: `portal-db-eu` stopped: `/api/readyz` 503 naming `portal_db`; every other healthy container stays healthy for 30 s; started again, ready | written, not run: needs the full stack (the gate) |
| KCK-11 | stack | `deploy/images/keycloak/tests/stack_test.py --portal`: rob.risk is offered `eu-m001` and `eu-m002` through the portal | pass (plain check since this branch) |
| KCK-16 | stack | the same: gina.global signs in at the EU portal, the US portal asks no password and has its own session | pass (plain check since this branch) |

### Branch 32 (feat/portal-history-and-reopen)

| Case | Level | Test | Result |
|---|---|---|---|
| P7 (feedback, pin, unpin) | L1 | `test_history.py::test_p7_pin_list_and_unpin`, `test_library_pages`, `test_pins_need_the_csrf_header_and_take_no_body` | pass |
| P31 | L1 | `test_history.py::test_p31_*` | pass |
| P32 (pins) | L1, L2 | `test_history.py::test_p32_*`; L2 `test_the_library_on_postgresql` | L1 pass; L2 pass (integration of phase D) |
| reopen passed on | L1 | `test_history.py::test_a_reopened_turn_is_passed_on_as_the_platform_decides` (`restricted_since`, `erased`, 403 `not_entitled` with the title still listed) | pass |
| ACL-12 (L1 part) | L1 | `test_history.py::test_acl12_*`: `should_not_see` reaches ask-service (which raises the incident: ask-service case 23); the table has a rating and a category only | pass |
| ACL-13 (L1 part) | L1 | `test_history.py::test_acl13_*`: the title of a Client agent conversation is agent, context label, date; the question (with a person's name) is nowhere in it | pass |
| PRT-07, PRT-11, WEB-16 (API half), ACL-12, ACL-13, ASK-17, ASK-19 on the platform | stack (L4) | `checks/history_check.sh` / `checks/history_check.py`: follow-up, reopen, feedback with the `feedback.recorded` incident in the trail, pins, archive, Client agent title; the restriction step (branch 31: two compliance officers through `/api/v1/oversight/...`), a counted check since the integration of phase D | pass (integration of phase D, `ifp-main`, stub: 19 s, 25 ok; the restriction step had printed XPASS without counting it, now a check) |

The contract's cases are covered by the same files: P1-P2, P8-P9, P20-P27 and B1, B8 in
`test_signin.py`; P3-P7, P28-P30, P32, P35-P36 and B2-B5, B7 in `test_relay.py`; P11 and B6 in
`test_static.py`; P12, P34, P35 in `test_platform.py`; P10, P33 in `test_later.py`; B9 in PRT-20,
B12 in PRT-08 (L3 and stack), B10 in PRT-16, B11 is ask-service's (KCK-07 and ASK cases).

## Measured runs

Branch 32 (`feat/portal-history-and-reopen`), 23 December 2026, the owner's mode "implement now,
test at integration": only L1 was run.

| Run | Command | Result |
|---|---|---|
| L1 | `docker build -f portal/api/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp/python-base .` | 251 passed, 1 xfailed (PRT-23, branch 31) |
| L1, the document | `docker build -f portal/api/Dockerfile --target openapi --build-context ifp/python-base=docker-image://ifp/python-base -o portal/api-contract .` | written again: feedback and the three library paths lose 501, gain 503 (feedback) and 422 (library); the web client generated again in the same commit |
| L2, L3, stack | `checks/l2.sh`, `checks/l3.sh`, `checks/history_check.sh` | L2 all steps ok (168 s, 31 passed); L3 all steps ok (300 s, portal-eu peak 87 MiB of 320) - integration of phase D; stack all ok (19 s, 25 ok) on the full stack |

Branch 22:

Machine: Windows 11, Docker Desktop, 12 processors; Docker Engine 29.10.2, Compose v5.8.1.

Measured on 2026-12-23, branch `feat/portal-django-bff`, with the final code.

| Run | Command | Result |
|---|---|---|
| L1 | `docker build -f portal/api/Dockerfile --target test .` | branch 31: 244 passed, 1 xfailed (PRT-11) in 55 s of test time |
| L1, the document | `docker build -f portal/api/Dockerfile --target openapi -o portal/api-contract .` | the committed copy is what the code writes (PRT-18 passes) |
| L2 | `sh portal/api/checks/l2.sh` | all steps ok in 169 s (start 49 s): two migration jobs at once applied 7 and 0; a third run 0; main suite 27 passed; DBO-02 restart: scripts ran once, the session survived; `portal-us` `/api/readyz` 503 naming `ask_service`; `portal-eu` memory peak 91 MiB of 320; read-only root; no question, answer, fact value, token, cookie value or secret in the logs; stop exit code 0 (three containers) |
| L3 | `sh portal/api/checks/l3.sh` | all steps ok in 286 s (first-builds-eu 158 s): `/api/readyz` ready; the slice through the real portal, Keycloak and ask-service: 25 checks ok (the same as the stack's but PRT-16/22); no question, answer, fact value, token or secret in the portal's log; memory peak 87 MiB of 320; stop exit code 0; project removed (0 containers, 0 volumes, images removed) |
| stack | `IFP_LOCAL_ROUTE=stub docker compose -p ifp-main up --build -d` on new volumes (the model volume kept) | up in 302 s; `welcome` exited 0: EU 8 of 8 live, US 8 of 8 live, local model ready |
| stack | `COMPOSE="docker compose -p ifp-main" sh portal/api/checks/slice_check.sh` | 27 checks ok: rob.risk signed in through `edge` (login 302, Keycloak 200, password 302, callback 302); the slice question through the portal; the stream to `done` (answered, verified): MOMENTUM -0.12 from -0.19 to -0.31, SIZE 0.08, VALUE 0.05, 8 citations verified, no marker of M-EU-002 or RL-EU-01, receipt `evt_...` equal to done's `receipt_ref`; resumed with `Last-Event-ID: 5`; read again; the index shows "Risk agent - Mandate M-EU-001 (EU) - 23 Dec 2026" with the pointer answered; clara.client 404 twice; no token in 21 answers; sign-out. PRT-16/17 and PRT-22 printed XPASS (not counted, branch 35); audit verify intact |
| stack | regressions | `services/ask-service/checks/slice_check.sh` all ok (19); `agents/_runtime/checks/slice_check.sh` all ok (23); `services/query-api/checks/slice_check.sh` all ok (16); `deploy/images/keycloak/tests/stack.sh` all checks hold (KCK-11 and KCK-16 now plain checks, both ok); `audit-service-eu python -m app.cli verify`: 179 events, 6 anchors, 0 findings, intact |
| stack | memory, stop | `portal-eu` peak 93 MiB, `portal-us` 70 MiB of 320; both stop with exit code 0 |

Found on the full stack and fixed in this branch (outside this folder): after two turns of the
Risk agent of `eu-m001` (one through the portal, one by the ask-service slice check) the agent
container answered 429 `agent_busy` to every later run: a run's place was freed only when the
consumer read past `done`, and ask-service stops there. `agents/_runtime/app/runs.py` now frees
the place before `done` is handed out (its test `test_case5_a_consumer_that_stops_reading_at_done_frees_the_place`
fails without the change). KCK-17 read `docker compose logs` of `welcome`, which mixes its stderr
log lines into the banner in no fixed order; `stack.sh` now reads the banner from stdout only.
