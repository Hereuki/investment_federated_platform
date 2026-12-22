# Test plan - oversight-service

| | |
|---|---|
| Element | `oversight-service-<cell>`: steward and compliance actions, kept apart from ordinary questions (fix C4) |
| Folder | `services/oversight-service/` |
| Design | sections 2.3, 6.1 (`oversight`, `stewardship`), 6.2, 14 |
| Enforcement | supports EP3: restrictions and all-walls sessions |

## What it must do

1. Take a steward's request for an all-walls session and hold it until a second, named person approves it.
2. Add or remove a restriction (an item agents must no longer see) - both directions need two different people.
3. Approve an erasure request for the audit service - two different people.
4. Look up an audit reference for a compliance officer.
5. Have every approval checked by the session service from the two people's Keycloak tokens and a recent
   sign-in; never decide it alone.
6. Audit every request, approval, refusal and expiry. Make approvals time-limited.

## What it must refuse

- Any action with one person only, or with requester = approver.
- An approver without a compliance role; an approver whose sign-in is not recent.
- An approval that has passed its time limit; a second use of a single-use approval.
- A call that did not come through `ask-service`'s pass-through with the person's own token.
- Anything from an agent, the portal directly, or another cell.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| OVS-01 | L2 | A steward requests an all-walls session; a compliance officer approves it | The session service issues the all-walls session with the approval claim and an expiry; request and approval are audited | decision Q3, fix D5 |
| OVS-02 | L1 | The steward approves their own request | Refused | fix D5 |
| OVS-03 | L1 | A second steward (no compliance role) approves | Refused | decision Q3 |
| OVS-04 | L1 | The approver's sign-in is older than the allowed age | Refused "sign in again" - the check is the session service's | fix D5 |
| OVS-05 | L2 | The approved session is used after its expiry | Refused at `steward-query` and at the supervisor of the all-walls endpoint | fix C1 |
| OVS-06 | L2 | Two compliance officers add a restriction on one issuer | Stored in the registry; audited; from now on every earlier build shows the standing notice | fix B5, D5 |
| OVS-07 | L1 | One compliance officer alone adds a restriction; alone removes one | Both refused | fix D5 |
| OVS-08 | L2 | Two compliance officers remove a restriction | Removed; audited | fix D5 |
| OVS-09 | L2 | Two compliance officers approve an erasure for person C | The audit service destroys C's key; the approval is an event | fix D5, decision Q7 |
| OVS-10 | L1 | A request arrives with a valid assertion from the portal, an agent, `query-api` | Refused: only `ask-service` may forward | fix C4, C5 |
| OVS-11 | L1 | A request forwarded by `ask-service` with a person token whose subject differs from the acting person | Refused | fix B1 |
| OVS-12 | L2 | Audit reference look-up by a compliance officer; by a risk analyst | Officer: the receipt. Analyst: refused | design 6.2 |
| OVS-13 | L2 | A pending approval passes its time limit | It expires; the expiry is audited; approving it later is refused | decision Q3 |
| OVS-14 | L3 | In the browser: steward asks, compliance officer approves, steward runs an all-walls query | The query returns rows of several walls; every step is in the audit trail | decision Q3 |
| OVS-15 | L4 | From the portal container, connect to `oversight-service` | No route | fix C5 |
| OVS-16 | L2 | Start twice against the same database | Migrations apply once; `release.loaded` is written | fix C6, E2 |

## Test data

- A PostgreSQL with `IFP_DB_ROLE` of the platform server, database `oversight`. **Open point:** the contract
  gives this service no database and no database network (`docs/contracts/topology.md`: "Keeps no data of its
  own"; approvals are kept by `session-service`). This item and OVS-16 are to be settled against the contract
  when the branch of this service starts.
- Demo persons: one steward, two compliance officers, one risk analyst.
- A fake session service for L1 that reports "same person", "no role", "sign-in too old".

## How to run

```
docker compose build python-base
docker build --target test services/oversight-service
docker compose -f services/oversight-service/compose.test.yaml -p ifp-test-oversight run --rm test
```
