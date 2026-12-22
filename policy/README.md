# policy

The policy sources (`docs/contracts/generated-layout.md`, section 5) and the rules of the
policy engine (`docs/contracts/api/opa-policy.md`). Written by people.

| File | What it holds |
|---|---|
| `walls.yaml` | the registered walls of each cell |
| `wall_scopes.yaml` | the named wall scopes (`<cell>-<slug>`; `<cell>-all` is the all-walls scope) and the standing builds |
| `role_agents.yaml` | job role -> agents (the first is the default), and the flags `steward`, `oversight`, `all_walls` |
| `purposes.yaml` | the purposes, each meant for one agent or one kind of session |
| `model_routing.yaml` | the model routing table: routes, rules, `prefer`, `on_none` |
| `caps.yaml` | the nine platform caps |
| `rego/` | the rules `session`, `query`, `model`, `build`, `system_authz`, and one `<name>_test.rego` per file |
| `tests/` | the input fixtures of each decision kind, and the Python tests |
| `render_bundle.py` | the renderer: sources + contracts -> bundle |

## Names other branches use

- Wall scopes (EU): `eu-public`, `eu-m001`, `eu-m002`, `eu-rl01`, `eu-all`. Walls (EU):
  `M-EU-001`, `M-EU-002` (mandates), `RL-EU-01` (restricted list). The US cell has the same
  five scopes and three walls with `us`/`US`.
- Roles: `research-analyst`, `risk-analyst`, `client-manager`, `trader`, `ops-analyst`,
  `data-steward`, `compliance-officer` (the Keycloak groups `/roles/<role>`).
- Agents: `research`, `risk`, `client`, `trading`, `ops` (the contracts of `agents/`).
- Purposes: `investment_research`, `risk_oversight`, `client_service`, `trading`, `operations`,
  `stewardship`, `compliance_oversight`, `system_integration`, `build_verification`,
  `cross_region_aggregate`.

## The rules

Each decision package answers with exactly its decision: `ifp.session`, `ifp.query` and
`ifp.build` with `allow` and `deny` (a sorted array of reason codes), `ifp.model` with
`routes`. Every helper is a function of the input, so that it never shows in an answer. The
input must have exactly the fields of the contract, with their types; anything else is refused
(`input_invalid`). "Scope within entitlements" (fix D3) is the function
`data.ifp.session.scope_within_entitlements(input)`; POL-18 compares it with an independent
set inclusion.

Reason codes added to those of the contract: `input_invalid` (all three `allow` packages), and
`caller_not_allowed` on `ifp.build` (the caller must be `projection-builder`). On the model
route the answer has a fifth field `refusal`: `no_model_permitted` when `chosen` is null.

Choices where the contract is silent or contradicts itself:

- Cross-region sessions (`kind = xregion`) are also held to the role -> agent table and the
  standing builds, as `api/session-service.md`, 5.7, says for the session service.
- `ifp.query`: the purpose of a cross-region session is `cross_region_aggregate`, never the
  contract's; the check "the contract's purpose equals the session's" is made for every other
  kind only. Without this no cross-region total could be asked.
- `ifp.query`: `query-api` serves the kinds `template`, `platform`, `other_region`,
  `restriction_check`; `systems-query` `template` and `platform` (`api/query-api.md`, 2).
  `steward_session_required` is asked only of a steward session, so an agent session on
  `steward-query` gets exactly `instance_kind_mismatch`.
- `ifp.model` fails closed: a session counts as walled unless it says `walls: []` and
  `all_walls: false` for a registered scope of this cell without a wall; data counts as
  resident unless it says `resident: false`.
- `ifp.build`: a standing build has no `as_of` and no `known_at`.
- The roles file is `role_agents.yaml` (`generated-layout.md`, 5 and 7.8);
  `api/session-service.md`, 5.4, calls it `policy/roles.yaml`.

## The bundle

`generated/policy/` is written by the schema compiler (branch 08). `render_bundle.py` writes
the same files from these sources and the contracts, and its output is the reference:

```
docker build -f deploy/images/opa/Dockerfile --target bundle-export --output type=local,dest=<folder> .
```

- `data.json`: JSON with sorted keys, two-space indent, ASCII, a final newline. Contract
  operations are sorted; every wall scope carries `all_walls`; `<cell>-all` lists every wall of
  its cell (what `ifp_common.walls` accepts).
- The revision in `.manifest` is the policy fingerprint: `"sha256:"` + SHA-256 of the sorted
  lines `"policy/<path> <file sha256>\n"` over every file except `.manifest`, with `<path>`
  relative to `generated/policy/`. It is meant to be the `policy` part of `release.json`.
  A service reads it from OPA with `?provenance`.

## Tests

```
docker build -f deploy/images/opa/Dockerfile --target test .
```

See `deploy/images/opa/TESTPLAN.md`.
