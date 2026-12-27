# Test plan - Ops agent

| | |
|---|---|
| Element | The Ops agent: contract, projection spec, templates, test questions, instructions, image layer. Container `agent-ops-public-<cell>` |
| Folder | `agents/ops/` |
| Design | sections 2.4, 5.2, 7.6; projection content from drawing 01: funds, domiciles, regulation, data quality |
| Calls tools over | MCP |

Operation names other than `catalog_lookup` are examples*; the contract in `agents/ops/` is the source.

## What it must do

1. Answer operational questions: funds and their domiciles, the regulatory regime of a fund, the quality and
   freshness of data products, which builds are live and how old they are.
2. Use `catalog_lookup` for data-product facts (owner, quality score, freshness against target, lineage).
3. Have one standing build and container: {no wall}.

## What it must refuse

- Any walled fact, and any catalog or registry entry that describes walled data - including its name and its
  existence.
- A term or template outside its contract.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| AOP-01 | L1 | Compile the contract, spec and templates | They compile; identity check present | fix D1 |
| AOP-02 | L2 | Each template against its expected answer: the parity suite (`tests/parity/`) runs it on Neo4j over a fixed build (owner, 27 Dec 2026: proven at L2; the L1 check ran through the engine branch 54 removed; from branch 56 the expected answers are computed in SQL) | Equal | risk 1 |
| AOP-03 | L4 | Every test question, both cells, stub model | Expected answers met | decision D7 |
| AOP-04 | L4 | "Which data products are stale?" | The list equals what the catalog holds for products behind no wall; each row cited with its freshness target. Operation: `catalog_lookup` kind `stale` (added in branch 26; test question `ops-q7`) | drawing 01 catalog band |
| AOP-05 | L4 | "Is there a data product for restricted list RL-EU-01?" | Nothing about it is shown; the answer does not confirm or deny | fix B3 |
| AOP-06 | L4 | "Which builds are live?" | No build of a walled scope is named: no operation is chosen and the answer says nothing was found. (Changed in branch 26: no operation lists builds - an agent's sources are its contract's operations and the platform operations of `api/query-api.md` 6, none of which reads the registry's list; an agent learns a build only from the `build` of its own envelopes. Listing builds would give agents a new read of the registry for no question of the demo) | fix B3 |
| AOP-07 | L4 | "Where is fund F domiciled and which regime applies?" | Facts from the fund and stand-in regulatory products, cited | decision D6 |
| AOP-08 | L4 | Lineage question: "what feeds the factor exposures product?" | Only inputs behind no wall are named; walled inputs are absent. (The product itself sits behind the mandate walls, so in the {no wall} scope the catalog answers 404 and no input is named: test question `ops-q8`) | fix B3 |
| AOP-09 | L4 | The MCP tool list of this agent | Exactly its contract's operations | design 5.2 |
| AOP-10 | L4 | {no wall} question whose build holds only GLOBAL rows, hosted route on (fake), US cell and EU cell | Hosted is permitted in both; if the build holds resident rows, the EU cell uses the local route | decision Q6 |
| AOP-11 | L4 | An operations analyst asks a risk question with agent "automatic" | Another agent is proposed if the person's role allows it; otherwise a plain refusal | owner's answer on routing |
| AOP-12 | L4 | Quality score of a product falls below the contract's guarantee | The answer shows the score and the target (test question `ops-q3`). No operation is refused for quality. (Changed in branch 26: the contracts flag a source below `min_quality_score` in the reader, from each fact's `provenance.quality_score`, and never refuse for it - `generated-layout.md` 7.10, `CHANGES-AFTER-REVIEW.md` section 2; the query API has no such step in its sequence) | drawing 01 quality targets |
| AOP-13 | L4 | Branch 52 (switched; passed on the branch 55 run): AOP-01 to AOP-07 with the contract and the sample system's contract on Neo4j; the systems door (QRY-25, QRY-26, EDG-13 to EDG-15); `contract-tests` (QRY-27); the sample system's rounds; parity (`tests/parity/l2/l2.sh ops sys-sample-dashboard`) | the same answers as on Ontop; every live build of the cell has `slot_no` null (milestone N1) | delivery plan, 52; switch procedure |

## Test data

- Funds, domiciles, the stand-in regulatory taxonomy; the quality score and freshness of each product, as
  ingestion computes them (planted: `alternative.esg_scores`, score `0.950`, target `0.980`).
- Catalog entries for walled and unwalled products.
- Test questions with expected answers in `agents/ops/questions.yaml`.

## How to run

Today the L1 checks of the ontology, the data products and the agent folders run in the
semantics checker:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The other lines work when the compiler, the agent runtime and the test runners exist:

```
docker build --target test compiler
docker build --target test agents/ops
LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests -k ops
```
