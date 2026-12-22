# audit-anchor

The image `ifp/audit-anchor`: the anchor keeper and anchor reader of one cell
(`audit-anchor-<cell>`). It keeps chain hashes of the audit trail where `audit-service` cannot
rewrite them. Contract: `docs/contracts/api/audit-service.md`, section 9.

## What it does

- `POST /v1/anchors` takes one line `{seq, hash, anchored_at}` from `audit-service`, appends
  `<seq> <64 hex> <timestamp>` to `ANCHOR_FILE`, flushes it to disk and only then answers
  201 with the line as `ack`.
- The same `seq` with the same `hash` again: 200 with the same `ack`, nothing appended.
  A `seq` that is not greater than the last line: 409 `anchor_out_of_order`. The same `seq`
  with another `hash`: 409 `anchor_conflict`. Anything else that is not exactly the three
  fields in their form: 422 `validation_failed`.
- `GET /v1/anchors?from_seq=<n>&limit=<n>` returns the lines from a position on (limit 1 to
  1000, default 100) and `next_cursor` (a position as text, or null).
- `GET /healthz`; `GET /readyz` with the check `anchor_file` (the file can be appended to).

Rules it keeps:

- The only caller is `audit-service` (service assertion, audience `audit-anchor`). The caller
  is checked before the body is read.
- The file is opened in append mode only. Nothing in this image truncates, rewrites or
  deletes it (`tests/test_anchor.py` reads the source for that).
- The file is read again for every request: the answer is what the file holds, also after
  it was changed behind the service's back. A line that does not have the form above (a torn
  write, a changed line) is never returned and never counts as the last line.
- It writes no audit event, has no database and holds no private key (public keys only). A
  hash or a body is never logged.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on
SIGTERM). Runs as user 10001 with a read-only root file system; the volume
`<cell>-audit-anchor` is mounted at `/anchor`. Network: `<cell>-anchor` only.

It is built like every other in-house service: the common base image, FastAPI through
`ifp_common.app.create_app`, settings through `ifp_common.settings`.

## Memory: 64 MiB is enough for the common base (measured)

The stub of this service spoke HTTP over a plain socket because the limit was 32 MiB and the
health check was a second Python. The limit is 64 MiB now and the health check is the bash
probe of the contract. Measured for the real service on one machine (Docker Desktop on
Windows, cgroup v2), started with `docker run --memory 64m --memory-swap 64m` (no swap) and
the hardening of the platform, read from `memory.peak` and `memory.events` of the container.
Three runs; the figure is the highest of the three:

| What ran inside the 64 MiB | Peak | Killed for lack of memory |
|---|---|---|
| the service alone, after its first probe | 42.1 MiB (38.6 MiB in use) | no |
| + the contract's bash probe, 13 to 14 times in 20 seconds | 42.5 MiB | no |
| + load: 3,000 appends and 480 listings of up to 1,000 lines, probe going on | 43.3 MiB | no |
| + a `docker exec` of a small Python (`python -c pass`) every second | 48.1 MiB | no |
| + a `docker exec` of a Python that reads the whole anchor file, every second | 54.8 MiB | no |
| a `docker exec` that loads the whole service a second time (`python -c "import app.main"`) | - | **yes**, in each run: the container ended with code 137 |

Every probe, every request and every `docker exec` of the first five rows succeeded. In the
L2 project of `services/audit-service/` the same image ran at 64 MiB without swap with a
probe every 5 seconds through the test run: peak 42.6 MiB, never killed.

So: the service, its health check, its load and one small `docker exec` fit with about
9 MiB to spare. A second Python that loads FastAPI does not fit; nothing in the platform
starts one here (the command line of the audit trail runs in `audit-service`). If the
container is killed, `restart: unless-stopped` starts it again and the file is unchanged:
a line is on disk before it is acknowledged.

The memory does not grow with the file: it is read piece by piece. With an anchor file of
one million lines (93 MB; about 1.9 years at one anchor a minute), same limit, one run:

| What | Measured |
|---|---|
| start (the file is read once, to log how many lines it holds) | the probe passed at its fourth try, tries about 1.5 seconds apart; peak 44.1 MiB |
| peak after the listings and the append below | 44.5 MiB, not killed |
| an append | 0.01 s (the end of the file is read, not the file) |
| a listing after the last line (the usual question of `audit-service`) | answered from the end of the file |
| the whole file in pages of 1,000 (what `verify` asks) | 1,001 pages in 7.9 s: each page goes on where the page before stopped |
| a listing from a position near the end that no page stopped at | 3.4 to 3.9 s: the file is read from its start |

The last row is the limit of this build: `audit-service` waits 5 seconds for an answer, so
beyond roughly 1.3 million lines (an estimate from the figure above, not measured) such a
listing would time out. That listing is asked by `head --ask-anchor` and by the repair
after a crash.

Not measured: another host, and a file larger than one million lines.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu` or `us`. | `<cell>` |
| `IFP_REGION` | text | The region: `EU` or `US`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `audit-anchor`. | `audit-anchor` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `ANCHOR_FILE` | text, optional | The file anchor lines are appended to. Default `/anchor/anchor.log`. | `/anchor/anchor.log` |

A missing or wrong setting stops the start with a plain message.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that). By hand, with a base image under a name of your own:

```
docker build -f deploy/images/python-base/Dockerfile -t my-python-base .
docker build -f services/audit-anchor/Dockerfile --build-context ifp/python-base=docker-image://my-python-base --target test .
docker build -f services/audit-anchor/Dockerfile --build-context ifp/python-base=docker-image://my-python-base -t ifp/audit-anchor .
```

The second command runs the unit tests of `tests/` while it builds (55 cases). The cases are
listed in `TESTPLAN.md`. The service is also part of the L2 project of `audit-service`
(`services/audit-service/checks/l2.sh`): there `audit-service` anchors into it, the file is
changed and cut behind its back, and it is stopped and started again.

## Choices

- **Common base, not the plain socket of the stub.** Decided with the figures above.
- **The answer is always what the file holds.** Nothing is cached between requests, so a
  changed or cut file shows at once in `GET /v1/anchors`, and `verify` of `audit-service`
  reports it.
- **A line that is not a line is skipped, not repaired.** After a torn last line the next
  append starts on a line of its own.
- **`next_cursor` is a position as text**, the `from_seq` of the next page.
- **Where a page stopped is remembered** (in memory, 256 places), so that the next page
  need not read the file from its start. A place is used only when the file still holds
  that very line there; otherwise the file is read from its start. A reader who starts at
  the first line and follows `next_cursor` gets what one pass over the file gives.
- **A write that fails** (disk full, volume gone) answers 503 `anchor_unavailable`; the
  contract names no code for it. `audit-service` treats every answer it does not know as
  "not anchored" and tries again.
