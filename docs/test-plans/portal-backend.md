# Test plan - portal back end (Django)

| | |
|---|---|
| Element | `portal-<cell>`: the web application's back end. It signs people in and passes requests on. It sits **outside** the enforcement boundary |
| Folder | `portal/api/`, `portal/api-contract/` |
| Design | sections 2.2, 4.1, 4.2 (steps 1, 2, 7, 17), 4.6, 6.1, 6.3, 6.4 |
| Enforcement | none - and it must not decide anything |

## What it must do

1. Sign people in and out against Keycloak (authorization code with PKCE); keep the person's Keycloak tokens
   encrypted in `portal-db`; refresh and exchange them; give the browser one cookie (`ifp_eu_session` or
   `ifp_us_session`: HttpOnly, SameSite=Lax; `Secure` is a setting, off in the demo) and a CSRF token.
2. Offer the API React calls under `/api/v1/`: contexts, turns, the event stream, cancel, follow-up, change
   agent, earlier date, reopen, history, feedback, library, steward and oversight screens.
3. Pass every such request to `ask-service` with its service assertion **and the person's exchanged token**.
4. Keep its own data only: web sessions, the conversation index (pointers and a generated title), feedback
   (rating and category), pinned answers (pointers).
5. Serve its OpenAPI document; the committed copy equals the code.
6. Apply its own Django migrations at start.

## What it must refuse / must not do

The nine rules of design 6.1. In short: no credential or route for any platform store, slot, query API,
agent, gateway, session service, audit store or model; no session token; no access decision; nothing from the
browser treated as fact; no answer text, facts, prompts or user-typed text stored; no model call; no audit
writes; no business content in logs; no token sent to the browser.

- A changing request without the CSRF token; a request with no or an ended session.
- A request for the Django admin site outside development.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| PRT-01 | L2 | Sign in through a fake Keycloak (code flow with PKCE) | A server-side session; tokens stored encrypted; the response sets one HttpOnly, SameSite=Lax cookie named for the cell | design 4.1, shape 3 |
| PRT-02 | L2 | Read the token columns of `portal-db` directly | No readable token | design 4.1 |
| PRT-03 | L2 | Inspect every API response and the page for token-shaped strings | None: no token reaches the browser | design 6.1 rule 9 |
| PRT-04 | L2 | POST without the CSRF token; with a wrong one | Refused (403) | design 6.3 |
| PRT-05 | L2 | Any `/api/v1/` call with no cookie; with an ended session | 401; nothing is passed on | design 6.3 |
| PRT-06 | L2 | Start a turn | `ask-service` (faked) receives the body unchanged, the service assertion and the person's exchanged token | fix B1 |
| PRT-07 | L2 | Open the event stream, cancel, follow up, reopen | Each call upstream carries the person's token | fix B1 |
| PRT-08 | L2 | Person B asks the portal for person A's turn id, with the portal's own ownership check removed in the test | `ask-service` refuses; the portal relays the refusal. The platform, not Django, is the barrier | fix B1 |
| PRT-09 | L2 | The browser sends a wall scope, a region and an agent in the body | They are passed on as given; the portal neither checks nor changes them | design 6.1 rule 4 |
| PRT-10 | L2 | After a full turn, dump every table of `portal-db` | No question text, no answer text, no fact, no prompt; the title is generated (agent, context, date) | fix B4, design 6.1 rule 5 |
| PRT-11 | L2 | Send feedback with a comment field | Rating and category are stored; the comment field is rejected | fix B4 |
| PRT-12 | L2 | Relay an event stream of 1,000 events; drop and resume with the last event id | All events arrive in order, none stored by the portal | design 6.3 |
| PRT-13 | L2 | The access token (5 minutes) ends during a session | The portal refreshes it; when refresh fails the user is sent to sign in | fix D5 |
| PRT-14 | L2 | Session older than 8 hours; idle for more than 30 minutes | Ended; sign in again | design 6.3 |
| PRT-15 | L1 | Static check of the code: imports and outgoing addresses | No model client library; no database driver use except for `portal-db`; one outgoing client (`platform_client`) and the Keycloak client | design 6.1 rules 1, 6 |
| PRT-16 | L4 | From the portal container, resolve and connect to `session-service`, `query-api`, `llm-gateway`, an agent, `audit-service`, every platform database, a Neo4j slot, `oversight-service` | No route to any | fix C5, design 6.1 rule 1 |
| PRT-17 | L4 | Try to obtain a session token with the portal's credentials | Impossible: no route, and the session service does not accept the portal as a caller | design 6.1 rule 2 |
| PRT-18 | L1 | Export the OpenAPI document from the code and compare with the committed copy | Identical | design 6.4 |
| PRT-19 | L2 | `GET /admin/` in the default settings | 404 | design 6.1 rule 9 |
| PRT-20 | L2 | Sign in to the EU portal, then call the US portal with the EU cookie | Not signed in there: each cell has its own cookie name and session | shape 3 |
| PRT-21 | L2 | Start two portal containers against an empty database | Migrations apply once | fix C6 |
| PRT-22 | L4 | Search the portal's logs for questions, answers and marker values | None found | design 6.1 rule 7 |
| PRT-23 | L2 | Oversight and steward calls | Passed to `ask-service` like any other; the portal holds no approval state | fix C4 |
| PRT-24 | L2 | Sign out | Session and stored tokens are deleted; the cookie is cleared; Keycloak's end-session address is called | design 6.1 |
| PRT-25 | L1 | `GET /api/v1/auth/login` with `lang=en`, `lang=fr`, and `de`, `fr-CA`, an injected value, empty | `ui_locales=en` or `fr` on Keycloak's address; for the others no `ui_locales` and nothing added | web.md 4.4 (branch 56a) |

## Test data

- A fake Keycloak and a fake `ask-service` for L2; the real ones for L4.
- Two demo persons.
- A PostgreSQL with `IFP_DB_ROLE` of the portal server.

## How to run

```
docker build -f portal/api/Dockerfile --target test .     # L1: PRT-15, PRT-18, and the L2 cases with in-process fakes
sh portal/api/checks/l2.sh                                # L2: own database, the real Keycloak, a strict stand-in of ask-service
sh portal/api/checks/l3.sh                                # L3: the slim cell, every callee real, the scripted browser
COMPOSE="docker compose -p ifp-main" sh portal/api/checks/slice_check.sh   # the running platform, through edge
```

Branch 22 (`feat/portal-django-bff`) runs the L2 cases twice: in the image's test stage against
in-process fakes of Keycloak and ask-service (`portal/api/tests/`), and in the throw-away project
`ifp-t22-portal` against PostgreSQL 18, the real Keycloak and a stand-in of ask-service that checks
the portal's assertion and the exchanged token with the platform's own library code
(`portal/api/l2/`). PRT-07 passes in L1 already; PRT-11 (branch 32) and PRT-23 (branch 31) are
written as strict expected failures; PRT-16, PRT-17 and PRT-22 (L4) are counted checks of
`portal/api/checks/slice_check.sh` and of the barrier suite `tests/wall/check.sh` (branch 35). Cases and measured runs:
`portal/api/TESTPLAN.md`.
