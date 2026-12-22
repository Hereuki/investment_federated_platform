# ifp/ontop

Ontop `5.5.0` (the virtual knowledge graph engine) with three additions:

1. The PostgreSQL JDBC driver `42.7.15`, checked against a pinned SHA-256, at `/opt/ontop/jdbc/`.
2. Python 3.13.18 (python-build-standalone, pinned SHA-256) with the packages of
   `libs/ifp_common/requirements.txt` and `ifp_common`; pip is removed after the install.
3. The supervisor at `/opt/ifp/supervisor/` (source `services/ontop-supervisor/supervisor/`),
   `generated/ontop/` at `/opt/ifp/generated/ontop/`, and `generated/policy/data.json` at
   `/app/generated/policy/data.json` (the registered wall scopes every session token is
   checked against).

Contract: `docs/contracts/api/ontop-supervisor.md`. Tests: `TESTPLAN.md`.

## What the supervisor does (slot mode)

- Reads `public/keys.json` at start (waits until it exists), then listens on port 8000
  (`python -m supervisor`, served by `ifp_common.serve`).
- Watches `SLOT_DIR/assignment.json` every `SLOT_POLL_SECONDS`; acts on a higher `generation`
  only; validates it (section 5). On a valid assignment it stops the old child, writes
  `/tmp/ontop/<generation>/` (`mapping.obda` with `__BUILD_SCHEMA__` replaced, `ontology.ttl`,
  `ontop.properties` with `jdbc.pool.initialSize=1`, `jdbc.pool.maxSize=ONTOP_POOL_MAX`,
  `ontop.query.defaultTimeout`; mode 0600), starts
  `/opt/ontop/ontop endpoint ... --port=8080 --lazy --disable-portal-page` with
  `ONTOP_JAVA_ARGS="-Xmx<JAVA_HEAP_MB>m -Dserver.address=127.0.0.1"`, and runs the identity probe.
  Only a passed probe makes the slot `ready`. The probe is repeated every `ONTOP_PROBE_SECONDS`.
  A failed or exited child is restarted after 1 s, doubling to 30 s.
- `POST /v1/sparql`: admission checks 1 to 7 and 11 in the contract's order (assertion with
  audience `IFP_SERVICE`, allowed caller, session token with audience `ontop-slot`, `build_test`
  only from `projection-builder`, state `ready`, projection / wall scope / region of the token
  equal the assignment's, body `build_id` equals the assignment's, body shape). Only `SELECT`
  and `ASK` reach Ontop; others are 422 `sparql_rejected`. The answer is passed back unchanged
  with `X-IFP-Slot-Generation`.
- `GET /v1/status` (assertion only), `GET /healthz`, `GET /readyz` with the checks
  `assignment` and `endpoint` in every mode. Docker's probe is the bash one-liner of
  `topology.yaml` (`healthchecks.ontop`); the image holds no health check script.
- On SIGTERM: the server stops, the Java child is stopped (SIGTERM, SIGKILL after 10 s), exit
  code 0.

Logs never hold a query text, a token or the password; Ontop's own log level is `warn`.

## Not built in the demo branch

- Steward modes (`steward`, `steward-allwalls`): no child is started; the state stays `idle`
  (`/readyz` 200, both checks true); `POST /v1/sparql` checks the assertion and the caller and
  then answers 501 `not_implemented`. `RECORD_DB_HOST`, `RECORD_DB_PORT`, `RECORD_DB_NAME` and
  the passwords are not read; only the pairing of `ONTOP_MODE` and `RECORD_DB_USER` is enforced.
- Admission checks 8 to 10 (steward sessions) and the lenses.
- `docs/accepted-risks/ontop.md` and the image scan of section 10.1.
- While a child starts (up to `ONTOP_START_TIMEOUT_SECONDS`), a newer assignment is acted on
  only after that start ends.

## Build and test

From the repository root; only Docker is needed.

```
docker build -f deploy/images/ontop/Dockerfile -t ifp/ontop .
docker build -f deploy/images/ontop/Dockerfile --target test .
docker compose -f services/ontop-supervisor/compose.test.yaml -p do-ontop run --build --rm tests
docker compose -f services/ontop-supervisor/compose.test.yaml -p do-ontop down -v --rmi local
```

The stages `itest-slot`, `itest-runner` and `itest-db` exist for the Compose test only; the
default target is `runtime`.
