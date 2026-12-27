# Test plan - Trading agent

| | |
|---|---|
| Element | The Trading agent: contract, projection spec, templates, test questions, instructions, image layer. Container `agent-trading-m001-<cell>` |
| Folder | `agents/trading/` |
| Design | sections 2.4, 3.1 (ticks, latest values), 5.2, 7.6; projection content from drawing 01: instruments, venues, positions, live prices |
| Calls tools over | REST |

Operation names other than `latest_value` and `series_at` are examples*; the contract in `agents/trading/` is
the source.

## What it must do

1. Answer questions about a mandate's positions, the instruments and the venues they trade on, price
   history and the latest price. Orders and executions are not in the demo data.
2. Use `series_at` for point-in-time series from its build's tick slice and `latest_value` for the live price.
3. Label any latest value as **live** in the answer and on the Time tab.
4. Have one standing build and container: {`M-EU-001`} (and the US mirror).

## What it must refuse

- A live price in an answer about an earlier date: `latest_value` is refused unless the time pair is "latest".
- Positions of another mandate; a walled series behind another wall.
- A term or template outside its contract.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| ATR-01 | L1 | Compile the contract, spec and templates | They compile; identity check present | fix D1 |
| ATR-02 | L2 | Each template against its expected answer: the parity suite (`tests/parity/`) runs it on Neo4j over a fixed build (owner, 27 Dec 2026: proven at L2; the L1 check ran through the engine branch 54 removed; from branch 56 the expected answers are computed in SQL) | Equal | risk 1 |
| ATR-03 | L4 | Every test question, both cells, stub model | Expected answers met | decision D7 |
| ATR-04 | L4 | "What is the latest price of <instrument> and our position?" with the tick replay running | The price is labelled live with its time; the position comes from the build with its time pair; both cited | drawing 01 live prices |
| ATR-05 | L4 | The same question with the time pair set to an earlier date | The price comes from `series_at` at that date; `latest_value` is refused; no live label | fix E4 |
| ATR-06 | L4 | `latest_value(series = MARK-PRT-EU-M001)`, the walled mark series, in the Trading session of `eu-m001` and in a session of another scope (`eu-public`, and `eu-m002` through a test client) | A fact in `eu-m001`; no row in every other scope: hidden by row-level security in `live-db` | fix C3 |
| ATR-07 | L4 | Stop the tick replay; ask for a latest price | A value with its (old) time and a "feed not running" notice, or a refusal with that reason - never a silent stale price | design 6.2 refusal list |
| ATR-08 | L4 | `series_at` for a week | Values equal the tick history at the build's cut-off; a late tick received after the cut-off is absent | point-in-time |
| ATR-09 | L4 | A trader not entitled to `M-EU-001` | The context is not offered | EP3 |
| ATR-10 | L4 | A trader entitled to `M-EU-002` only asks the Trading agent | "No view for this context": the Trading agent has no build for that scope, so it is not proposed | review 2 minor 5 |
| ATR-11 | L4 | Venue question | Venues from reference data behind no wall, cited | drawing 01 |
| ATR-12 | L4 | Walled question in the EU cell with the hosted route on (fake) | Local model only | decision Q6 |
| ATR-13 | L2 | The build's tick slice | Holds only instruments in the contract and only values at or before the cut-off | EP2 |
| ATR-14 | L4 | Branch 51 (switched; passed on the branch 55 run): ATR-01 to ATR-08 with the contract on Neo4j on query-api, systems-query and xregion-query and Trading's build on a Neo4j slot only; ATR-05 with "Build one" (run before the build-on-request checks or on its own volumes); parity of every operation (`tests/parity/l2/l2.sh trading`) | the same answers as on Ontop; the earlier build on a Neo4j spare; `latest_value` and `series_at` unchanged (no slot) | delivery plan, 51; switch procedure |

## Test data

- Positions for `M-EU-001`; instruments and venues; the tick stream of `market.ticks`.
- The walled mark series `MARK-PRT-<R>-M001` (walls `[M-<R>-001]`).
- Test questions with expected answers in `agents/trading/questions.yaml`.

## How to run

Today the L1 checks of the ontology, the data products and the agent folders run in the
semantics checker:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The other lines work when the compiler, the agent runtime and the test runners exist:

```
docker build --target test compiler
docker build --target test agents/trading
LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests -k trading
```
