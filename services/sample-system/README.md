# sample-system

The image `ifp/sample-system`: the demo's registered system `sys-sample-dashboard`, a program
(not a person, not an agent) that reads through the systems door. Contract:
`docs/contracts/api/sample-system.md`; registration: `systems/sample-dashboard/`; the door:
`docs/contracts/api/api-door.md`. Built in branch 33 (`feat/systems-door`).

## What it does

One round, then a pause of `SAMPLE_INTERVAL_SECONDS` (60), for ever (`app/door.py`). Every call
goes to `DOOR_URL` (`http://api-door-<cell>:<systems port>`) and nowhere else:

| Step | Call at the door | Credentials | Expected |
|---|---|---|---|
| 1 | `POST /realms/ifp/protocol/openid-connect/token`, form `grant_type=client_credentials&scope=openid` | `Authorization: Basic` of the client id and secret | 200 with `access_token` |
| 2 | `POST /session/v1/system-sessions`, body `{}` | a fresh assertion (`aud` `session-service`, `pth` `/v1/system-sessions`, the path session-service sees) and the Keycloak token | 201; the session's scope must be `<cell>-public` with no walls |
| 3 | `POST /v1/sys-sample-dashboard/funds_by_domicile`, `{"jurisdiction": "JUR-LU"}` (US `JUR-US`) | a fresh assertion (`aud` `systems-query`, `pth` the path) and the session token | 200, a signed envelope |
| 4 | `POST /v1/sys-sample-dashboard/fund_regulation`, `{"fund": "FND-EU-0001"}` (US `FND-US-0001`) | as step 3 | 200, a signed envelope |
| 5 | `GET /v1/keys/envelope` (once, then kept) | a fresh assertion (`aud` `systems-query`) | each envelope verifies with that key; signer `systems-query`, this cell, this session, `build.wall_scope = <cell>-public` |

A failed step ends the round (step number and a code: the platform's error code, Keycloak's
`keycloak_<error>`, `door_unreachable`, `envelope_invalid`, `envelope_not_public`, ...); the next
round starts after the pause. No token is kept between rounds (every round proves the whole
sign-in path); the session token is left to expire. The envelopes are kept in memory for the
round only; nothing is stored.

## Its own surface (port 8000)

| Path | Answer |
|---|---|
| `GET /healthz` | 200 `{"status": "ok", "service": "sys-sample-dashboard", "cell": "<cell>"}`: the process starts only once its key is loaded |
| `GET /readyz` | 200 `{"status": "ready", "checks": {"last_round": true}}` after a successful round; 503 with `false` before the first success and after a failed round |
| `GET /v1/status` | `rounds`, `last_round_at`, `last_round_ok`, `last_error_code`, `facts_last_round`: counts and codes only |

No other container but the door shares a network with it, and the door does not forward to it:
these paths are for the Docker health check (`/healthz`) and `docker compose exec`.

## Logs

One line per round, event `sample.round`, with `ok`, `fact_count`, `duration_ms`, and on failure
`step` and `code`. No fact value, token or secret is logged. (The contract names the count
`facts`; the shared logger refuses a field of that name as possible content, so the line says
`fact_count`.)

## Settings

Environment variables only (`app/config.py`). A missing or wrong setting stops the start with a
plain message that names it.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION` | text | the cell and its region | `<cell>`, `<CELL>` |
| `IFP_SERVICE` | text | must be `sys-sample-dashboard`: the `iss` of its assertions | `sys-sample-dashboard` |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | text, optional | `/run/ifp/keys`, `info` | same |
| `DOOR_URL` | text | the only address it calls (`http://` or `https://`, no query) | `http://api-door-<cell>:<systems_port>` |
| `SYSTEM_CLIENT_ID` | text, optional | Keycloak client, default `sys-sample-dashboard` | `sys-sample-dashboard` |
| `SYSTEM_CLIENT_SECRET` | secret text | its client secret | demo secret `IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD` |
| `SAMPLE_INTERVAL_SECONDS` | whole number 1 to 3600, optional | pause between two rounds, default 60 | `60` |

Keys: `own/assertion.key` of `sys-sample-dashboard` (made by `keys-init-<cell>`), mounted
read-only; without it the process exits 1 with one plain line. The public folder is mounted
too but not read: the envelope key comes through the door, as for an outside system.

## How it runs

`python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM), user 10001, read-only root,
`/tmp` in memory, no capability. Network `<cell>-systems-client` only. Memory limit 64 MiB (to
be measured with the real rounds at integration).

## Build and test

From the repository root; Docker only. The base image must exist first.

```
docker build -f services/sample-system/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .
```

The cases are in `TESTPLAN.md`. The stack checks of the systems path (L3, L4) are in
`services/sample-system/checks/` (`systems/README.md`).
