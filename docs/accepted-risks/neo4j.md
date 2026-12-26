# Accepted risks: Neo4j and GDS (`ifp/neo4j-slot`)

Drawing 07 (revision 7) serves the graph with Neo4j 5 Community and Graph Data Science (GDS)
Community, one instance per live build behind its slot supervisor (the Ontop engine it replaced
was removed in branch 54). The owner accepted the
drawing; decisions are in `docs/design/decisions.md` section 4a, the open points in
`docs/design/left-out.md` items 23 and 24. This file lists what is accepted about the
dependency and what contains it. Test ONT-24 (the image's test
stage) checks that the base image is pinned by its fingerprint and that this file names it.

## The pinned base image and what the derived image adds

| Item | Value |
|---|---|
| Base image | `neo4j:5.26.35-community` (Neo4j 5 long-term-support line) |
| Fingerprint | `sha256:1d8d184679210c332c1ce719bc6b4d17dbed03ee80c419d0c10296fe6ecf3fd5` (the multi-platform index of 2026-12-19) |
| Where | the four `FROM neo4j:` lines of `deploy/images/neo4j-slot/Dockerfile` |
| GDS | `neo4j-graph-data-science-2.13.16.jar` from graphdatascience.ninja, SHA-256 `6b242e2d3f1fcf58f6f2f8186aa4b093a045d6b71a1a0f3451647988fcdf2abe` (the version the GDS compatibility matrix gives for 5.26.35) |
| Removed from the base | APOC (`labs/`), the GenAI and fleet-management plugins (`products/`); `plugins/` holds GDS only |
| Added | CPython 3.13.18 (python-build-standalone 20261215, SHA-256 pinned), the packages of `libs/ifp_common/requirements.txt`, the Neo4j driver 5.28.8 and pytz (by hash, `services/neo4j-supervisor/requirements.txt`), `ifp_common`, the supervisor, `generated/templates/`, `generated/policy/data.json`, the slot settings `neo4j.conf` |

## Licences

| Component | Licence | Where in the image | Status |
|---|---|---|---|
| Neo4j 5.26.35 Community | GPLv3 | `/var/lib/neo4j/LICENSE.txt` | accepted while both cells are one legal entity (left-out item 23); no `ifp/*` image leaves the machine (`pull_policy: never`, never pushed; phase H rule 8) |
| GDS 2.13.16 | `NOTICE.txt`: GPLv3 for the Neo4j-owned code; `LICENSES.txt`: the third-party licences (Apache-2.0, BSD-2/3, EPL-1.0, MIT, ...) | `/var/lib/neo4j/licenses/gds/` | as Neo4j |
| GDS 2.13.16 | its own `LICENSE.txt` is a **Neo4j pre-release agreement** (evaluation terms), not GPLv3; the GitHub release has the same mismatch (branch 40, NSI-03) | `/var/lib/neo4j/licenses/gds/LICENSE.txt` | **open for legal, with item 23** (owner, 2026-12-25: phase H goes on). The image check fails if the text changes, so a new GDS version is read again |
| Neo4j Python driver 5.28.8 | Apache-2.0 | `/opt/python/lib/python3.13/site-packages/neo4j` | accepted (as every in-house Python package) |
| CPython 3.13.18 | PSF | `/opt/python` | accepted (the in-house Python of every supervisor) |

## What contains every alert

These hold whatever the alert is; the tests named in brackets check them.

1. **No way in but the supervisor.** Bolt listens on `127.0.0.1:7687` only, HTTP and HTTPS are
   off, so the browser is gone (NSI-04, NSI-05; ONT-19 at L2 and L4). The
   container has no published port; the supervisor on port 8000 is the only listener.
2. **The supervisor passes one kind of request.** `POST /v1/run` by template id, after the
   service assertion of an allowed caller and a session token that matches the slot (admission
   checks 1 to 7, ONT-01 to ONT-04). A body carrying Cypher text is refused (ONT-27); a template id
   that is not in the release gives 404 (ONT-26). Neo4j's own error text is never passed back.
3. **Only compiled Cypher runs, values bound as parameters.** The release is baked into the
   image; the compiler's checker (branch 43) admits a closed allow-list; every value, `$deny`
   included, is a parameter (ONT-25, ONT-28).
