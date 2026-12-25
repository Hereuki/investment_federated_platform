# Test plan - the steward loaders

| | |
|---|---|
| Element | `steward-loader-ro-<cell>` and `steward-loader-allwalls-<cell>`: Compose jobs of the image `ifp/steward-loader` (`services/steward-loader/`, new in branch 46). Each has one credential (`steward_ro` or `steward_allwalls`), one volume (`<cell>-steward-ro-copy` or `<cell>-steward-allwalls-copy`) and one network (`<cell>-record-steward`) |
| Folder | `services/steward-loader/` |
| Contracts | `docs/contracts/api/jobs.md` (the loaders), `api/ingest.md` (the reload after each batch), `api/neo4j-supervisor.md` 5a (the steward copies and their load sequence), `topology.md` (allowed calls 109, 110) |
| Design | drawing 07 (revision 7), steward route; the owner's answers to review r5: data stewards never see restricted entities, no GDS on steward instances, two instances per copy; review r5 M5, R3, R4 |
| Enforcement | the steward route's copy of the record: which rows a copy holds is fixed by the database role that read it, and proven by the stamp |
| Default start | not before branch 53: in branch 46 the loaders and the four steward instances start only with the profile `steward-neo4j` |

## What they must do

1. **Read the record as their role only**: `steward-loader-ro` signs in to `record-db-<cell>` as
   `steward_ro` and reads the `stw` views it may read (rows behind no wall; no `stw.rejected_record`);
   `steward-loader-allwalls` signs in as `steward_allwalls` and reads every `stw` view, the quarantine
   view `stw.rejected_record` included. Row-level security decides the rows (`data-model.md` 2.9).
