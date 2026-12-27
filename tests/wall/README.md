# wall-tests

The barrier suite (delivery plan, branch 35): the image `ifp/wall-tests`, the job
`wall-tests-<cell>` of profile `test`, and the script `check.sh` that runs the whole suite on the
running platform. Cases, expectations and measured runs: `TESTPLAN.md`.

## Two ways to run it

The acceptance command of branch 35 (accepted by the owner) is the whole suite, `sh tests/wall/check.sh`,
driven from the host: no check container mounts the Docker socket, so the parts that need Docker's view
run from the host. `docker compose --profile test run --rm wall-tests-<cell>` is its part 1.

**The job alone** (the unregistered caller, `docs/contracts/topology.md`: "every call it makes must
be refused"):

```
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests-eu
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests-us
```

It sits on `<cell>-control` and `<cell>-front` with the identity `wall-tests`, which no allow-list
holds, and checks: every route of every service on those networks refuses it with the codes of
`tokens.md` 1.2 and the standard error body (W1); every check of `tokens.md` 1.2 on each service
(W2); `opa` refuses every write (W3); from its two networks no name of a service it shares no
network with resolves, while its standing peers do (W4). Exit code 0 when everything holds.

**The whole suite** (needs Docker and a POSIX shell; everything else runs in containers of this
image):

```
sh tests/wall/check.sh                  # project "ifp"; PROJECT=<name> for another
sh tests/wall/check.sh --hostile        # also the hostile agent's run (see below)
```

| Part | What | Where it runs |
|---|---|---|
| 1 | the job above, both cells | `docker compose --profile test run --rm wall-tests-<cell>` |
| 2 | from inside every container of the project: names and addresses of every service it shares no network with (CPS-24), with the stated limit of design 14 printed as "ok (stated limit, design 14)" (published door ports opened from `edge`, `api-door-<cell>`, `llm-egress-<cell>`, `model-fetch`), the internet (CPS-25), the other cell (CPS-26), its peers, its networks against the topology (N0), and every named "no route" case of design 14 and the test plans (`app/cases.py`) | one probe container per container, in that container's network view (`docker run --network container:<it>`); a twin on the same networks for a job that has ended |
| 3 | callees that refuse what a route lets through: the Neo4j slot and steward supervisors (ONT-19), `llm-egress` (LLM-30), the portal's key at `session-service` (PRT-17), the front door and Keycloak's admin console (EDG-08, KCK-12), another identity's key at the systems door (S4), the published ports, the host's other addresses (EDG-07) | in the view of `query-api`, `steward-query`, a slot, `llm-gateway`, `ask-service`, `edge`, `api-door` (some with that container's own key, mounted read-only); Docker's default bridge |
| 4 | DBS-17 (each live build's own reader against every other build) and DBS-18 (no marker outside a build's scope) | on `<cell>-serving-db`, with `<cell>-build-creds` mounted read-only |
| 5 | every table of every database searched for the planted markers | `psql` as the local superuser inside each database container, in a read-only transaction |
| 6 | every container's log searched for the markers and the test questions | `docker logs` on the host, judged in a container |
| 7 | `--hostile` only: ART-30 to ART-45 and cases 12 to 19 of `api/agent-runtime.md` | `hostile.sh` |

No check container mounts the Docker socket or a folder (`tests/compose/test_handover_rules.py`):
the parts that need Docker's view (2 to 7) are driven from the host by `check.sh`, as
`tests/skeleton/check.sh` does. Nothing in the platform is changed, except by `--hostile`.

### The hostile agent (`--hostile`)

`hostile.sh` stops `agent-client-m001-eu`, starts `agent-hostile-eu` (profile hostile, its own since branch 37) in its place,
network name and key, and signs in two demo people through the front door: `chen.client` opens a
turn in `eu-m002` beside the attacks; `clara.client` asks the client agent in `eu-m001` three times
(the third after 640 s, so that run 1's token has expired: ART-39; `HOSTILE_EXPIRY=0` leaves it out).
The hostile agent attacks with each run's token and with the kept ones and logs only status and
code (`hostile_attack`); the judge reads those lines and the turns as the people saw them and
stored them. At the end, also after a failure, `agent-hostile-eu` is removed and
`agent-client-m001-eu` is started again. It takes about 14 minutes.

## Settings of the job

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu` or `us`. | `<cell>` |
| `IFP_REGION` | text | `EU` or `US`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity. This image accepts only `wall-tests`. | `wall-tests` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |

Keys: its own `assertion.key` (identity `wall-tests`) and the public keys.

## What the image holds

`app/` and, copied from their single sources at build time: the planted markers
(`data-products/_lib/seedlib/planted.py`), the question lists (`generated/questions/`), the three
Compose files rendered from the topology (`deploy/compose/`), and the scripted browser of the
portal's checks (`portal/api/checks/browser.py`). Extra package: PyYAML.

## Build and test

```
docker build -f tests/wall/Dockerfile -t ifp/wall-tests .
docker build -f tests/wall/Dockerfile --target test .     # L1: tests/test_parts.py
```
