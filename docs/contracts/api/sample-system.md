# sample-system: a tiny registered system

## 1. Purpose

`sample-system-<cell>` is the demo's example of a registered system: a program, not a person,
that reads through the systems door. Every 60 seconds it signs in, obtains a system session and
calls its two operations. It shows that the door works end to end, and it is the client the
contract tests copy. It never reads anything but the cell's "no wall" scope and stores nothing.

## 2. Runs as

| Item | Value |
|---|---|
| Container | `sample-system-<cell>` |
| Image | `ifp/sample-system` (`services/sample-system/`), `FROM ifp/python-base` |
| Identity | `sys-sample-dashboard`: the `iss` of its service assertions and its Keycloak client id |
| Keys | its own Ed25519 key pair in its own key folder, made by `keys-init-<cell>`; the public half is in the shared public-key folder (`tokens.md`, section 1) |
| Network | `<cell>-systems-client` only: it can reach `api-door-<cell>` and nothing else |
| Waits for | `keys-init-<cell>` completed, `api-door-<cell>` healthy |
| Memory limit | 64 MiB |
| Registration | `systems/sample-dashboard/` (`generated-layout.md`, section 6); facts in `demo-world.md`, section 5 |

## 3. Settings

| Variable | Default | Meaning |
|---|---|---|
| `IFP_CELL`, `IFP_REGION` | set by Compose | |
| `IFP_SERVICE` | `sys-sample-dashboard` | its identity |
| `DOOR_URL` | `http://api-door-<cell>:<systems port>` | the only address it calls |
| `SYSTEM_CLIENT_ID` | `sys-sample-dashboard` | Keycloak client id |
| `SYSTEM_CLIENT_SECRET` | from `IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD` | Keycloak client secret (demo value in `tokens.md`, section 7) |
| `SAMPLE_INTERVAL_SECONDS` | `60` | pause between two rounds |

## 4. What it does

One round, repeated for ever:

| Step | Call (all to `DOOR_URL`) | Credentials | Expected |
|---|---|---|---|
| 1 | `POST /realms/ifp/protocol/openid-connect/token`, form body `grant_type=client_credentials&scope=openid`, header `Authorization: Basic base64(client id : client secret)` | the client secret | 200 with `access_token` (a Keycloak token whose `azp` is `sys-sample-dashboard` and which carries `ifp_system = "sample-dashboard"`) |
| 2 | `POST /session/v1/system-sessions`, body `{}` | `X-IFP-Assertion` (`aud` `session-service`, `pth` `/v1/system-sessions`), `Authorization: Bearer <Keycloak token>` | 201 with `session_token`; scope `<cell>-public` (`api/session-service.md`, 5.5) |
| 3 | `POST /v1/sys-sample-dashboard/funds_by_domicile`, body `{ "jurisdiction": "JUR-LU" }` (US: `JUR-US`) | `X-IFP-Assertion` (`aud` `systems-query`, `pth` the path), `Authorization: Bearer <session token>` | 200, a signed envelope |
| 4 | `POST /v1/sys-sample-dashboard/fund_regulation`, body `{ "fund": "FND-EU-0001" }` (US: `FND-US-0001`) | as step 3 | 200, a signed envelope |
| 5 | verify each envelope's signature with the key from `GET /v1/keys/envelope` of `systems-query` (through the door, fetched once and kept) and check `build.wall_scope = "<cell>-public"` | assertion | both hold |
| 6 | sleep `SAMPLE_INTERVAL_SECONDS` | | |

The parameter values of steps 3 and 4 are those of the test questions `ops-q1` and `ops-q2`
(`demo-world.md`, section 8), so the expected facts are known: two funds, one regulation. Each assertion is new for each call (60 seconds, one use). A session
token is used for one round and then left to expire (600 seconds); the system cannot close it.

A failed step is logged and the round is abandoned; the next round starts after the pause. The
program never stops because of a refusal, so a restart of the platform needs no restart of it.

## 5. Its own HTTP surface

| Path | Answer |
|---|---|
| `GET /healthz` | 200 `{"status": "ok", "service": "sys-sample-dashboard", "cell": "<cell>"}` once the key pair is loaded |
| `GET /readyz` | 200 `{"status": "ready", "checks": {"last_round": true}}` when the last round succeeded; 503 with `false` before the first success or after a failed round |
| `GET /v1/status` | 200 `{ "rounds": 12, "last_round_at": "2026-12-21T09:15:00Z", "last_round_ok": true, "last_error_code": null, "facts_last_round": 7 }`. No credential; it holds counts and codes only, never a fact |

It listens on port 8000. No other container shares a network with it except the door, which
does not forward to it, so these paths are for the Docker health check and for
`docker compose exec`.

## 6. Logs, audit, data

One log line per round: `event` `sample.round`, `ok`, `facts`, `duration_ms`, and on failure the
step number and the error `code`. No fact value is logged. It writes no audit event itself; the
platform records `session.issued`, `query.opened` and `query.closed` for its calls. It owns no
table and no volume.

## 7. Test plan

| # | Test | Expected |
|---|---|---|
| S1 | unit: a round against a fake door | the four calls in order, each with a fresh assertion whose `pth` is the path the forwarded service sees |
| S2 | stack: after the first start, `GET /v1/status` inside the container | `last_round_ok` true within 3 minutes of `first-builds-<cell>` finishing |
| S3 | stack: the audit trail of the cell | `session.issued` with `sub` `system:sample-dashboard` and scope `<cell>-public` |
| S4 | **barrier**: the same program with `IFP_SERVICE` and key of another identity (run by `wall-tests-<cell>`) | step 2 refused 403 `system_key_mismatch` |
| S5 | **barrier**: step 3 with the operation `fund_holding_weight` of contract `risk` | refused; no fact |
| S6 | the door is stopped for one round | the round fails, `last_round_ok` false; the next round after the door is back succeeds |

## Choices made here

- The sample system is a loop with a small status page, not a dashboard with a screen.
- It verifies the envelopes it receives, as a real consumer should.
- It keeps no token between rounds, so every round proves the whole sign-in path.
- Until the first builds are live, rounds fail with the platform's refusal and are retried; this
  is expected during the first start and does not make the container unhealthy (`/healthz`
  stays 200).
