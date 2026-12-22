# audit-service

The image `ifp/audit-service`: the single writer of the audit trail of one cell
(`audit-service-<cell>`). Contract: `docs/contracts/api/audit-service.md` (the whole file),
`docs/contracts/tokens.md`, `docs/contracts/data-model.md` section 6.

## What it does

- **Chain.** Every event gets the next `seq` and a keyed hash (HMAC-SHA-256 with `chain.key`)
  over its own content and the hash before it. The key is a file of this service; it is never
  in the database. Appends happen one at a time: every writing transaction first takes the
  advisory lock 7801, in this process and across processes.
- **Payloads encrypted per person.** A question, an answer, a prompt, an envelope is stored
  as AES-256-GCM ciphertext under a key of its own. That key is split into one share per
  person the payload is about (the asker and every data subject named); each share is locked
  with that person's key, which is itself wrapped under `payload-master.key`. All shares are
  needed to read the payload.
- **Keyed content hashes.** `content_hmac` of a payload is a keyed hash (`content-hash.key`),
  so a short question cannot be found by hashing guesses.
- **Anchors.** After `AUDIT_ANCHOR_EVERY_EVENTS` events or `AUDIT_ANCHOR_EVERY_SECONDS`
  seconds the newest hash is handed to `audit-anchor`, which keeps it on a volume this
  service cannot reach; then the row in `aud.anchor` and the event `anchor.written` are
  written in one transaction.
- **Receipts.** Filing an answer (`POST /v1/answers`) checks every envelope (signature, cell,
  session, run, and that this trail recorded it) and returns where the answer sits in the chain.
- **Release of a stored answer** (`GET /v1/answers/{ref}`) only with a session token. This
  service checks the owner (`sub`) and the wall scope itself; a refusal is 404, and nothing is
  decrypted for a refused request. The release is itself an event (`answer.reopened`).
- **Opened and closed events**, `release.loaded` of every service, its own `release.loaded`
  at each start.
- **Erasure** (`POST /v1/erasures`) after a two-person approval: the person's key is
  destroyed (four columns set to NULL), no event and no payload row is touched, the chain
  still verifies, and the erasure is an event. Then the old key is removed from the files
  of the database server ("Erasure and the files of PostgreSQL" below).
- **Look-up and search** of events for stewards (`GET /v1/events`, `GET /v1/events/{id}`),
  inside their wall scope.
- **Command line** `python -m app.cli verify | head` (below).

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on
SIGTERM): one process, one Uvicorn worker. Runs as user 10001 with a read-only root file
system. Networks: `<cell>-control` (its callers), `<cell>-audit` (its database),
`<cell>-anchor` (`audit-anchor`).

At start, in this order: settings; the key files `own/assertion.key`, `own/chain.key`,
`own/content-hash.key`, `own/payload-master.key` and `public/keys.json`; the migrations of
`migrations/` as `audit_owner` through `ifp_common.migrate` (it waits 1 s, doubling to 10 s,
while the database is down; two instances started at once apply each file once); a check of
the last 1,000 events of the chain; its own `release.loaded`. A missing setting or key file
stops the start with one plain line. A start that finds a destroyed key cleans the files of
the database server once more (below).

One instance per cell. Two instances on one database write one chain (tested), but each
process has its own memory of used assertions and of idempotency keys: an assertion refused
as replayed by one instance is accepted once by the other.

The image holds `/app/generated/policy/data.json` (a copy of `generated/policy/data.json`):
session tokens are checked against the wall scopes it registers. It holds
`/app/generated/release.json` if the repository has one.

`/readyz` has three checks: `audit_db`, `anchor` (the last anchor attempt succeeded),
`chain_tail` (the check at start found the last 1,000 events intact).

## Memory

The container has 160 MiB; on a host without swap the kernel ends it when it needs more.
Idle it uses 55 MiB (measured). What takes memory is a large request body: to be parsed it
is held as bytes, as one text and as the parsed values.

- **A budget for the bodies in work** (`app/api.py`, `BodyBudget`): 76 MiB. A body of more
  than 64 KiB is charged 12 bytes per byte of its declared length before it is read, and
  waits, unread, until that fits; a body without a declared length is charged the whole
  budget. So an event of the largest size is worked on alone, and the usual small event
  never waits. A body that has waited 4 seconds, or that comes when 32 are waiting already,
  gets 503 `audit_unavailable` with `Retry-After: 1`; nothing was appended.
