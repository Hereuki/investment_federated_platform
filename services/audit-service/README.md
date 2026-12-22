# audit-service

**Skeleton: stub.** This folder holds the image `ifp/audit-service`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `audit-service-<cell>`: The single writer of the audit trail: chains events by keyed hash, stores prompts and answers encrypted per person, hands each anchor to audit-anchor, serves receipts and (to their owner) stored answers.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key, chain.key, content-hash.key, payload-master.key) and public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/audit-service.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `audit-service`. | `audit-service` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `AUDIT_DB_HOST` | text | Host name of this cell's audit database server. | `audit-db-<cell>` |
| `AUDIT_DB_NAME` | text | Name of the audit database. | `audit` |
| `IFP_PW_AUDIT_OWNER` | secret text | Password of the database role audit_owner (applies the migrations). | demo secret (tokens.md, section 7.1) |
| `IFP_PW_AUDIT_WRITER` | secret text | Password of the database role audit_writer (appends events and payloads). | demo secret (tokens.md, section 7.1) |
| `ANCHOR_URL` | text | Address of this cell's audit-anchor. | `http://audit-anchor-<cell>:8000` |
| `AUDIT_ANCHOR_EVERY_EVENTS` | whole number | An anchor is handed over after this many events. | `100` |
| `AUDIT_ANCHOR_EVERY_SECONDS` | whole number | An anchor is handed over at least this often, in seconds. | `60` |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message.
- `GET /healthz` answers 200 `{"status": "ok", "service": ..., "cell": ...}`.
- `GET /readyz` answers 200 `{"status": "ready", "checks": {}}`.
- Every other path answers 501 with the standard error body, code `not_implemented`.
- It returns the header `X-IFP-Request-Id` and writes JSON log lines.
- It needs no network and no key file to become healthy.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/audit-service/Dockerfile -t ifp/audit-service .
docker build -f services/audit-service/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The audit event API, the hash chain, encrypted payloads, anchors, receipts, migrations of database `audit`.
