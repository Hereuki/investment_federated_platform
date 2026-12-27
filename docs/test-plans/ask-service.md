# Test plan - ask-service

| | |
|---|---|
| Element | `ask-service-<cell>`: people's way in to the platform |
| Folder | `services/ask-service/` |
| Design | sections 2.3, 4.2 (steps 2-7, 15-16), 4.5, 14 |
| Enforcement | none of its own; it calls EP3 and EP4 and verifies their signatures |

## What it must do

1. List the working contexts a person may hold (asking `session-service`).
2. Create a turn: a random id of at least 128 bits, with its owner (the person) and its context stored.
3. Record the question in the audit trail before any work.
4. Propose one agent from the job role, simple rules and similarity to each agent's test questions, among
   agents with a live build for the context; accept a named agent instead.
5. Obtain a session token for this one turn; open the run at the gateway with the question and, for a
   follow-up, history rebuilt from stored answers under today's rules.
6. Start the right agent container (one per agent and wall scope) and relay its progress events.
7. Fetch the answer of record from the gateway, verify every envelope, reconcile citations, file the answer,
   release it, close the session.
8. Reopen a stored answer through the query API; pass oversight requests through unchanged.

## What it must refuse

- A call with no valid service assertion from the portal, or with no valid person's token.
- Any read, stream, cancel, follow-up or reopen of a turn by someone who is not its owner.
- A question when the audit event cannot be written.
- A context the person is not entitled to (the refusal comes from `session-service`; it is passed on with its
  reason).
- A follow-up that changes the context or the time pair of the conversation.
- Showing an answer that was not filed, or text that came from the agent's own stream.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| ASK-01 | L1 | Create a turn with a valid assertion and person token (neighbours faked) | A turn id of at least 128 random bits is returned; owner and context are stored; no question text is stored in the turn index | fix B1 |
| ASK-02 | L1 | Create 10,000 turn ids | No repeats; each is at least 128 bits long | fix B1 |
| ASK-03 | L2 | Person A creates a turn; person B (valid token) opens its event stream, cancels it, asks a follow-up, reopens it | All four are refused with "not the owner"; nothing of the turn is returned; each refusal is audited | fix B1 |
| ASK-04 | L2 | The portal calls with a valid assertion but no person token; then with an expired person token | Both refused; no turn is created | fix B1 |
| ASK-05 | L1 | A caller other than the portal presents a valid assertion of its own | Refused: not an allowed caller | design 7.2 |
| ASK-06 | L1 | The audit client fails on `question.received` | The question is refused with "cannot be recorded"; no session is requested; no agent is started | EP3/EP4 rule "refuse if not audited" |
| ASK-07 | L1 | Routing with job role "risk analyst" and the slice question; agent "automatic" | The Risk agent is proposed with a one-line reason; no model call is made | owner's answer on routing |
| ASK-08 | L1 | Routing when the proposed agent has no live build for the context | Only agents with a live build are proposed; if none, a refusal "no view for this context" | review 2 minor 5 |
| ASK-09 | L1 | A named agent is given | Routing is skipped; the named agent is used if policy allows; the choice is in the audit event | owner's answer on routing |
| ASK-10 | L1 | The session service refuses the context | The refusal and its reason reach the caller unchanged; no run is opened | EP3 |
| ASK-11 | L3 | The slice question end to end with the stub model | Events arrive in order: status, route, ..., answer, receipt, done; the answer text equals the gateway's record; a receipt id is returned | fix A2, A3 |
| ASK-12 | L3 | During ASK-11, read the event stream before filing completes | No answer text is present before `answer.delivered` exists in the audit trail | fix A3 |
| ASK-13 | L1 | The agent's progress stream contains text and a fact value | Neither reaches the outgoing stream; only status kinds are relayed | fix A3 |
| ASK-14 | L1 | The gateway returns an envelope with a bad signature, and one of another session | Each is dropped and counted; the turn is marked "evidence incomplete"; a citation pointing at a dropped fact is flagged | EP3, EP4 |
| ASK-15 | L1 | Filing with the audit service fails | The answer is not released; the turn is marked "not recorded"; the session is still closed | fix A3, E1 |
| ASK-16 | L3 | After the answer is filed, reuse the turn's session token at the query API and the gateway | Both refuse: session closed | fix A4 |
| ASK-17 | L3 | A follow-up in the same conversation | The gateway receives history built by `ask-service`; the agent receives no earlier turns; history excludes any fact restricted since | fix A5 |
| ASK-18 | L1 | A follow-up that names another context or another time pair | Refused: "start a new conversation" | fix A5 |
| ASK-19 | L3 | Reopen a stored answer; then add a restriction on one cited fact and reopen again | First: the answer opens. Second: the text is not shown, only the "since restricted" notice | fix B2, design 4.5 |
| ASK-20 | L3 | Reopen after the person's entitlement to the context is removed in Keycloak | Refused; the content does not open | design 4.5 |
| ASK-21 | L1 | Drop the event stream and resume from the last event id | Events continue from that id with no repeat and no gap | design 6.3 |
| ASK-22 | L1 | Restart the service while a turn is running | The turn is marked "interrupted"; a finished turn is still reopenable | design 6.3 |
| ASK-23 | L1 | An oversight request arrives from the portal | It is forwarded to `oversight-service` with the person's token unchanged; nothing about it is stored here | fix C4 |
| ASK-24 | L4 | Search this service's logs after the suites for marker values and test questions | None found | conventions: logs |
| ASK-25 | L2 | Start twice against the same database | Migrations apply once (advisory lock); a `release.loaded` event is written at each start | fix C6, E2 |
| ASK-26 | L1 | A turn: the run's opening; then the embedding server stopped | `candidates`: at most three distinct operations of the agent, never `semantic_search` or `query_plan`; none sent without the embedding server | ask-service.md 6.1 |

## Test data

- Fake neighbours for L1: session service, gateway, agent, query API, audit service, registry, embedding.
- Two demo persons with different entitlements (owner and non-owner).
- The slice question and the Risk contract's test questions.
- An envelope fixture signed with a test key, one with a broken signature, one bound to another session.

## How to run

```
docker build -f services/ask-service/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp/python-base .
sh services/ask-service/checks/l2.sh
sh services/ask-service/checks/l3.sh
```

L2 is a throw-away Compose project (`services/ask-service/compose.test.yaml`): the real image on the
real platform database, the neighbours as stand-ins. L3 is a throw-away project too
(`services/ask-service/compose.l3.yaml` laid over the stack tests of query-api and the agent runtime):
every callee is real. `slim-tests` is not a service of `topology.yaml` yet, so this branch runs its L3
like branches 18 and 20; L4 cases run in `wall-tests` (see [README.md](README.md), section 2). On a
running platform: `sh services/ask-service/checks/slice_check.sh`. Where each case runs and what it
gave: `services/ask-service/TESTPLAN.md`.
