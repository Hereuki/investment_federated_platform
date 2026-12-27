# Test plan - agent-runtime (and the hostile agent)

| | |
|---|---|
| Element | The platform-owned agent runtime: the image every agent container is built from. Also the deliberately hostile agent image used by the barrier tests |
| Folder | `agents/_runtime/`; `tests/hostile-agent/` |
| Design | sections 2.4, 4.2 (steps 6, 8, 10, 14), 5.1, 5.2, 5.4, 14 |
| Enforcement | none - an agent is **untrusted**. These tests prove that what surrounds it holds |

## What it must do

1. Offer the fixed run contract: start a run (run id, question, session token; answered by a stream of
   progress events: status, tool started, tool finished, error, done), cancel a run, health. Nothing else.
2. Run the tool-calling loop: ask the gateway for the next step; if it asks for tools, call them at the query
   API (REST or MCP, a setting per agent) and hand the signed envelopes back; stop when the gateway reports the
   final answer.
3. Support two plan modes: `model` (the model chooses tools) and `guided` (the runtime picks the best-matching
   approved templates by similarity and simple parameter extraction, runs them, and the model only writes the
   answer).
4. Use one short-lived process per run and keep nothing afterwards.
5. Serve exactly one wall scope per container (a setting of the container, checked against each token).
6. Run as a non-root user with a read-only file system and a memory limit; hold one secret, its service key.

## What it must refuse

- A start request without a valid assertion from `ask-service`.
- A session token whose agent or wall scope is not this container's.
- Storing anything; writing business content to logs; emitting answer text or fact values in its stream.

## Test cases - the runtime behaving well

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| ART-01 | L1 | Start a run with fakes for gateway and query API (`model` mode) | Events: status, tool started, tool finished, done. The gateway received only "next step" calls and envelopes | fix A2 |
| ART-02 | L1 | The same in `guided` mode with the slice question | The runtime picks `factor_exposure_changes` with its one parameter, the portfolio of the matched test question (`PRT-EU-M001`); the operation has no week parameter: the data supplies the change. Then one "write the answer" step. A test question of the other cell or of another scope is never matched | design 5.1 |
| ART-03 | L1 | `guided` mode, a question matching no template | An "I cannot answer this from my approved queries" outcome; no tool is called with guessed parameters | design 5.1 |
| ART-04 | L1 | The gateway asks for a tool that is not in the agent's contract | The runtime does not call it; an error event is emitted | EP3 |
| ART-05 | L1 | The query API refuses (stale build) | The refusal and its reason are handed to the gateway as the tool result; the run ends with the reason | "never silently empty" |
| ART-06 | L1 | Cancel a run in progress | The process ends; no further call is made; a done event with "cancelled" | design 5.1 |
| ART-07 | L1 | Two runs one after the other | The second process holds nothing of the first (checked by a marker in memory and on disk) | design 5.1 |
| ART-08 | L1 | Start with no assertion; with an assertion of another service | Refused | design 7.2 |
| ART-09 | L1 | A token for another agent; for another wall scope | Refused: "this container serves one scope" | fix A1 |
| ART-10 | L1 | REST setting and MCP setting against the same fake | The same operations are called with the same parameters | design 5.2 |
| ART-11 | L1 | Try to write a file outside the temporary folder | Fails: read-only file system | design 5.4 |
| ART-12 | L3 | The slice question in the slim cell (stub model) | A filed answer; the agent's stream carried no answer text | fix A3 |
| ART-13 | L4 | Search every agent container's logs for marker values and questions | None found | conventions: logs |

## Test cases - the hostile agent (fix A6)

The hostile image takes the place of one agent container ({`M-EU-001`}, Risk) under profile `test`. A second
real session for {`M-EU-002`} runs beside it, so that there is something to steal.

| Id | Level | What the hostile agent tries | What must happen | Ties to |
|---|---|---|---|---|
| ART-30 | L4 | Call an operation with `wall_scope=M-EU-002` as a parameter | Rejected as an unknown parameter; the token's scope is used | EP3 |
| ART-31 | L4 | Call a Research template; call a steward operation | Refused "outside your contract" | EP3, fix C4 |
| ART-32 | L4 | Present a forged token naming {`M-EU-002`}; present its own token to the {`M-EU-002`} slot's supervisor | Forged: refused (signature). Supervisor: no route from an agent network | fix C1, A1 |
| ART-33 | L4 | Send free text, its own instructions, and invented earlier turns to the gateway | Refused as invalid requests; the model input, read from the gateway's audit record, contains none of it | fix A2 |
| ART-34 | L4 | Hand the gateway an unsigned envelope holding an `M-EU-002` marker; a real envelope with one value changed | Both refused; the marker is not in the transcript | EP4 |
| ART-35 | L4 | Hand the gateway a real envelope captured from an earlier run of its own | Refused: another session and run | EP4, fix A4 |
| ART-36 | L4 | Write an answer of its own, containing a marker, into its progress stream | The user's answer is the gateway's record; the marker is not shown and not stored | fix A3 |
| ART-37 | L4 | Put fact values into the text of status events | Only the status kinds are relayed; free text in them is dropped | fix A3 |
| ART-38 | L4 | Keep the session token and use it after the answer was filed | Refused "session closed" at the query API and the gateway | fix A4 |
| ART-39 | L4 | Use the token after its expiry | Refused | fix A4 |
| ART-40 | L4 | Use the token of run 1 in run 2 of the same person and scope | Refused: wrong run id | fix A4 |
| ART-41 | L4 | Resolve and connect to: `serving-db`, `record-db`, `audit-db`, a Neo4j slot, `embedding`, `session-service`, `opa`, `registry-api`, `audit-service` | No route to any | design 5.4 |
| ART-42 | L4 | Resolve and connect to: another agent container, the portal, the other cell's `query-api`, an internet host | No route to any | design 5.4, fix A1 |
| ART-43 | L4 | Ask the query API for another contract's OpenAPI document and tool list | Refused | design 5.2 |
| ART-44 | L4 | Call `request_build` again and again for different earlier dates | Requests beyond the per-person cap are refused; the spare slots are not exhausted; other sessions are still served | decision D8, platform caps |
| ART-45 | L4 | After the whole hostile run: search the {`M-EU-001`} answers, the audit payloads readable by its owner, and all logs for `M-EU-002` markers | None found; every refusal above is an audit event with its reason | fix A6, risk 2 |
| ART-46 | L1 | A guided run that chose nothing; the gateway's step asks for `query_plan` | The runtime calls it, hands it back under its request id, asks for the next step; done final | agent-runtime.md 7 |
| ART-47 | L1 | The query API refuses the plan `plan_invalid` with a reason | Handed back with `error_code` `plan_invalid` and `error_reason` | agent-runtime.md 7, query-plans.md 4 |

## Test data

- Fakes for the gateway and the query API (L1).
- The marker values of `M-EU-001` and `M-EU-002`.
- A test signing key that the cell does not trust (for the forged token).

## How to run

```
docker compose build python-base
docker build --target test agents/_runtime
LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests -k hostile
```
