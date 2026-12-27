# Test plan - policy bundle (OPA)

| | |
|---|---|
| Element | `opa-<cell>`: Open Policy Agent with the platform's rules baked into a derived, read-only image |
| Folder | `policy/` (rules, data, tests); `deploy/images/opa/` |
| Design | sections 2.3, 4.2 (steps 4, 9, 11), 4.3, 5.3, 7.4 |
| Enforcement | the decision point for EP2, EP3 and EP4. No answer means refusal |

## What it must do

1. Hold the rules and their data: named wall scopes; the job role -> agent table; the list of purposes; the
   model routing table; which callers may use which templates.
2. Decide for the session service: may this role use this agent, for this purpose, in this region?
3. Confirm, with a rule written separately from the session service's code, that the requested wall scope is
   within the person's entitlement claims (fix D3).
4. Decide for the query API: caller, template, purpose, time pair.
5. Decide for the gateway: which model route may this data go to (decision Q6, fix F1).
6. Decide for the builder: may this build be made (scope, region, caps)?
7. Return a decision id with every decision; the calling service records it in its own audit event.
8. Report its bundle fingerprint, so that services can put it in `release.loaded`.

## What it must refuse

- Everything not explicitly allowed (default deny); a request with missing fields.
- Any change of policy or data at run time: the bundle is baked in and the write interface is closed.
- A scope with any wall that is not in the claims; an all-walls scope without the approval claim.
- The hosted route for walled or resident data, unless the envelope's stamp says synthetic AND the cell
  allows it.
- A walled scope for a registered system.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| POL-01 | L1 | Run the rules' own unit tests with OPA's test runner in the image build | All pass; the build fails otherwise; rule coverage is reported | fix H7 |
| POL-02 | L1 | Empty input; input with an unknown field; input missing the purpose | Deny | default deny |
| POL-03 | L1 | Risk analyst + Risk agent + purpose "answer a user question" + region EU | Allow | EP3 |
| POL-04 | L1 | Risk analyst + Trading agent (not in the role table) | Deny | role -> agent table |
| POL-05 | L1 | Purpose not in the list | Deny | review 2 minor 4 |
| POL-06 | L1 | Claims {`M-EU-001`}; requested scope {`M-EU-001`} | "Within entitlements": yes | fix D3 |
| POL-07 | L1 | Claims {`M-EU-001`}; requested scope {`M-EU-001`, `M-EU-002`}; requested scope {`RL-EU-01`} | No, both times | fix D3 |
| POL-08 | L1 | Claims for region EU; request in region US | Deny | residency |
| POL-09 | L1 | All-walls scope with no approval claim; with an expired one; with a valid one for a compliance-approved steward | Deny; deny; allow | decision Q3 |
| POL-10 | L1 | Route: walled session, EU cell (allowance off), any stamp | Local only | decision Q6 |
| POL-11 | L1 | Route: no wall, GLOBAL data only | Hosted and local allowed | decision Q6 |
| POL-12 | L1 | Route: no wall, resident data | Local only | decision Q6 |
| POL-13 | L1 | Route: walled, US cell (allowance on), stamp synthetic; stamp missing | Hosted allowed; local only | fix F1 |
| POL-14 | L1 | Route: nothing available that is allowed | Deny with the reason code for "no model permitted" | decision Q6 |
| POL-15 | L1 | Query: a caller with a template of another contract; `latest_value` with a time pair other than "latest" | Deny both | EP3, fix E4 |
| POL-16 | L1 | A registered system asks for a walled scope; for "no wall" | Deny; allow | fix G1 |
| POL-17 | L1 | Build: a scope not among the named wall scopes; a region other than the cell's | Deny | EP2 |
| POL-18 | L1 | A property test: for random claims and scopes, the rule of POL-06 agrees with an independent set-inclusion check written in the test | Always agree | fix D3 |
| POL-19 | L2 | Start the derived image; try to change policy or data through OPA's write interface | Refused | fix H3, review 2 minor 6 |
| POL-20 | L2 | The container's health check | Healthy when the bundle is loaded; the stock image's lack of a shell does not matter (probe baked in) | fix H3 |
| POL-21 | L2 | File system of the container | Read-only; runs as a non-root user | design 7.2 |
| POL-22 | L1 | Bundle fingerprint | Stable for the same files; changes when any rule or data file changes | fix E2 |
| POL-23 | L3 | Stop `opa-eu`; ask the slice question | Refused "policy not available": no answer means no | design 2.3 |
| POL-24 | L4 | From an agent container and from the portal, resolve `opa` | No route | design 5.4 |
| POL-25 | L1 | Compare the wall names in the policy data with the realm file and the generated policy data | The same set | consistency |
| POL-26 | L1 | Kind `plan`, operation `query_plan`, a contract that lists it, with the build | Allowed | opa-policy.md 6.3, query-plans.md 1 |
| POL-27 | L1 | Kind `plan` without a build; kind `plan` naming another operation | `build_required`; `operation_not_in_contract` | opa-policy.md 6.3 |
| POL-28 | L1 | Kind `plan` for a contract whose platform operations leave out `query_plan` | `operation_not_in_contract` | query-plans.md 1 |
| POL-29 | L1 | Kind `plan` on the systems instance | `instance_kind_mismatch` | query-plans.md 1 |

## Test data

- Input fixtures for each decision kind in `policy/tests/`.

## How to run

```
docker build --target test -f deploy/images/opa/Dockerfile .
```

The build context is the repository root, because the image takes its rules from `policy/`. The same
Dockerfile produces the image the stack runs.
