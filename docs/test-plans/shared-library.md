# Test plan - shared library (`ifp_common`)

| | |
|---|---|
| Element | The one shared Python package, installed in the base image `ifp/python-base` that every in-house service starts from |
| Folder | `libs/ifp_common/`; `deploy/images/python-base/` |
| Design | sections 7.2, 7.10, 8; formats in `docs/contracts/tokens.md` |
| Enforcement | it implements, once, the checks every enforcement point relies on: assertions, session tokens, envelopes |

## What it must do

1. **Settings**: read environment variables only; fail at start, with the variable's name, when a required one
   is missing; expose `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE`.
2. **Logs**: one JSON object per line: time, service, cell, level, event, ids.
3. **Errors**: the one error body `{ "error": { "code", "message", "audit_ref" } }` with the right status.
4. **Service assertions**: make and check the 60-second signed assertion (issuer = the calling service,
   intended recipient, one-time id, expiry); a callee-side list of allowed callers.
5. **Session tokens**: check signature (public-key file), expiry, intended recipient, and expose person or
   system, agent, ONE wall scope, region, purpose, run id, conversation id, question hash.
6. **Envelopes**: sign and verify a query result with its provenance; bind it to a session and a run.
7. **Audit client**: write an event and return its id; make "write or refuse" easy to use correctly.
8. **Keyed hashes**: one helper for every content hash.
9. **Migrations**: apply numbered SQL files once, under a database advisory lock.
10. **Health**: the `/healthz` and `/readyz` endpoints every service mounts.
11. **Wall sets**: one function for "every wall of this row is in this scope", used by services and tests.

## What it must refuse

- An assertion that is expired, addressed to another service, replayed, signed by an unknown key, or valid for
  longer than 60 seconds.
- A session token with a bad signature, expired, issued for another recipient, signed by another cell, or
  holding more than one wall scope.
- An envelope whose signature fails, or whose session or run differs from the one expected.
- A log call given business content fields (question, answer, prompt, fact values).
- A second, concurrent migration run; a migration file changed after it was applied.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| LIB-01 | L1 | Start with a required setting missing | A plain error naming the variable; exit code not 0 | conventions |
| LIB-02 | L1 | Log an event with ids | One line of valid JSON with the fixed fields | conventions |
| LIB-03 | L1 | Log with a field named `question`, `answer`, `prompt` or `facts` | Refused (the field is dropped and a warning event is logged), so content cannot slip in by habit | conventions: logs |
| LIB-04 | L1 | Raise each standard error | The body has `code`, `message`, `audit_ref` and the right status | conventions: errors |
| LIB-05 | L1 | Make an assertion and check it at once; after 61 seconds (clock faked) | Accepted; refused | design 7.2 |
| LIB-06 | L1 | Check an assertion addressed to another service; one signed by an unknown key | Refused | design 7.2 |
| LIB-07 | L1 | Check the same assertion twice | The second is refused (one-time id) | review 2 minor 7 |
| LIB-08 | L1 | A caller not on the callee's allowed list, with a valid assertion | Refused | design 7.2 (flat control network) |
| LIB-09 | L1 | Session token: valid; bad signature; expired; other recipient; signed with the other cell's key | Accepted; four refusals with distinct codes | risk 4 |
| LIB-10 | L1 | Build a token with two wall scopes | The maker refuses to build it; the checker refuses to accept one built by hand | "never two wall scopes in one token" |
| LIB-11 | L1 | A Keycloak-shaped token offered where a session token is expected | Refused | risk 4 |
| LIB-12 | L1 | Sign an envelope; verify; change one byte of a fact; change the provenance | Verifies; both changes fail | EP3, EP4 |
| LIB-13 | L1 | Verify an envelope against another session id; another run id | Refused | fix A4 |
| LIB-14 | L1 | Keyed hash of a short text with two different keys; plain hash of the same text | Three different values; the helper never returns the plain hash | fix E1 |
| LIB-15 | L1 | Audit client when the audit service answers; times out; refuses | An id; an exception the caller cannot ignore, twice | audit rule |
| LIB-16 | L1 | Wall sets: row {} in scope {}; row {A} in scope {A,B}; row {A,B} in scope {A}; row {A} in scope {} | Visible; visible; hidden; hidden | fix D2 |
| LIB-17 | L1 | A property test of the wall function against plain set inclusion | Always agree | fix D2 |
| LIB-18 | L2 | Migrations: apply three files to an empty database; apply again | Applied once each; the second run is a no-op | fix C6 |
| LIB-19 | L2 | Two processes apply migrations at the same time | One waits for the other; no error; no double apply | fix C6 |
| LIB-20 | L2 | Change the text of an applied migration file | The next start refuses with the file's name | fix C6 |
| LIB-21 | L1 | Mount the health endpoints; make a dependency unreachable | `/healthz` stays 200; `/readyz` turns 503 | conventions |
| LIB-22 | L1 | Build the base image | Runs as user and group id 10001; the package is importable; pinned dependency versions | fix H4, conventions |
| LIB-23 | L1 | Read public keys from the keys folder; a key file is replaced by rename | The new key is picked up; a half-written file is never read | review 1 finding 1.8 |
| LIB-24 | L1 | `decimals.fixed`: `"4.50"` with scale 1; `"37.40000000000000000000"` with scale 2; `"0.125"` and `"-0.125"` with scale 2; `"-0.001"` with scale 2; `"5"` with scale 0; a float | `"4.5"`; `"37.40"`; `"0.13"` and `"-0.13"`; `"0.00"`; `"5"`; refused | contracts: `generated-layout.md`, 2.4 |
| LIB-25 | L1 | `questions.matches`: an address against an id; `4.50` against `"4.5"`; `...+00:00` against `...Z`; a `contains` text; a `provenance` date; then one wrong value of each kind | Pass; each wrong value gives one failure code, and no failure code holds a value | contracts: `generated-layout.md`, 4.5 |
| LIB-31 | L1 | `query_plan.vocabulary` of a contract; a vocabulary changed by hand (a label, a property, a relationship type, an end) | Only the classes the contract and the projection hold, the relations whose two ends are held, labels and types from the label map; every change refused by `check_vocabulary`; the tool lists the words in under 2000 characters | query-plans.md 2, 6 |
| LIB-32 | L1 | `query_plan.check` on good plans, then one plan per refusal reason | Good plans in a deterministic canonical form, directions inferred; each reason of section 4 caused once; the reason is a word, never caller text | query-plans.md 3, 4 |
| LIB-33 | L1 | `query_plan.compile_plan`; a hostile filter value; decimals and dates; the guard on texts a plan never compiles to; `envelope.MARKS` | The build match first, `NOT n<k>.id IN $deny` on every node, `LIMIT limit + 1`, only MATCH, WHERE, RETURN, ORDER BY, LIMIT and count, toLower, date; values only as parameters (the hostile text never in the Cypher); decimals scaled, dates through `date()`; the same plan gives the same text; an envelope may carry the mark `plan` | query-plans.md 5, tokens.md 4.4 |

## Test data

- Test key pairs generated inside the test; a fake clock.

## How to run

```
docker build --target test -f deploy/images/python-base/Dockerfile .
```

The build context is the repository root, because the base image installs `libs/ifp_common`.
The database cases (LIB-18 to LIB-20) use `libs/ifp_common/compose.test.yaml`.
