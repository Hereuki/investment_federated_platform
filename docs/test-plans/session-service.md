# Test plan - session-service

| | |
|---|---|
| Element | `session-service-<cell>`: turns a signed-in person (or a registered system) into a one-wall-scope session token |
| Folder | `services/session-service/` |
| Design | sections 2.3, 4.2 (step 4), 4.3, 7.2, 14 |
| Enforcement | the token part of EP3 and EP4 |

## What it must do

1. Check a Keycloak token: signature (keys fetched from Keycloak on its own network), issuer, intended
   recipient, the client that obtained it, expiry.
2. Read the entitlement claims (job roles, mandates, restricted lists, regions) and list the working contexts
   the person may hold in this cell.
3. Check that every wall of the requested scope is among the claims; pass claims and scope to `opa` for the
   second, separately written check.
4. Issue a session token: person or system, agent or caller, ONE wall scope, region, purpose, one run id, one
   conversation id, the keyed hash of the question, an expiry of about 10 minutes.
5. Record that a session was closed and answer "is this session closed?".
6. For approvals: check two Keycloak tokens of two different people and a recent sign-in.
7. For a registered system: issue a "no wall" token bound to the system's own key.

## What it must refuse

- A token that is not a valid Keycloak token of this realm for this cell, or a session token of the other cell.
- A scope containing any wall the person is not entitled to; a region other than its own.
- A token request when `opa` gives no answer or says no.
- Two wall scopes in one token; a token with no run id.
- An approval where requester and approver are the same person, or where the sign-in is not recent.
- A walled scope for a registered system.
- Any request when the audit event `session.opened` cannot be written.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| SES-01 | L1 | A valid Keycloak token of a risk analyst entitled to `M-EU-001`; request scope {`M-EU-001`} for the Risk agent | A session token is issued with exactly that scope, region EU, the purpose, the run id, the conversation id and the question hash; expiry about 10 minutes | EP3, fix A4 |
| SES-02 | L1 | Same person requests scope {`M-EU-002`} | Refused "not entitled"; `opa` is not needed to refuse; the refusal is audited | EP3, decision Q1 |
| SES-03 | L1 | In the unit test only, the service's own entitlement check is replaced by one that always passes; a scope outside the claims is requested | `opa` refuses "scope not within entitlements"; no token is issued | fix D3 |
| SES-04 | L1 | `opa` does not answer; `opa` answers with no decision | Refused both times: no answer means no | design 2.3 |
| SES-05 | L1 | Tokens with a wrong signature, wrong issuer, wrong recipient, obtained by another client, expired | Each refused with its own reason | design 4.2 step 4 |
| SES-06 | L1 | A request naming two scopes; a request with no run id | Refused; a token never holds two scopes | fix A4, risk 4 |
| SES-07 | L1 | List contexts for a person with two mandates and one restricted list | Exactly the contexts that match the claims and that have a named wall scope in `policy/`; none of the other cell | design 4.1 |
| SES-08 | L2 | Close a session; ask "closed?" for it and for an open one | Closed: yes; open: no; an unknown session id: treated as closed | fix A4 |
| SES-09 | L2 | Ask "closed?" for an expired but never closed session | Treated as closed | fix A4 |
| SES-10 | L1 | Approval with requester = approver | Refused | fix D5 |
| SES-11 | L1 | Approval with two different people, the approver's sign-in older than the allowed age | Refused "sign in again" | fix D5 |
| SES-12 | L1 | Approval with two different people, both recently signed in, approver holds a compliance role | An all-walls steward session is issued with the approval claim and an expiry | decision Q3, fix D5 |
| SES-13 | L1 | A steward asks for an all-walls session with no approval | Refused | decision Q3 |
| SES-14 | L1 | A registered system with valid client credentials and its own service assertion asks for a token | A "no wall" token bound to the system's key is issued | fix G1, decision D13 |
| SES-15 | L1 | The same system asks for scope {`M-EU-001`} | Refused "walled scopes are not available to systems" | fix G1 |
| SES-16 | L1 | The audit client fails on `session.opened` | No token is issued | audit rule |
| SES-17 | L3 | A session token issued in the EU cell is presented in the US cell (and the reverse) | Refused: unknown signing key | design 7.3 |
| SES-18 | L3 | Remove an entitlement in Keycloak; wait for the 5-minute token to end; ask again | The next request is refused | fix D5, design 4.3 |
| SES-19 | L4 | From the portal container, try to reach the session service | No route: the name does not resolve | fix C5 |
| SES-20 | L1 | A Keycloak token with 200 group claims | Accepted; the session token stays small (it holds the one scope, not the claims) | risk 10 |
| SES-21 | L2 | Start twice against the same database | Migrations apply once; `release.loaded` is written | fix C6, E2 |
| SES-22 | L1 | Purpose not in the list defined in `policy/` | Refused | review 2 minor 4 |

## Test data

- A test key pair acting as Keycloak for L1 (tokens minted by the test); the real realm for L3.
- Persons: entitled to one mandate; to two mandates and a restricted list; a steward; two compliance officers.
- The named wall scopes of `policy/`.
- A fake `opa` that can say yes, say no, say nothing.

## How to run

```
docker build -f services/session-service/Dockerfile --target test .     # L1
sh services/session-service/checks/l2.sh                                 # L2, a throw-away project
sh deploy/images/keycloak/tests/l2.sh                                    # L2 with real Keycloak tokens (step 6)
sh services/session-service/checks/stack.sh                              # L3, L4 on the running platform
```

Where each case is, and which wait for a later branch: `services/session-service/TESTPLAN.md`.