- **What one body costs** (`body_cost`) is counted on the bytes, before the body is decoded:
  twice its size for plain ASCII; up to 11.5 times when it holds characters outside the
  Basic Multilingual Plane (Python then keeps the whole text with four bytes per character)
  and escapes; 256 bytes for every value (object, array, text, number). A body that would
  cost more than the budget gets 413 `payload_too_large`; a body larger than half the budget
  (38 MiB) is refused before it is read. This bound was measured with Python 3.13
  (`tests/test_memory.py` measures it again in every build).
- **What this refuses that the contract allows:** an event of 16 payloads of 1 MiB fits when
  its text is ASCII, also with every character written as an escape (a body of 32 MiB). It
  does not fit when the text is mostly characters outside the Basic Multilingual Plane: of
  such text 10 payloads of 1 MiB fit, 16 are refused with 413. `POST /v1/answers` could by
  its limits be 131 MiB; more than 38 MiB is refused.
- **The C library** is told to give every freed block of 256 KiB or more back to the system
  (three variables in the Dockerfile). Without that the memory in use crept up with every
  large request: 144, 155 and 160 MiB in three rounds of the same three requests.

Measured in the L2 project, without swap: three bodies of 32 MiB at the same moment, five
rounds: all stored, highest use 126 MiB, 56 MiB when idle again. The same three requests
against an instance without the budget: ended by the kernel (exit code 137).

Not bounded by the budget: the answer to a release or a look-up (it is built from rows of
at most 1 MiB each; an answer with many large envelopes was not measured), and the verify
command, which is a second process when it runs inside this container: 97 MiB at the peak
together with an idle service over 492 events, and the reviewer measured 103 MiB over
41,402 events. `verify` at the same moment as a body of the largest size was not measured
and can need more than 160 MiB; `docker compose run --rm audit-service-<cell> python -m
app.cli verify` runs it in a container of its own.

## The database side

`deploy/db/audit/` makes the roles `audit_owner` and `audit_writer`, the database and the empty
schema, and takes the password from the superuser (network sign-in as superuser is refused).
It also gives `audit_writer` membership in `pg_checkpoint` and the right to call
`pg_switch_wal()`, and sets `wal_recycle = off` (the erasure, below).
`migrations/0002_erasure_scrub.sql` gives `audit_writer` the MAINTAIN right on
`aud.subject_key` and adds the index verify uses to find `erasure.done` events.
`migrations/0001_trail.sql` makes the five tables of `data-model.md` section 6 and:

- `audit_writer` gets SELECT and INSERT, and UPDATE of four columns of `aud.subject_key`
  (the erasure). It has no UPDATE, no DELETE, no TRUNCATE and owns nothing.
- Triggers refuse UPDATE, DELETE and TRUNCATE on `aud.event`, `aud.payload`,
  `aud.payload_share` and `aud.anchor` for every role (`ifp:append_only`), and DELETE and
  TRUNCATE on `aud.subject_key`. An UPDATE of `aud.subject_key` may only destroy a key that
  is still there (`ifp:key_destroy_only`).
- A trigger refuses an event that does not continue the chain: `seq` must be the last + 1
  and `prev_hash` the last hash (`ifp:chain_link`). Unique indexes hold "one closed event
  per opened event", "one filed answer per turn" and "one use per approval".

## Erasure and the files of PostgreSQL

Setting the key columns to NULL is not enough. PostgreSQL keeps the old row version in the
table file until the table is cleaned, and the row as it was inserted in its write-ahead
log (WAL). The review read the wrapped key back from both and, with the payload master key,
opened an erased answer. So after the erasure is committed, and outside its transaction,
the service does two things as `audit_writer` (`app/store.py`, `scrub_subject_keys`):

1. `VACUUM (FULL) aud.subject_key`: the table is written into a new file that holds only
   the rows in use; the old file is removed. (A plain `VACUUM` was tried first and is not
   enough: in a test it left the first 8 bytes of the key in the page.) Needs the MAINTAIN
   right on that one table.
2. `SELECT pg_switch_wal()` and `CHECKPOINT`: the WAL segment that holds the key is closed
   and, because `wal_recycle` is off, removed. Needs `pg_checkpoint` and the right to call
   `pg_switch_wal()`. With `wal_recycle` on the server would rename the old segment for
   later use and the bytes would stay until they are overwritten.

