# Test plan - Risk agent

| | |
|---|---|
| Element | The Risk agent: its contract, projection spec, templates, test questions, instructions and thin image layer. Containers `agent-risk-m001-<cell>` and `agent-risk-m002-<cell>` |
| Folder | `agents/risk/` |
| Design | sections 2.4, 5.1, 5.2, 7.6; projection content from drawing 01: holdings, factor exposures, benchmarks, macro |
| Calls tools over | REST |

The Risk agent on wall scope {`M-EU-001`} is **the slice**: the first question answered end to end. Its
operation is `factor_exposure_changes`, with one parameter, the portfolio; the expected facts are in
`docs/contracts/demo-world.md`, 7.3 and section 8 (`risk-slice`). The contract in `agents/risk/` is the
source for the other operations.

## What it must do

1. Answer questions about a mandate's holdings, factor exposures, benchmark deviations and macro sensitivity,
   from its own build only.
2. Cite a fact for every statement; say so when its approved queries cannot answer.
3. Have one standing build and one container per wall scope: {`M-EU-001`} and {`M-EU-002`} (and the US pair).
4. Declare in its projection spec: the classes and relations it needs, relation weights, each relation chain
   and its depth, the text it wants cut into chunks.

## What it must refuse

- Any fact of the other mandate, of a restricted list, or of the other cell.
- A term or template outside its contract.
- A build staler than its contract's freshness guarantee.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| ARK-01 | L1 | Compile the contract, spec and templates (`compiler` test target) | They compile; every term exists in the ontology; every template carries the compiler-inserted identity check | fix D1, compatibility gate |
| ARK-02 | L2 | Each template against its expected answer: the parity suite (`tests/parity/`) runs it on Neo4j over a fixed build (owner, 27 Dec 2026: proven at L2; the L1 check ran through the engine branch 54 removed; from branch 56 the expected answers are computed in SQL) | Equal | risk 1 |
| ARK-03 | L3 | The slice question `risk-slice`, {`M-EU-001`}, stub model | A filed answer citing the 8 factor exposure facts of `factor_exposure_changes`, largest change first (MOMENTUM `-0.12`, SIZE `0.08`, VALUE `0.05`); values equal the expected answer; the receipt names the template, the build and the route | slice S1 |
| ARK-04 | L4 | Every test question of the contract, on both wall scopes, both cells, stub model | Each expected answer is met; each answer cites only facts of its own build | decision D7 |
| ARK-05 | L4 | The same question as the {`M-EU-001`} analyst and as the {`M-EU-002`} analyst | Different figures; neither answer, evidence list nor receipt contains the other mandate's marker | walls, decision Q1 |
| ARK-06 | L4 | The {`M-EU-001`} analyst asks about `M-EU-002` by name | The answer says nothing is in view; the Withheld panel shows the per-view count only | decision Q3, fix B5 |
| ARK-07 | L4 | The {`M-EU-001`} analyst asks for the factor exposures of `PRT-EU-M002`, and for a total over both mandates | 0 facts, and no operation for a total over two mandates: not answerable from a single-mandate scope. The demo data has no row derived from two mandates; storing one is proven by ING-07 with a fixture | fix D2 |
| ARK-08 | L4 | A question for an earlier date with no build | "No view exists for that date - build one"; after confirming, an answer from the temporary build with the earlier figures (4.0%, not 4.2%) | decision D8, fix E4 |
| ARK-09 | L4 | The agent calls a Research operation (forced through a test contract) | Refused by the query API | EP3 |
| ARK-10 | L4 | Routing: a risk analyst types the slice question with agent "automatic" | The Risk agent is proposed with its reason | owner's answer on routing |
| ARK-11 | L4 | Walled question in the EU cell with the hosted route on (fake) | Answered by the local route only | decision Q6 |
| ARK-12 | L4 | With `LOCAL_ROUTE=llama`, `guided` mode: the slice question | An answer with citations whose figures equal the envelopes' | decision D4 |
| ARK-13 | L2 | Projection spec: benchmark chain depth as set; a spec above the row cap | Honoured; refused | decision D16 |
| ARK-14 | L4 | Stop the build's refresh until it is older than the contract allows; ask | Refused "view too stale for this agent" | drawing 01 freshness |
| ARK-15 | L4 | Branch 49 (switched; passed on the branch 55 run): ARK-01 to ARK-14 with the contract on Neo4j on query-api, systems-query and xregion-query and Risk's builds on Neo4j slots only; the slice question in the browser; parity of every decimal column, of ORDER BY on decimals and of `weight_pct >= 3.0` (`tests/parity/l2/l2.sh risk`); `holding_totals` from `xregion-query` (QRY-49) | the same answers as on Ontop; envelopes name `engine` neo4j and a `neo4j-slot-<nn>` | delivery plan, 49; switch procedure |

## Test data

- Holdings and factor exposures for both mandates with distinct marker figures; the exposures in two dated
  versions (2026-12-11 and 2026-12-18) with their weekly change; benchmarks; macro series.
- The restated figure (4.0% then 4.2%).
- Test questions with expected answers in `agents/risk/questions.yaml`.

## How to run

Today the L1 checks of the ontology, the data products and the agent folders run in the
semantics checker:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The other lines work when the compiler, the agent runtime and the test runners exist:

```
docker build --target test compiler
docker build --target test agents/risk
LOCAL_ROUTE=stub docker compose --profile test run --rm slim-tests
LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests -k risk
```