4. **Community has no roles, and over Bolt administration commands go to the system database,
   which is never read-only.** The slot's one user is an administrator. So the supervisor is the
   only barrier in front of Bolt: the procedure allow-list cannot remove Neo4j's built-in
   `dbms.*`, `db.*`, `tx.*` procedures (branch 40, NSF-02; NSI-06 checks this is still so), and
   `SHOW` / `TERMINATE TRANSACTIONS` are reported as read queries (NSF-01). Contained by 1, 2 and
   3: no caller text reaches Bolt. The steward instances (branch 46) rely on guard 1, the closed
   clause list, as the owner decided (left-out item 24 (d)).
5. **The user database is read-only after the load.** Step 5 restarts the server with
   `server.databases.read_only=neo4j` (Community has no dynamic way, NSF-03); step 6 checks that a
   write is refused before the slot is ready (ONT-29, ONT-30); a write is refused by Neo4j
   (ONT-31).
6. **Logs hold no query and no restricted id.** `db.logs.query.enabled=OFF` and
   `db.logs.query.parameter_logging_enabled=false` (NSI-04). `debug.log` held no query text after
   failed queries in branch 40 (NSF-04); it holds the configuration at each start and one warning
   per GDS procedure not allowed. The log test searches every file of the slot's data volume
   (logs, store, transaction logs) for the marker deny ids sent (ONT-40).
7. **No state kept beyond the build.** Read-only root file system, `/tmp` in memory (executable:
   the import's JNA needs it, NSF-09), all capabilities dropped, user 10001, no private key. The
   store, the transaction logs and the log files are on the slot's own data volume and are
   deleted when the slot is freed or re-pointed (ONT-06, ONT-42). The Neo4j password is never
   logged; it is set with `neo4j-admin dbms set-initial-password` (the contract's load step 1), so
   for that one short process it is on a command line inside the container (see the alerts).
8. **No route out.** A slot is on `<cell>-serving` only (it leaves `<cell>-serving-db`); internal
   network, no route to the internet (ONT-23 at L4).
9. **Memory and time are bounded.** 2,048 MiB per slot (heap 768 MiB, page cache 64 MiB; branch
   40), `db.transaction.timeout=25s`, the budget per call, the projection size rule of the
   compiler and the supervisor (left-out item 24 (b); ONT-35), the sweeper (ONT-38).

## The accepted alerts

| Alert | Why accepted | What contains it |
|---|---|---|
| GPLv3 (Neo4j Community, GDS Community) | the owner's decision 2 of drawing 07, while both cells are one legal entity | no image leaves the machine (rule 8); left-out item 23 |
| GDS's `LICENSE.txt` is a pre-release agreement | NSI-03; the GitHub release has the same text | open for legal with item 23; the image check fails on a change |
| Community has no roles: the one user is an administrator; `dbms.*` cannot be removed | the Community edition; Enterprise is not an option (licence) | 1 to 4 |
| `debug.log` may hold query text on failures (drawing 07, `*`) | measured: it held none in branch 40 (NSF-04) | 6, re-checked by the L2 log test in every gate |
| GDS stops up to about 5 s after `db.transaction.timeout` (NSF-06) | GDS checks the termination flag between steps | the supervisor terminates its own transaction after the call's time, waits `RUN_CONFIRM_SECONDS`, and stops Neo4j when the end cannot be confirmed: 503 `run_unconfirmed` (ONT-37, ONT-39) |
| The initial password is an argument of `neo4j-admin dbms set-initial-password` (contract, load step 1): visible in the process list of the container's host for the second or so the command runs | the contract's choice; the password is per build, random, and opens only a Neo4j that listens on the loopback address of that container | 1, 7; an alternative that keeps it off every command line (`ALTER CURRENT USER` over Bolt at the first start, worked at L2 in branch 42 before the contract was final) is open for the contract |
| Findings of an image scanner on `ifp/neo4j-slot` | not scanned in branch 42 | **to be scanned before the first switch branch (47)**, one row per finding rated high or critical in a table here; the image is not switched on for an agent with an unlisted one |

How to scan (the fingerprint above must still be the one in the `FROM` lines):

```
docker scout cves --only-severity critical,high neo4j:5.26.35-community
docker build -f deploy/images/neo4j-slot/Dockerfile -t ifp/neo4j-slot .
docker scout cves --only-severity critical,high local://ifp/neo4j-slot
```
