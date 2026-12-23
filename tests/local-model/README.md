# tests/local-model

The checks of the local model, `local-llm-<cell>` (branch 28 `feat/access-local-model`). The
container is a third-party image used as it is (`ghcr.io/ggml-org/llama.cpp:server`, pinned by
digest in `docs/contracts/topology.yaml`); there is no image of our own to build for it. Its
settings - the model file, tool calling, thinking off, memory, network - are in the topology and
the rendered Compose files.

| File | What |
|---|---|
| `compose.yaml` | the L3 project `ifp-t28-local-model`: the real server with the real file (the platform's model volume, external, read-only), a check runner on its network, one on another network |
| `Dockerfile` | the check runner: the gateway image plus the Risk test questions and templates; target `test` runs the L1 tests of the grading rules |
| `llc_check.py` | the L3 phases (LLC-01 to LLC-06, LLC-10): requests built with the gateway's own code (`app.llama`) |
| `checks/l3.sh` | builds, starts, runs every phase, samples the memory, removes the project |
| `checks/stack_check.sh`, `checks/stack_llc.py` | the L4 cases on the running platform, with either route (the merge gate runs both) |
| `tests/` | L1 of the runner |

Cases, levels and how the figures are measured: `TESTPLAN.md`.