The log line `erasure_scrub` says how each step went: `table` is `clean`, `pending` (another
transaction could still see the old row, so the server kept it), `busy` (the table was in
use for more than 3 seconds), `not_permitted` or `failed`; `wal` is `clean`, `kept` (a right
or the setting is missing: the bytes stay until the server overwrites them), `failed` or
`skipped`. After `pending`, `busy` or `failed` the service tries again every 30 seconds, at
most 20 times; a start that finds a destroyed key tries once more. The erasure itself is
committed in any case, and the answer to the caller does not wait for a retry.

Tested in the L2 project (`test_m1_...` in `tests/test_l2.py`): before the erasure the key
is found in a file of the database folder and in a WAL segment; afterwards in no file of
the database folder and in no file of `pg_wal`. The same test fails when the MAINTAIN right
or the `pg_checkpoint` membership is taken away (both tried).

The limits:

- **"Unreadable" still rests on one of two things:** the payload master key is not known to
  the reader, or the files of the database server no longer hold the subject key. This
  service cleans the files the server uses. It cannot clean what was copied before.
- **A backup, a snapshot of the volume or a copy of the WAL taken before the erasure keeps
  the key.** None is configured in this platform. Whoever adds one has to say how long it is
  kept.
- **Blocks of a removed file are not overwritten.** The server unlinks the old table file
  and the old WAL segment; the file system may keep their blocks until it uses them again.
  They can no longer be read through the server or as files, only from the raw device.
- **An audit database that was first started before this change** did not run the new lines
  of `deploy/db/audit/01_roles_and_databases.sql` (first-start scripts run once). There the
  table step works after the migration, and the WAL step reports `kept`. To get it, run as
  superuser, once: `GRANT pg_checkpoint TO audit_writer;`
  `GRANT EXECUTE ON FUNCTION pg_catalog.pg_switch_wal() TO audit_writer;`
  `ALTER SYSTEM SET wal_recycle = off;` `SELECT pg_reload_conf();` - or start from an empty
  volume.
- **Keys destroyed before this change** are cleaned by the first start after it (table and,
  with the rights above, the WAL segments still present).

## Command line

```
docker compose exec audit-service-<cell> python -m app.cli verify [--from-seq N] [--to-seq N] [--deep]
docker compose exec audit-service-<cell> python -m app.cli head [--ask-anchor]
```

`verify` prints one JSON object per finding, then the summary line; the summary carries
`"result": "intact"` or `"broken"`. Exit code 0: no finding; 1: findings; 2: could not run.
`head` prints the newest position, its hash and the newest anchor; `--ask-anchor` adds the
last line `audit-anchor` keeps and whether the chain holds exactly that hash at that position.
The command line reads the same settings and key files as the service, signs in as
`audit_writer`, never writes, and also runs while the service is stopped
(`docker compose run --rm audit-service-<cell> python -m app.cli verify`).

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu` or `us`. | `<cell>` |
| `IFP_REGION` | text | The region: `EU` or `US`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `audit-service`. | `audit-service` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `AUDIT_DB_HOST` | text | Host name of this cell's audit database server. | `audit-db-<cell>` |
| `AUDIT_DB_PORT` | whole number, optional | Its port. Default 5432. | - |
| `AUDIT_DB_NAME` | text, optional | Name of the audit database. Default `audit`. | `audit` |
| `IFP_PW_AUDIT_OWNER` | secret text | Password of the role `audit_owner` (migrations only). | demo secret (tokens.md, section 7.1) |
| `IFP_PW_AUDIT_WRITER` | secret text | Password of the role `audit_writer` (everything else). | demo secret (tokens.md, section 7.1) |
| `ANCHOR_URL` | text | Address of this cell's `audit-anchor`. | `http://audit-anchor-<cell>:8000` |
| `AUDIT_ANCHOR_EVERY_EVENTS` | whole number, optional | An anchor after this many new events. Default 100. | `100` |
| `AUDIT_ANCHOR_EVERY_SECONDS` | whole number, optional | Or after this many seconds, if an event other than `anchor.written` waits. Default 60. | `60` |
| `AUDIT_MAX_PAYLOAD_BYTES` | whole number, optional | Largest single payload. Default 1048576. | - |
| `AUDIT_MAX_PAYLOADS_PER_EVENT` | whole number, optional | Default 16. | - |
| `AUDIT_MAX_FIELDS_BYTES` | whole number, optional | Largest `fields` object as canonical JSON. Default 8192. | - |
| `AUDIT_OPEN_GRACE_SECONDS` | whole number, optional | An opened event younger than this is not yet a finding of `verify`. Default 900. | - |
| `AUDIT_IDEMPOTENCY_SECONDS` | whole number, optional | How long a repeated `idempotency_key` returns the first answer. Default 120. | - |

