# Test plan: agent-trading

Full plan: `docs/test-plans/agent-trading.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`; the L3 and L4 scripts in `agents/_runtime/checks/teams/README.md`.

## L1 - `docker build -f agents/trading/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, no `team/`, read-only files, the layer loads on REST and is refused on MCP | `tests/test_image.py` |
| ATR-01 (the image's part) | `tests/test_trading.py::test_atr01_*`: compiled templates with the identity check; the compiled contract is the source contract (with `series_at` and `latest_value`); no mandate property but its name |
| ATR-01, ATR-02 (in full) | `docker build --target test -f compiler/Dockerfile .`; `docker build -f tests/semantics/Dockerfile --target test .` |
| ATR-02 (the image's part) | `test_atr02_*`: every operation has a publish test; guided routing of every routing question in eu/us (the two platform-operation entries included); every entry is for m001 |
| the data of ATR-03, ATR-11 | `test_atr03_*`, `test_atr11_*` |

## L3 - `sh agents/_runtime/checks/teams/l3.sh` (project `ifp-t25`)

| Case | Step |
|---|---|
| the image test | 0: `ifp/agent-trading` = `ifp/agent-runtime` + exactly the six files of section 3 |
| a run through the real container | 3: `tom.trader` in eu-m001, "What is the M-EU-001 position in Northwind Energy SE?", three times in a row: final, one envelope verified, the planted holding of `trading-q1` |
| container hardening, logs, stop | 4 to 6 |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

| Case | Where |
|---|---|
| ATR-03 | step 3, suite eu-m001 (`tom.trader`): every test question answered, filed, verified with the test form's facts; `series_at` of `trading-q2b` answers since branch 26; `latest_value` of `trading-q3` answers since branch 30 (to verify at integration) |
| ATR-11 | step 3: `trading-q2` cites the venue `VEN-XSTA` from reference data |

## Later (written, expected to fail)

ATR-04 to ATR-08: built in branches 26 and 30; L4 on the platform in
`services/tick-ingest/checks/stack_check.sh` (steps 3 to 7; they pass on the full stack, integration of phase D; ATR-05's "price from series_at" half is an expected failure on the stub route, see `services/tick-ingest/TESTPLAN.md`). The
placeholders in `tests/test_trading.py` stay marked (strict xfail "L4 only (integration)"): they cannot
run inside the image build. ATR-13: the build's tick slice, projection-builder's L2. ATR-12: branch 29; ATR-09, ATR-10: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37; left to branch 36 and not built there), either route: **pass** (tom.trader is not offered eu-m002; in eu-m002 the Trading agent is not proposed to rob.risk and, asked by name, refused `policy_denied`; no demo trader lacks M-EU-001 or holds M-EU-002 only, so the rule is shown on the mandate the person lacks).
The US cell's suite: branch 36 (EU-only scope).

## Measured (branch 25)

See the bottom of `agents/_runtime/checks/teams/README.md`.

Branch 39: ATR-05 with "Build one": the routing entry `trading-q3-fixed` (`time: fixed`) plans the latest-price question in a view for an earlier date to `series_at` (the close of that date). L1 `test_atr05_the_latest_price_question_in_a_view_for_an_earlier_date_reads_the_close` and `test_atr02_*` (time-aware): pass (L1, branch 39: 27 passed, 2 skipped, 7 xfailed; 103 s). On the stack: `services/tick-ingest/checks/stack_check.sh` with `ONLY_ATR05_BUILD=1`, now a check (it was an expected failure): run by the gate.
