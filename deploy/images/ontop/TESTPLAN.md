# Test plan: ifp/ontop

Case numbers are those of `docs/contracts/api/ontop-supervisor.md`, section 9.

## Unit tests (no Java)

`services/ontop-supervisor/tests/test_supervisor.py` (standard library `unittest`), run while
the stage `test` is built. The Ontop child is replaced by a small HTTP server on a loopback port.

```
docker build -f deploy/images/ontop/Dockerfile --target test .
```

| Test | Cases |
|---|---|
| `test_01_...` | 1: no assignment file: idle, `/readyz` 200 with both checks, query 503 `slot_idle` |
| `test_02_03_...` | 2, 3, 27: assignment -> child started, probe passed, `ready`; status needs the assertion and holds no password; happy path 200 with `X-IFP-Slot-Generation` |
| `test_04_05_...` | 4, 5: no assertion, assertion for slot 04, `agent-risk-m001`, `steward-query` |
| `test_06_...` | 6: no session, bad signature, audience without `ontop-slot` |
| `test_07_09_10_...` | 7, 9, 10, 20: other wall scope, other projection, `build_test` from `query-api`, agent session from `projection-builder`, other `build_id`, empty query, CONSTRUCT / INSERT DATA / DESCRIBE -> 422 `sparql_rejected`; none reaches the child |
| `test_11_12_...` | 11, 12, 15: re-pointing to another scope, lower generation ignored, idle generation |
| `test_13_...` | 13: other host, other slot number, other region, unknown mapping |
| `test_16_...` | 16: probe answers false -> `failed`, `identity_probe_failed` |
| `SettingsTest` | 26 and the slot-mode settings |

## Integration test (real Ontop 5.5.0): the slice check ONT-10

`services/ontop-supervisor/compose.test.yaml`: volumes-init, keys-init, a PostgreSQL with two
hand-made fixture builds (`itest/fixture/builds.sql`), the slot `ontop-slot-03-eu` hardened as
in the stack (read-only root, `/tmp` tmpfs, no capabilities, 1024 MiB), and a runner
(`itest/run_itest.py`). The mapping is hand-made in the format of generated-layout.md 7.3
(`itest/fixture/mapping.obda`), baked as `generated/ontop/fixture-risk/` in the stage `itest-slot`.

```
docker compose -f services/ontop-supervisor/compose.test.yaml -p do-ontop run --build --rm tests
docker compose -f services/ontop-supervisor/compose.test.yaml -p do-ontop down -v --rmi local
```

The runner checks, in order: idle slot (cases 1); assignment written as the builder writes it ->
`ready` (2); the real template `agents/risk/templates/factor_exposure_changes.rq`, compiled by
hand as generated-layout.md 7.5 says, returns exactly the rows a SQL query on the build computes,
in the same order (ONT-10); the barriers of cases 4 to 7, 10 and 20 on the real slot; port 8080
refused from another container (19); a build whose identity row names another wall scope ->
`failed` / `identity_probe_failed`, `/readyz` 503 (16); re-pointing back -> `ready` and served
(11); idle assignment (12). Result of the last run: 21 checks passed, exit code 0.

Measured once on one machine: an idle slot uses 49 MiB; a ready slot with Ontop 286 MiB; the
slice query took 0.5 s after start; `docker stop` with a running child ended in 1.3 s with
exit code 0.

## Not tested

- Steward modes beyond their settings (not built in the demo branch).
- Cases 8, 14, 17, 18, 21 to 25, 28 of the contract; the arm64 image.