## Build and test

Run from the repository root. Only Docker is needed.

**Unit tests** (the `test` stage of the Dockerfile; 136 cases, a store in memory and a
stand-in for `audit-anchor`):

```
docker build -f deploy/images/python-base/Dockerfile -t my-python-base .
docker build -f services/audit-service/Dockerfile --build-context ifp/python-base=docker-image://my-python-base --target test .
```

**L2 tests** (a throw-away Compose project with the platform's PostgreSQL image and its
first-start scripts, the real `volumes-init`, `keys-init` and `audit-anchor`, and two
instances of `audit-service` on one database; no host port, no bind mount, named volumes
only; about 10 minutes):

```
sh services/audit-service/checks/l2.sh
```

The script builds everything, runs the pytest cases in a test runner container (110 cases
against the real service, which runs with its 160 MiB and without swap), reads the memory
counters of both instances, then runs the cases that need a container to be stopped, killed
or restarted, then the slice check against this project, and removes everything it made.
Its header lists the parts and the settings (another project name, for two runs side by
side). By hand:

```
docker build -f deploy/images/python-base/Dockerfile -t b10-python-base .
docker compose -p b10-audit -f services/audit-service/compose.test.yaml up -d --build --wait
docker compose -p b10-audit -f services/audit-service/compose.test.yaml run --rm tests
docker compose -p b10-audit -f services/audit-service/compose.test.yaml --profile test down --volumes --rmi local
docker image rm b10-python-base
```

**Slice check** (`checks/stack.sh`, while the whole platform is up): a test client writes
`question.received` and reads its receipt, the anchor reader returns the chain's last hash,
`verify` reports "intact". Its header says what it does, what it writes into the trail, and
its settings. It needs the policy data of the image to register a wall scope of the cell;
with the placeholder `{"ifp": {}}` it prints FAIL for the first two checks and says why.

The cases and which test covers each: `TESTPLAN.md`.

## Choices

Where the contract left room, the reading that keeps the record or the barrier safe was taken.

Credentials and callers:

- **A bearer token on an event type that needs the assertion only is ignored**, not checked
  and not refused: a closed event must still be writable after its session token has expired.
- **`audit_ref` is set on refused session tokens and refused callers too**, not only on a
  refused assertion: `ifp_common.deps` writes `call.refused` for all of them.
- **The policy data of the image decides which wall scopes exist.** With the placeholder file
  of today every session token is refused with 401 `session_invalid`.
- **`generated/release.json` does not exist yet.** The own `release.loaded` event is written
  with empty fingerprints and the log line `release_file_missing`.

Events:

- **Closed events** may add only `build_id`, `operation` and `decision_id`; any other id that
  differs from the opened event is 422 `ids_conflict`.
- **Identifiers are content-free text**: letters, digits and `_.:/@+=,#-`, at most 200
  characters; the platform ids must have their prefix. Names of keys in `fields` are codes.
  A payload names at most 256 subjects. A request body larger than the payload limits allow
  is 413.
- **The same idempotency key with another body** returns the first response (the contract's
  words, taken literally). The memory of keys is per process; the platform runs one instance.
- **`ids.actor` of an event without a session token** is taken from `ids`, but a service can
  only name itself: `service:<other service>` is 422 `ids_conflict`. A person or a system as
  actor is accepted as before (the contract: "taken from ids").
  Three exceptions, because the contracts name the asking service as the actor (table
  `SERVICE_ACTORS` in `app/eventtypes.py`): `registry-api` writing `build.requested` for
  `service:first-builds` or `service:projection-builder`, and `session-service` writing
  `session.opened` / `session.refused` of a build-test session for `service:projection-builder`.
  Found by the full-stack start of branch 16: without them no standing build could be queued
  and no build-test session opened.
- **`ids.wall_scope` of an event without a session token** must be a wall scope the policy
  data registers for this cell; any other is 422 `validation_failed`. With the placeholder
  policy data of today no such event can name a wall scope.
- **A body that would take too much memory** is 413 `payload_too_large`, and a large body
  that finds the service busy with other large bodies is 503 `audit_unavailable` with
  `Retry-After` ("Memory" above). The contract gives limits per request only.
- **An envelope's record** is the first `query.closed` event of the session that carries its
  `envelope_id`. The same envelope twice in one answer is 422 `envelope_invalid`.
- **A payload about a person whose key was destroyed** is accepted and stored unreadable:
  the event is recorded, the text can never be read (contract case 28).

