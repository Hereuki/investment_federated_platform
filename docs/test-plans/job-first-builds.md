# Test plan - one-shot job `first-builds`

| | |
|---|---|
| Element | `first-builds-<cell>`: asks for the eight demo builds of its cell and reports how each ended |
| Folder | `services/first-builds/` |
| Design | sections 2.6, 7.4, 7.5, 7.6; fix H2 |
| Enforcement | none itself; it drives the real builder, so the first start exercises EP2 |

## What it must do

1. Queue, through the registry, one build per demo wall scope of its cell: Research {no wall}, Research
   {restricted list}, Risk {mandate 1}, Risk {mandate 2}, Client {mandate 1}, Client {mandate 2}, Trading
   {mandate 1}, Ops {no wall}.
2. Wait until each build is live or has failed; print one plain line per build as it ends.
3. End with a summary: how many are live, which failed and why. Write the summary where `welcome` can read it.
4. Skip a scope that already has a live build (a later start does not rebuild everything).
5. Go through the same queue and the same builder as any other request - no shortcut.

## What it must refuse

- Blocking the rest of the stack: no service but `welcome` waits for it.
- Hiding a failure: a failed build is named with its reason.
- Building directly, writing to `serving-db` or touching a slot itself.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| JFB-01 | L1 | Unit with a fake registry: all eight builds go live | Eight "live" lines; summary "8 of 8"; exit code 0 | design 7.6 |
| JFB-02 | L1 | One build fails | Seven "live" lines, one "failed: <reason>"; the summary names it; the others are not held back | fix H2 |
| JFB-03 | L1 | A scope already has a live build | It is skipped with "already live" | design 7.4 |
| JFB-04 | L1 | The registry is not reachable yet | The job waits and retries; it does not fail at once | design 7.4 |
| JFB-05 | L1 | A build stays "running" beyond the time limit | Reported as "timed out"; the job ends | hand-over |
| JFB-06 | L4 | A clean start | 8 builds live per cell, 16 builds in all; 8 slots per cell assigned, 2 idle | decision D11 count |
| JFB-07 | L4 | While first builds run: open `http://localhost:8080` and sign in | The sign-in page and the application are up; a question before its build is live gets "no view yet" as a refusal | fix H2 |
| JFB-08 | L4 | Break one projection spec in a test override and start | That build is reported failed; the sign-in page is up; the other seven scopes answer questions; `welcome` prints the failure | fix H2 |
| JFB-09 | L4 | Start again without removing volumes | No rebuild of live scopes; the job ends in seconds | design 7.4 |
| JFB-10 | L4 | In the Compose files: which services depend on `first-builds` | Only `welcome` | fix H2 |
| JFB-11 | L4 | The audit trail after a clean start | One build event per build, with its manifest fingerprint | EP2, fix E3 |
| JFB-12 | L4 | Time for the sixteen first builds on the build machine | Recorded in `docs/runbook.md` | shape 8 |

## Test data

- A fake registry for the unit tests; the demo wall scopes of `policy/`.

## How to run

```
docker compose build python-base
docker build --target test services/first-builds
docker compose logs first-builds-eu first-builds-us
```
