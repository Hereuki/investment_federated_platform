# Stand-ins of ask-service and session-service

For the portal's slice check (`portal/api/compose.test.yaml`). Kept here so later checks can
reuse them until the real services exist. Image: `tests/fakes/Dockerfile` (from
`ifp/python-base`); start with `python -m ifp_common.serve fakes.ask:app` or `fakes.session:app`.

| Fake | Paths (as in the contract) | What is real | What is fixed |
|---|---|---|---|
| `ask.py` (`ask-service`) | `GET /v1/contexts`, `POST /v1/turns`, `GET /v1/turns/{id}/events`, `GET /v1/turns/{id}`, health | assertion from `portal` only; Keycloak token checked (keys from session-service, `iss`, `aud`, `azp`); owner check (404); refusals `not_entitled`, `policy_denied`, `model_route_not_shown`; event order, `after` / `Last-Event-ID` | one recorded answer of the stub model (three synthetic facts of M-EU-001); turns in memory; follow-ups, fixed time pairs, cross-region: 501 |
| `session.py` (`session-service`) | `GET /v1/keycloak/jwks`, `GET /v1/contexts`, `POST /v1/sessions` | assertion from `ask-service`; Keycloak token checked; entitlements from `ifp_groups` | the EU scopes, role agents and standing builds are a small table, not the policy data; the session token is a placeholder |

Settings: `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE`, `IFP_KEYS_DIR` (own and public keys of
keys-init), `SESSION_URL` (ask), `KEYCLOAK_INTERNAL_URL` (session), `KEYCLOAK_ISSUER`
(default `http://localhost:8082/realms/ifp`), `FAKE_STEP_SECONDS` (pause between progress
events, default 0.3).
