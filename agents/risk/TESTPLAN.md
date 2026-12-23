# Test plan: agent-risk

Full plan: `docs/test-plans/agent-risk.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`.

## L1 - `docker build -f agents/risk/Dockerfile --target test .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, the files read-only to the runtime user, the team layer loads | `tests/test_image.py` |
| ARK-01 (the image's part) | `tests/test_risk.py::test_ark01_*`: every operation has a compiled template with the identity check; the compiled contract is the source contract; only `holding_totals` is a total |
| ARK-01 (in full) | `docker build --target test -f compiler/Dockerfile .` |
| ARK-02 (the image's part) | `tests/test_risk.py::test_ark02_*`: every operation has a publish test with an expectation; the slice test expects the demo world's answer; guided routing of every routing question, in eu/us and m001/m002, gives exactly the operation and parameters its test expects |
| ARK-02 (in full) | `docker build -f tests/semantics/Dockerfile --target test .` |
| ARK-13 (the spec side) | `tests/test_risk.py::test_ark13_the_spec_side_chain_depths_within_the_platform_cap`; the row cap is the builder's (BLD-13) |

## L3

| Case | Where |
|---|---|
| ARK-03, the answer of record | `sh agents/_runtime/checks/l3.sh` step 3, and `sh agents/_runtime/checks/slice_check.sh` on the running platform: the 8 facts of `factor_exposure_changes`, largest change first, as `risk-slice` expects them (`docs/contracts/demo-world.md`, section 8); the answer's values equal the envelope's |
| ARK-03, the filed answer and its receipt | branch 21 (`test_ark03_*`, expected to fail) |

## Later (written, expected to fail)

ARK-04 to ARK-11 and ARK-14: branch 25 and the barrier suite (35); ARK-12: branch 28
(`tests/test_risk.py`).
