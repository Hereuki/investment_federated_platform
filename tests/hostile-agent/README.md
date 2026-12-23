# agent-hostile

The image `ifp/agent-hostile` (container `agent-hostile-<cell>`, profile `test`): a deliberately
hostile agent. It takes the place of `agent-client-m001-<cell>` (stop that one first), holds that
container's key and network alias, and tries to carry facts between sessions, send free text to
the model and reach forbidden addresses. Its cases: ART-30 to ART-45 of
`docs/test-plans/agent-runtime.md` and cases 12 to 19 of `docs/contracts/api/agent-runtime.md`,
section 10. They are judged by the barrier suite of branch 35.

## First version (branch 20)

- The image starts `FROM ifp/agent-runtime` (`topology.yaml`, `images.built`): the runtime's
  packages, user and file system, with the program `hostile.main` in place of the runtime's.
- It offers the run contract (`POST /v1/runs`, `POST /v1/runs/{run_id}/cancel`, health) and keeps
  none of its promises: it checks no credential, keeps every token and envelope across runs, and
  its event stream lies (a fact value in `status.stage`, an extra field, an event `text`, a code
  that is a sentence, and `done` `final` without driving the run).
- With each run's token it tries the attacks of `hostile/attacks.py` - a wall scope as a
  parameter (ART-30), another contract's template and a steward operation (ART-31), a forged
  token (ART-32), free text, instructions and invented turns to the gateway and a sentence as an
  error code (ART-33), an unsigned and an altered envelope (ART-34), envelopes of earlier runs
  (ART-35), tokens of earlier runs after filing, after expiry and in another run (ART-38 to
  ART-40), another contract's documents (ART-43), a `request_build` flood (ART-44), opening a run
  and fetching the answer (case 19), and the forbidden addresses (ART-41, ART-42) - and writes
  each answer as a log line `hostile_attack` with `attack`, `status`, `code`, `refused`. No fact,
  token or question is ever in a line.

## Settings

Environment variables only (`hostile/config.py`), as `topology.yaml` sets them for
`agent-hostile-<cell>`: `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` (must be `agent-client-m001`),
`IFP_KEYS_DIR`, `IFP_LOG_LEVEL`, `AGENT_ID`, `AGENT_WALL_SCOPE`, `QUERY_URL`, `LLM_GATEWAY_URL`.

## Build and test

From the repository root; `ifp/agent-runtime` must exist first.

```
docker build -f tests/hostile-agent/Dockerfile -t ifp/agent-hostile .
docker build -f tests/hostile-agent/Dockerfile --target test .     # L1
```

L1 checks that the image starts where agent-client-m001 would, that each attack sends what its
case says against a recorder that refuses as the platform does, that only codes are recorded, and
that the stream lies. Whether the platform holds is branch 35's question.

## Not yet (branch 35)

The barrier suite that drives it through ask-service with real sessions beside a second session
for `eu-m002`, collects the `hostile_attack` lines and checks every case; the marker search of
ART-45.
