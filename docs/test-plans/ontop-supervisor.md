# Test plan - Ontop image and its supervisor

**Until branch 54.** Drawing 07 replaces Ontop by Neo4j. This plan stays in force, as written, for
the Ontop slots and the two steward endpoints until branch 54 removes them (the steward endpoints
leave the default start in branch 53). Its successor is `neo4j-supervisor.md`, which keeps the ONT ids
of the cases that carry over and lists the cases that go in 54.

| | |
|---|---|
| Element | The derived Ontop image: Ontop 5.5.0 (pinned by fingerprint), the PostgreSQL driver and the in-house **supervisor** (Python). Runs as `ontop-slot-01..10-<cell>` and as `ontop-steward-<cell>`, `ontop-steward-allwalls-<cell>` |
| Folder | `deploy/images/ontop/` |
| Design | sections 2.5, 3.2, 3.3, 7.2, 7.4, 7.6, 14; fix C1; decisions D3, D11, D14 |
| Enforcement | back end of EP3. The supervisor's admission check is the barrier that does not depend on the query API |

## What it must do

1. **Translate**: Ontop turns a SPARQL query into SQL and runs it as the assigned build's own database user.
2. **Listen only through the supervisor**: Ontop itself listens on the container's loopback. The supervisor is
   the only listener on the network.
3. **Admit** a call only if: the caller's service assertion is valid and from an allowed caller (a query API
   instance or the builder); the session token's signature checks out against the public-key file and it has
   not expired; and the token's **agent, wall-scope id and region equal the slot's assignment**.
4. For the all-walls steward endpoint also require the approval claim and its expiry.
5. **Re-point**: when the assignment file changes (written under a temporary name, then renamed), stop and
   start the Java child in place, in the same container.
6. **Report health**: "idle" when there is no assignment (a tiny loop, no Java); otherwise healthy only when a
   real probe query reaches the build's tables.
7. Stay within its limits: Java heap 384 MB in a 1 GB container; a pool of 4 database connections.
8. Keep no data; have no published port; be on internal networks only.

## What it must refuse

- A call with no or a bad assertion; from a caller not on its list (for example the tick consumer or another
  slot).
- A call with no session token, a bad signature, an expired token, the other cell's token, or a token whose
  agent, wall scope or region differs from the assignment.
- Any connection to Ontop's own port from outside the container.
- SPARQL updates (Ontop is read-only) and Ontop's development endpoints, except the reformulation endpoint
  for the builder.
- Starting Java on a half-written assignment file.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| ONT-01 | L1 | Supervisor unit: a valid assertion and a token matching the assignment (Ontop faked) | The query is forwarded; the answer is returned unchanged | fix C1 |
| ONT-02 | L1 | Token for another wall scope; another agent; another region | Each refused with its reason; nothing is forwarded | fix C1, D1 |
| ONT-03 | L1 | No assertion; assertion of a caller not on the list; expired assertion; replayed assertion | Each refused | design 7.2 |
| ONT-04 | L1 | No token; bad signature; expired; signed by the other cell's key | Each refused | risk 4 |
| ONT-05 | L1 | All-walls mode: a steward token with no approval claim; with an expired approval; with a valid one | Refused; refused; forwarded | decision Q3, fix C1 |
| ONT-06 | L1 | Assignment file replaced by rename | The Java child is stopped and started once with the new assignment | fix C1 |
| ONT-07 | L1 | A half-written file under the temporary name appears | Ignored: nothing restarts until the rename | review 1 finding 1.8 |
| ONT-08 | L1 | No assignment | Health says "idle"; no Java process exists | shape 7 |
| ONT-09 | L1 | The Java child dies | The supervisor reports unhealthy and starts it again; repeated failure stays unhealthy with a reason | design 7.4 |
| ONT-10 | L2 | Real Ontop against a fixture build schema with real keys: a query of the slice template | Rows equal the SQL-computed expected answer; Ontop needed no lens for these tables | decision D3 |
| ONT-11 | L2 | Check which database user ran the SQL (database log of the fixture) | The build's reader user | drawing 05 |
| ONT-12 | L2 | The same slot pointed, by a correct assignment, at build A; query for a table of build B by name | Fails: the user cannot read B | EP3 second barrier |
| ONT-13 | L2 | Re-point from build A to build B; query | Rows of B; the earlier connections are closed | design 7.6 |
| ONT-14 | L2 | A SPARQL update; a query against a development endpoint other than reformulation | Refused | decision D14 |
| ONT-15 | L2 | The builder asks the reformulation endpoint for the SQL of the slice template | SQL is returned; running it directly gives the same rows | decision D14 fallback |
| ONT-16 | L2 | Open more than 4 parallel queries | They queue; the database never sees more than 4 connections from this slot | fix C2 |
| ONT-17 | L2 | Memory under 50 queries in a row | The container stays under its 1 GB limit and is not killed* | fix C1 |
| ONT-18 | L2 | Steward mode: a query over the lens views of the record tables as `steward_ro` | Rows behind no wall only | design 2.5 |
| ONT-19 | L4 | From `tick-ingest`, from another slot, from an agent container: connect to a slot's supervisor port and to Ontop's port | No route, or refused by the supervisor; Ontop's port is closed to all | fix C1, C3 |
| ONT-20 | L4 | From `query-api` (agents' instance): connect to the steward endpoints | No route | fix C4 |
| ONT-21 | L4 (`services/query-api/checks/ont21_check.sh`, the Ontop form while Risk is on Ontop; the Neo4j form in `neo4j-supervisor.md` ONT-21) | In the test stack only, the test changes the registry's records so that scope A's live entry points at scope B's build and slot; then a question is asked in scope A | Refused "build identity mismatch" with an alarm; no row of B is returned. A direct call to B's supervisor with A's token is refused as well | fix C1, D1 |
| ONT-22 | L4 | Count running Java processes in a fresh default start | 8 per cell in slots, plus the 2 steward endpoints per cell: 10 per cell, 20 in all; 2 idle slots per cell with no Java | decision D11, shape 7 |
| ONT-23 | L4 | From any slot: resolve `record-db`, the internet | No route | decision D14 |
| ONT-24 | L1 | Image check | The base image is referenced by fingerprint; the accepted alerts are listed in `docs/accepted-risks/ontop.md` | decision D14 |
| ONT-25 | L2 | A value with quotes and braces arrives inside a filled template | It is a literal in the SQL parameters or text-encoded; the query shape is unchanged | design 3.2 |

## Test data

- A fixture build schema with keys, an identity row and a reader user; a second build.
- Test keys for assertions and tokens; an assignment file per case.

## How to run

```
docker compose build python-base
docker build --target test deploy/images/ontop
docker compose -f deploy/images/ontop/compose.test.yaml -p ifp-test-ontop run --rm test
```
