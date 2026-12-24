# contract-tests

The image `ifp/contract-tests` and the job `contract-tests-<cell>` of profile `test` (branch 35):
generated requests against every OpenAPI document an outside system can reach (QRY-27). Cases and
measured runs: `TESTPLAN.md`.

```
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm contract-tests-eu
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm contract-tests-us
```

## What it does

It shares the network namespace of `api-door-<cell>` and holds the key and the Keycloak client of
`sys-sample-dashboard`, so it calls `http://localhost:<systems_port>` exactly as a registered system
on the host does (`docs/contracts/topology.md`, test containers).

What it can reach there, and so what "every OpenAPI document" means: behind the door,
`systems-query` serves the documents of registered systems only (`api/query-api.md` 5.3: the agent
contracts are not served in systems mode); `session-service` and every other in-house service serve
no document (`openapi_url=None`, `libs/ifp_common/app.py`); Keycloak has no OpenAPI feature. The one
document is `/openapi/sys-sample-dashboard.json`.

| Case | What |
|---|---|
| C1 | the system's Keycloak token and a system session through the door: the cell's "no wall" scope |
| C2 | the served document is the generated one (`generated/openapi/`), OpenAPI 3.1, no other-region form |
| C3 | QRY-27, each operation: valid; an unknown field (`wall_scope`); not an object; `null`; each required field missing, of the wrong type, breaking its pattern, 5,000 characters long; no body; not JSON. No 5xx; a 200 is an Envelope of the document's schema, signed by `systems-query` for this session and the no-wall scope; every error is the standard body and the document's Error schema; an invalid input is 422 `validation_failed` |
| C4 | QRY-27, each operation's credentials: no session, a forged session, no assertion, an assertion for another path: 401 with the code of `tokens.md`, standard body |
| C5 | no agent contract is served at the door: each `/openapi/<agent>.json` 404 `not_found`, each first operation refused |
| C6 | `GET /v1/keys/envelope` gives the systems envelope key; the system-session path refuses 4 generated bodies with 422 `validation_failed` |

The five agent contracts are reachable only from the agents' networks with a session ask-service
opens for a person's run; their QRY-27 runs in `services/query-api/checks/l2.sh`
(`test_stack.py::test_qry_27_*`, 8 agent and scope pairs). The other-region form (risk contract)
stays a strict expected failure there: cross-region is left out (branch 34,
`docs/design/left-out.md` 4).

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu` or `us`. | `<cell>` |
| `IFP_REGION` | text | `EU` or `US`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity. This image accepts only `sys-sample-dashboard`. | `sys-sample-dashboard` |
| `DOOR_URL` | text | The systems door as an outside system sees it. | `http://localhost:<systems_port>` |
| `SYSTEM_CLIENT_ID` | text | The registered system's Keycloak client. | `sys-sample-dashboard` |
| `SYSTEM_CLIENT_SECRET` | secret | Its client secret (never printed). | `${IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD}` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |

Keys: the assertion key of `sys-sample-dashboard` (own) and the public keys (envelope check).

The image also holds, copied at build time, the query API's own JSON Schema checker
(`services/query-api/app/schema.py`, which covers what the compiler writes) and
`generated/openapi/`. No extra package.

## Build and test

```
docker build -f tests/contract/Dockerfile -t ifp/contract-tests .
docker build -f tests/contract/Dockerfile --target test .     # L1: tests/test_suite.py
```
