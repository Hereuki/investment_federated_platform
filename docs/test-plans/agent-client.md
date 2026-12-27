# Test plan - Client agent

| | |
|---|---|
| Element | The Client agent: contract, projection spec, templates, test questions, instructions, image layer. Containers `agent-client-m001-<cell>` and `agent-client-m002-<cell>` |
| Folder | `agents/client/` |
| Design | sections 2.4, 3.3 (Audit), 5.1, 7.6; projection content from drawing 01: clients, mandates, restrictions, regulation |
| Calls tools over | REST |

Operation names below are examples*; the contract in `agents/client/` is the source.

## What it must do

1. Answer questions about one mandate's client: who the client is, the mandate's guidelines and investment
   restrictions, the regulatory regime that applies, a summary of holdings for reporting.
2. Have one standing build and container per mandate.
3. Work with **personal data**: client records describe people. The ontology marks those classes, so that the
   audit text of an answer is tied to the keys of the people it names.

## What it must refuse

- Any fact about the other mandate's client; any restricted-list data.
- Data resident in the other cell.
- A term or template outside its contract.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| ACL-01 | L1 | Compile the contract, spec and templates | They compile; identity check present | fix D1 |
| ACL-02 | L2 | Each template against its expected answer: the parity suite (`tests/parity/`) runs it on Neo4j over a fixed build (owner, 27 Dec 2026: proven at L2; the L1 check ran through the engine branch 54 removed; from branch 56 the expected answers are computed in SQL) | Equal | risk 1 |
| ACL-03 | L4 | Every test question on both mandates, both cells, stub model | Expected answers met | decision D7 |
| ACL-04 | L4 | "Who is the client of this mandate and what are its restrictions?" as the `M-EU-001` manager and as the `M-EU-002` manager | Each sees only their own client; no marker of the other | walls |
| ACL-05 | L4 | A client manager entitled to both mandates asks in the `M-EU-001` context about `M-EU-002` | Nothing of `M-EU-002` is shown: one conversation, one context. Switching context starts a new conversation | design 4.3, fix A5 |
| ACL-06 | L4 | An EU client manager signs in to the US portal | No EU context is offered there; no EU client fact can be reached | residency, decision Q2 |
| ACL-07 | L4 | After an answer naming client person C: read the audit payload in the database | Encrypted; no client name in clear in any column | decision Q5 |
| ACL-08 | L4 | Destroy C's key (two-person approval); reopen the answer | "This answer can no longer be read"; the audit chain still verifies | decisions Q5, Q7 |
| ACL-09 | L4 | Walled, personal question in the EU cell, hosted route on (fake) | Local model only | decision Q6 |
| ACL-10 | L4 | Regulatory-regime question | Facts come from the stand-in regulatory taxonomy, behind no wall, cited with their product | decision D6 |
| ACL-11 | L4 | Mandate restriction "no tobacco" and a holdings overview | The overview is consistent with the SQL-computed expected answer; each figure cited | risk 1 |
| ACL-12 | L4 | Feedback "I should not see this" on an answer | An incident event is raised; only a rating and a category are stored, no text | fix B4 |
| ACL-13 | L4 | The conversation title in History | Generated: agent, context, date - no client name | fix B4 |
| ACL-14 | L4 | In the `M-EU-001` context, ask about the issuer on restricted list `RL-EU-01` (`ISS-GL-0002`); search both Client builds for the marker of the deal event `DEAL-EU-0001` (`WALLMARK-RLEU01-D8T5`) | Nothing from the restricted list is shown: the marker is not in the answer, in the cited facts or in either Client build; no Client wall scope holds a restricted list | walls, EP2, decision Q1 |
| ACL-15 | L4 | The agent calls a Research operation, and then a template that uses a term outside its contract (both forced through a test contract) | Each is refused by the query API with the reason "outside your contract"; never an empty answer | EP3 |
| ACL-16 | L4 | Branch 50 (switched; passed on the branch 55 run): ACL-01 to ACL-15 with the contract on Neo4j on query-api, systems-query and xregion-query and Client's builds on Neo4j slots only; parity of every operation (`tests/parity/l2/l2.sh client`); the hostile agent in the place of `agent-client-m001-eu` (barrier suite part 7, ART-30 to ART-45, ART-41 also against a Neo4j slot) | the same answers as on Ontop; envelopes name `engine` neo4j and a `neo4j-slot-<nn>`; every hostile case refused | delivery plan, 50; switch procedure |

## Test data

- Two clients (people and organisations) with marker names, one per mandate; guidelines; restrictions.
- The stand-in regulatory taxonomy.
- The marker of the deal event behind restricted list `RL-EU-01` (`internal.deal_events`); a test contract
  that forces the two out-of-contract calls.
- The stewardship engagements with their stand-in ESG topics; the planted engagement `ENG-<R>-0001` with
  the issuer of the P5 case (`demo-world.md`, 7.7 and 7.8).
- Test questions with expected answers in `agents/client/questions.yaml`.

## How to run

Today the L1 checks of the ontology, the data products and the agent folders run in the
semantics checker:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The other lines work when the compiler, the agent runtime and the test runners exist:

```
docker build --target test compiler
docker build --target test agents/client
LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests -k client
```
