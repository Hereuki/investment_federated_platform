# Test plan - audit-service

| | |
|---|---|
| Element | `audit-service-<cell>`: the single writer of the audit trail; with it the anchor reader `audit-anchor-<cell>` and the command line of `audit-service` (`docker compose exec audit-service-<cell> python -m app.cli <command>`) |
| Folder | `services/audit-service/`, `services/audit-anchor/` |
| Design | sections 2.7, 3.3 (Audit), 4.2, 4.5, 14 |
| Enforcement | all four enforcement points refuse to work when it cannot write |

## What it must do

1. Append events to a chain: each event carries a keyed hash of the event before it. The chain key is held by
   the service, not by the database.
2. Store questions, prompts, answers and envelopes encrypted, with a key that needs the keys of every person
   the payload concerns (the asker and the people named in the facts).
3. Make every content hash keyed, so a short text cannot be guessed from its hash.
4. Append the latest hash to the anchor volume.
5. Serve receipts. Release a stored answer **only with a session token**, after checking owner and wall scope
   itself.
6. Accept "opened" and "closed" events for queries and model calls; `release.loaded` at every start of every
   service.
7. Verify (the command `verify` of the service's command line): recompute the chain, compare with the
   anchor, and report every "opened" event that has no "closed" event.
8. Erase: destroy one person's key after a recorded two-person approval; the text becomes unreadable and the
   chain stays intact.

## What it must refuse

- A write from a caller not on its list (service assertion); any update or delete of an event.
- Releasing a stored answer on a service assertion alone, to a person who is not the owner, or to a session
  whose wall scope does not cover the answer's.
- An erasure with no approval, or approved by one person.
- An event that does not match the event format of `docs/contracts/`.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| AUD-01 | L2 | Append 100 events from different services | Each stores the keyed hash of the one before; the verify command reports "intact" | drawing 03 audit |
| AUD-02 | L2 | Change one stored event directly in the database (as a superuser, test only); delete one | Verify reports the first broken link and its position | tamper evidence |
| AUD-03 | L2 | Replace the whole table with a consistent but different chain | Verify reports a mismatch with the anchor | anchor, shape 9 |
| AUD-04 | L2 | As `audit_writer`, try UPDATE and DELETE | Refused by the database | design 3.1 |
| AUD-05 | L1 | A write with no assertion; from a caller not on the list; with a malformed event | Each refused | design 7.2 |
| AUD-06 | L2 | Store an answer for person A that names person C; read the payload column directly | The stored bytes do not contain the question, the answer or the marker values | decision Q5 |
| AUD-07 | L2 | Compute the plain hash of a short question and search the stored hashes | Not found: hashes are keyed | fix E1 |
| AUD-08 | L2 | Release the stored answer with A's session token for the same wall scope | The answer is returned | fix B2 |
| AUD-09 | L2 | Release with a service assertion only; with B's session token; with A's token for another wall scope | All refused | fix B2 |
| AUD-10 | L2 | Destroy C's key with a two-person approval; release the answer of AUD-06 to A | The text is unreadable ("erased"); verify still reports "intact"; the erasure is itself an event | decisions Q5, Q7 |
| AUD-11 | L2 | Erasure with no approval; with requester = approver | Refused | fix D5 |
| AUD-12 | L2 | Write `query.opened` with no `query.closed`; write `model.opened` with no `model.closed`; run verify | Both are listed as findings | fix E1 |
| AUD-13 | L2 | Write `release.loaded` from three services | Each is stored with its fingerprint; a later decision event can refer to it | fix E2 |
| AUD-14 | L2 | Ask for a receipt of a filed answer | Queries run, builds used, model calls, route, place in the chain | design 4.4 |
| AUD-15 | L3 | Stop the audit service; ask the slice question | The question is refused "cannot be recorded"; no query runs; no model is called | drawing 02 rule |
| AUD-16 | L3 | Stop the audit service after the answer was produced but before filing | The answer is not shown; the turn is "not recorded" | fix A3 |
| AUD-17 | L4 | From every container except `audit-service`, connect to `audit-db` | No route | design 14 |
| AUD-18 | L2 | Read the anchor through `audit-anchor` | The latest hash equals the chain's last hash | shape 9 |
| AUD-19 | L2 | The command line of `audit-service` (`docker compose exec audit-service-<cell> python -m app.cli <command>`): `verify` on an intact chain, then after AUD-02; `head` | `verify` ends with code 0 and no finding, then with code 1 and the finding; `head` prints the newest position, its hash and the newest anchor (`docs/contracts/api/audit-service.md`, section 8). There is no `admin` container: listing builds and slots is the command line of `registry-api`, and an erasure is not a command (AUD-10, AUD-11) | design 2.6 |
| AUD-20 | L2 | Two writers append at the same moment | Both events are in the chain, in one order, with no fork | single writer |
| AUD-21 | L2 | Start twice against the same database | Migrations apply once | fix C6 |
| AUD-22 | L4 | Search the service's logs for marker values and question text | None found | conventions: logs |

## Test data

- A PostgreSQL with `IFP_DB_ROLE` of the audit server.
- Test persons A, B, C; a class marked "describes a person" in the ontology fixture.
- Event fixtures for each event name of `docs/contracts/`.

## How to run

```
docker compose build python-base
docker build --target test services/audit-service
docker compose -f services/audit-service/compose.test.yaml -p ifp-test-audit run --rm test
```