Receipts and release:

- **AUD-14** asks a receipt for "queries run, builds used, model calls, route, place in the
  chain". The receipt of the contract holds the place in the chain; the rest is in the
  `fields` of the `answer.filed` event and in the related events a steward can look up, and
  the released answer carries its envelopes.

Database:

- **Contract case 3 expects the message `ifp:append_only` for `audit_writer`.** The writer is
  refused earlier, by the missing right (SQLSTATE 42501). The trigger message is what the
  owner role gets. Both are tested.
- **DBA-10 says "the row is gone".** The contract says the key columns are set to NULL and the
  row stays (it carries who approved and when). The contract was followed.
- **No foreign keys** between the tables: an event and its payloads are written in one
  transaction, and the verify command reports a missing row.
- **The triggers do not stop the owner role from switching them off**, and this service holds
  the owner's password for the migrations. What protects the record against that is outside
  the database: the chain key and the anchor file.
- **The superuser cannot sign in over the network** (`deploy/db/audit/02_superuser_local_only.sql`).
- **The migrations take the advisory lock 78010, not 7801.** The contracts give 7801 for both
  the migrations and the chain. With one key an instance that started while others wrote
  without pause never found the lock free (the review measured 147 seconds). Every append
  still takes 7801.
- **`audit_writer` may rewrite `aud.subject_key`, end a WAL segment and ask for a
  checkpoint** (MAINTAIN on that table, `pg_checkpoint`, `pg_switch_wal()`): what the erasure
  needs, and nothing that reads, changes or deletes a row.

Anchoring and verify:

- **Order of an anchor round:** first ask `audit-anchor` for lines this trail has no row for
  and write those rows (repair), then hand over the newest hash, then write the row and
  `anchor.written` in one transaction. A crash between the two leaves a line without a row;
  the next round or the next start writes the row (log line `anchor_repaired`).
- **A line of `audit-anchor` without a row in `aud.anchor`** is compared with the event at
  its position whatever its age: another hash there is `anchor_mismatch`. The same hash and
  younger than 30 seconds: an anchor in flight, no finding; older: `anchor_missing`. A line
  beyond the newest event is `anchor_mismatch` (events that were anchored and then removed)
  unless it is younger than 5 seconds: an anchor written after the check fixed its view.
- **A line is compared whole** (position, hash, time stamp) with the `ack` the row keeps, and
  the lines must come in rising order, each position once: `anchor_mismatch` with
  `"between": "anchor_log_lines"` and `"differs": "order"` or `"repeated"`.
- **`anchor_lag`** is reported when an event waits for its anchor longer than the period plus
  30 seconds, or more than twice the event count plus 10 events are waiting and the oldest
  of them has waited more than 30 seconds, or `audit-anchor` cannot be asked (exit code 1,
  not 2: the rest of the check ran). A burst of events alone is not a lag.
- **Events after the newest anchor** can be removed from the database without a finding
  until the next anchor is written (at most the anchor period): nothing outside the database
  knows them yet. Inherent in anchoring at intervals.
- **A destroyed key must be backed by its event.** For every payload share verify looks at
  the key row of the subject (also without `--deep`): no row is `payload_missing` with
  `"missing": "subject_key"`; a destroyed key without an `erasure.done` event that names the
  same subject and approval is `payload_mismatch` with `"differs": "erasure_without_event"`;
  an `erasure.done` event whose key is still there, or was destroyed by another approval, is
  `payload_mismatch` with `"differs": "erasure_event_without_destroyed_key"`; an empty share
  under a key that is still there is `"differs": "empty_share_of_a_kept_key"`.
- **More keys than the contract shows:** the summary has `"result"`; findings carry
  `between`, `missing_in`, `missing`, `differs`, `events_behind`, `age_seconds`; `head` has
  the flag `--ask-anchor`. `next_cursor` of the search is a position as text.
- **A broken tail at start** does not stop the service (the contract); `/readyz` then answers
  503 with `chain_tail: false` until the next start finds it intact.

The slice check:

- **"Reads its receipt".** The contract gives a receipt for a filed answer, not for a
  question. The test client therefore files a refusal for its question (an answer without a
  model call and without an envelope) and reads the receipt of that.
- **It writes real events** into the trail it is run against; nothing can remove them.

## Not built here

AUD-15, AUD-16, AUD-17, AUD-22 and DBA-11 to DBA-14 need the whole platform (other services,
the network layout, `docker compose down` and up); they are not covered by this folder.
