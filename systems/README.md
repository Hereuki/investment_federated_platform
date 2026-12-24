# systems

The registered systems: other internal programs (not people, not agents) the firm has approved
to read through the platform (decision D13, fix G1). Each has a folder here, a Keycloak client,
a key pair of its own and a system contract (`docs/contracts/generated-layout.md`, section 6).
Branch 33 (`feat/systems-door`) built the path they use. The stack checks of that path are in
`services/sample-system/checks/` (the sample system is their client; a folder here would be read
by the schema compiler as a system).

| Folder | What |
|---|---|
| `sample-dashboard/` | the demo's registered system: `registration.yaml` (who, which cells, the "no wall" scope, the approvals) and `contract.yaml` (`sys-sample-dashboard`: the projection `ops`, two operations, REST) |

## The systems path (EU cell)

```
sample-system-eu --(eu-systems-client)--> api-door-eu :8090 --(eu-id-systems)--> keycloak          (token path only)
(or a program on the host,                (127.0.0.1 only)  --(eu-systems)----> session-service-eu (/v1/system-sessions only)
 through 127.0.0.1:8090)                                    --(eu-systems)----> systems-query-eu   (/v1/*, /mcp/*, /openapi/*, metadata)
                                                                                     |
                                                     registry-api, opa, audit, the build's slot and tables (eu-control, eu-serving, eu-serving-db)
```

| Step | Who | What is checked | Where |
|---|---|---|---|
| 1 | Keycloak | the client credentials of `sys-<system>`; the token carries `azp = sys-<system>`, `ifp_system`, both platform audiences | `deploy/keycloak/realm-ifp.json` (`api/keycloak-realm.md` 7.3) |
| 2 | api-door | nothing: it forwards a fixed list of paths and answers 404 to everything else; strips approval, remote-authorization, cookie and forwarding headers; 1 MiB body limit | `deploy/images/api-door/` (`api/api-door.md`) |
| 3 | session-service | the system's own assertion (allow-list `sys-*`), the Keycloak token of a registered system client, body `{}`, the assertion's `iss` = `sys-<ifp_system>`; the session is always `<cell>-public`; opa refuses any walled scope to a system | `services/session-service/app/systems.py` (`api/session-service.md` 5.5) |
| 4 | systems-query | the assertion (`sys-*`), the session token (kind `system`, holder = caller, audience `systems-query`), the session open, only the operations of the system's own contract, the policy, the build's identity; a signed envelope (signer `systems-query`) and the audit pair | `services/query-api/app/systems.py` on `app/api.py` (`api/query-api.md` 2, 5.6) |
| 5 | the system | verifies each envelope with `GET /v1/keys/envelope` and checks the scope | `services/sample-system/` (`api/sample-system.md`) |

Scope of this build: the EU cell only. The US side (`api-door-us` on 8091, `sample-system-us`,
`systems-query-us`) starts as the Compose files define it and runs the same code; it is not
tested here (`docs/design/left-out.md`, section 4 for cross-region; the checks print it as an
expected failure "EU-only scope"). Other internal systems get the "no wall" scope only
(`left-out.md`, section 6, item 7): a walled scope for a system would need an approval the
owner has not named.

## Checks

| Level | Command (from the repository root) | What |
|---|---|---|
| L1 | the images' own tests: `docker build -f <Dockerfile> --target test --build-context ifp/python-base=docker-image://<tag> .` for `services/session-service`, `services/query-api`, `services/sample-system`; `deploy/images/api-door` (no base image) | `TESTPLAN.md` of each |
| L3 | `sh services/sample-system/checks/l3.sh` | a throw-away project `ifp-t33` (no published port, removed at the end): the query API's test stack plus the systems path |
| L4 | `COMPOSE="docker compose -p ifp-main" sh services/sample-system/checks/stack_check.sh` | the running platform; also run by `deploy/images/edge/checks/stack_check.sh` for EDG-13 to EDG-15 (`ONLY="EDG-13 EDG-14 EDG-15"`) |

The cases and the runs: `TESTPLAN.md`.