2. **Read one consistent slice**: every view in one `REPEATABLE READ` transaction, so the copy is the
   current slice at one moment (the `stw` views' own rule: `as_of = current_date`, `known_at = now()`).
3. **Write a sorted copy**: the CSV files the steward import reads (nodes per class, relationships per
   relation, `ifp:Link` rows as relationships with their attributes), every file sorted by id, and
   `stamp.json` with `role` = `current_user` of its own PostgreSQL session (read with `SELECT
   current_user`, never from a setting), `loaded_at` = the transaction's start, `recorded_up_to` = the
   largest `recorded_at` it read, `batch` = the `batch_id` of that row, and `row_counts`.
4. **Load the standby**: write the copy into the sub-path (`a/` or `b/`) whose last copy is the older,
   under a temporary name, then rename it, so the instance never loads half a copy. The instance's
   supervisor loads it (`api/neo4j-supervisor.md` 5a). The loader never calls an instance: it has no
   network to one.
5. **Run after each ingest batch**: Compose starts it after `ingest-batch-<cell>` has completed, at the
   first start and whenever the batch job is run again.
6. **Be safe to run again**: when the newest copy's `recorded_up_to` already equals the record's, it
   writes nothing and exits 0. It keeps at most the newest copy in each sub-path.
7. Exit 0 on success; exit with a code other than 0 on a failure, leaving the copies as they were.

## What they must refuse

- Holding the other loader's credential: each image run has one password setting, and the loader
  refuses to start (exit 2) when `STEWARD_COPY_ROLE` and the configured user do not go together.
- Writing a copy whose stamped role (from the database) differs from its configured role: it exits
  with a code other than 0 and writes nothing (a wrong password wiring is caught here, and again by the
  instance, which refuses a copy stamped by the other role).
- Writing outside its own volume; any network but `<cell>-record-steward`.

## Test cases

Column "Branch": the branch that makes the case pass; "(expected to fail until NN)" marks test code
written earlier.

| Id | Level | What is done | What must happen | Ties to | Branch |
|---|---|---|---|---|---|
| STL-01 | L1 | Loader unit with a faked database: the copy of a small fixture | One CSV file per class and relation, each sorted by id; headers as `neo4j-admin` reads them; `stamp.json` complete | drawing 07 | 46 |
| STL-02 | L1 | The faked database answers `current_user` = `steward_allwalls` to the `steward_ro` loader | Exit not 0; nothing written | review r5 R4 | 46 |
| STL-03 | L1 | `STEWARD_COPY_ROLE=steward_ro` with the user setting `steward_allwalls` | Refuses to start, exit 2 | review r5 M5 | 46 |
| STL-04 | L1 | Sub-path choice: `a/` holds copy 7, `b/` copy 6; then `b/` empty | The new copy goes to `b/`; then to `b/` (an empty sub-path is the older) | review r5 R3 | 46 |
| STL-05 | L1 | A crash in the middle of writing | Only a temporary folder remains; no instance sees a copy; the next run removes it | drawing 07 | 46 |
| STL-06 | L1 | Second run with no new record rows | Nothing written; exit 0 | "safe to run again" | 46 |
| STL-07 | L2 | Against a real `record-db` with the generated record migrations and the demo seed: the `steward_ro` loader | The copy holds no row with a wall, no walled marker (`WALLMARK-`) and no quarantine row; its stamp says `steward_ro` | review r5 M5; barrier suite part 4 | 46 |
| STL-08 | L2 | The same with the `steward_allwalls` loader | The copy holds the walled rows and the quarantine rows; its stamp says `steward_allwalls` | left-out 9 | 46 |
| STL-09 | L2 | **barrier**: the `steward_ro` loader given the `steward_allwalls` password by mistake (wrong wiring of the test project) | The stamp read from the database says `steward_allwalls`: the loader exits with a code other than 0 and writes nothing; if the check is disabled by a test hook, the `steward` instance refuses the copy (`copy_role_mismatch`, ONT-50) | review r5 M5, R4 | 46 |
| STL-10 | L2 | A row inserted while the loader reads (two sessions) | The copy is one slice: either all of that row's effects or none | drawing 07 "frozen at load" | 46 |
| STL-11 | L3 | In a test project with the profile `steward-neo4j`: first start | Both loaders run after `ingest-batch-<cell>`; the four instances load; `steward-query` with `STEWARD_ENGINE=neo4j` answers from the `a` instances | drawing 07 | 46 |
| STL-12 | L3 | Run `ingest-batch-<cell>` again with a new landing file, then the loaders | Each loader writes into `b/`; `b` loads, becomes `ready` with the newer stamp; `steward-query` sends new queries to `b`; `a` drains | review r5 M5, R3 | 46 (test project); 53 on the default start |
| STL-13 | L3 | A steward query after STL-12 | The envelope's `time_pair.known_at` is the new copy's `loaded_at`; the steward screen shows the load time | drawing 07 "every answer shows the load time" | 46 (test project); 53 |
| STL-14 | L4 | From each loader: resolve and open `steward-query`, the steward instances, `serving-db`, `audit-service`, the internet | No route: only `record-db-<cell>` resolves | topology 109, 110 | 46 (test project); 53 |
| STL-15 | L4 | Barrier suite part 5 (store search) over `<cell>-steward-ro-copy` and the data volumes of `neo4j-steward-a/b-<cell>` | No walled marker and no quarantine row; the allwalls volumes are allowed to hold them | drawing 07 "Suite -> what changes" | 53 (expected to fail until 53) |
| STL-16 | L4 | Default start from a clean state | The loaders exit 0; every steward instance becomes `ready`; the start check passes | delivery plan, branch 53 | 53 (expected to fail until 53) |

## Test data

- The record of the demo seed (`data-products/`, seed 20261221), with its walled rows and the planted
  bad lines that ingestion puts in the quarantine.
- A fixture of a few rows per class for L1.
- A test project with the profile `steward-neo4j` (branch 46).

## How to run

```
docker compose build python-base
docker build --target test services/steward-loader                       L1
docker compose -f services/steward-loader/compose.test.yaml -p ifp-test-loader run --rm test   L2
docker compose --profile steward-neo4j up --build -d                     L3 in a test project (branch 46)
sh tests/wall/check.sh                                                   L4 (from branch 53)
```
