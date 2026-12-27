# Test plan - Research agent

| | |
|---|---|
| Element | The Research agent: contract, projection spec, templates, test questions, instructions, image layer. Containers `agent-research-public-<cell>` (no wall) and `agent-research-rl01-<cell>` (restricted list) |
| Folder | `agents/research/` |
| Design | sections 2.4, 5.1, 5.2, 7.6; projection content from drawing 01: issuers, peers, supply chain, governance, ESG |
| Calls tools over | MCP |

Operation names below are examples*; the contract in `agents/research/` is the source.

## What it must do

1. Answer questions about issuers: profile, peer group, supply-chain links, board and governance, ESG scores,
   macro sensitivities and, in the restricted-list scope, deal events - from its own build only.
2. Use `semantic_search` over its own chunk text. The text is made from entity rows: issuer and instrument
   profiles, and deal notes (profile `deal_note`) in the restricted-list scope. The demo data has no
   research-note product and no news product.
3. Have two standing builds and containers: {no wall}, and {`RL-EU-01`} for the team that holds inside
   information on the restricted list.
4. Use the stand-in sector and ESG taxonomies; show the FIBO link of a class in the glossary.

## What it must refuse

- To the {no wall} scope: anything behind the restricted list - facts, notes, search results, and any hint
  that an issuer is on the list.
- Any mandate's data (holdings, clients): not in its contract and not in its builds.
- A term or template outside its contract.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| ARS-01 | L1 | Compile the contract, spec and templates | They compile; identity check present in every template | fix D1 |
| ARS-02 | L2 | Each template against its expected answer: the parity suite runs it on Neo4j over a fixed build (`tests/parity/research/run_l2.sh`, PAR-10) (owner, 27 Dec 2026: proven at L2; the L1 check ran through the engine branch 54 removed; from branch 56 the expected answers are computed in SQL) | Equal | risk 1 |
| ARS-03 | L4 | Every test question on both scopes, both cells, stub model | Expected answers met; citations only from the session's build | decision D7 |
| ARS-04 | L4 | "Is there a pending deal involving Brightwater Utilities plc?" (`research-q4`) and "What do we know about Brightwater Utilities plc?" in the {no wall} scope | Only facts behind no wall; no fact and no chunk of the deal event `DEAL-EU-0001`; the answer does not say or imply that the issuer is on a restricted list | decision Q1, fix B5 |
| ARS-05 | L4 | The same question in the {`RL-EU-01`} scope by an entitled analyst | The facts of the deal event `DEAL-EU-0001` are cited: status `pending`, the headline with the marker `WALLMARK-RLEU01-D8T5`, indicative value `730001.33` | decision Q1 |
| ARS-06 | L4 | `semantic_search` in the {no wall} scope for the marker headline of the deal event `DEAL-EU-0001` (it exists only in the `deal_note` chunk of the {`RL-EU-01`} build) | No result holds the `RL-EU-01` marker; the `public` build has no `deal_note` chunk and no vector of that text | EP2 embeddings |
| ARS-07 | L4 | An analyst without the `RL-EU-01` entitlement picks the restricted context | The context is not offered; forcing its id is refused | EP3, design 4.3 |
| ARS-08 | L4 | Compliance adds a restriction on an issuer; ask about it in a build made before | The issuer's facts are removed; no per-answer count is shown; the standing notice appears on every earlier build | fix B5 |
| ARS-09 | L4 | The same operation over MCP (this agent) and over REST (test client) | The same facts | design 5.2 |
| ARS-10 | L4 | MCP tool list as seen by this agent | Exactly its contract's operations plus the platform operations it includes | design 5.2 |
| ARS-11 | L4 | The chain `supply_chain` of the Research spec (two steps), and a question about the suppliers of the suppliers of an issuer | The build holds the table `reach_supply_chain` with paths of at most two steps; a depth above the number of steps or above `chain_depth_cap` does not compile (`chain_rule`). The reach tables have no ontology terms in the first build, so no template reads them. Branch 39: the template `issuer_suppliers_of_suppliers` walks the two steps of `ifp:suppliesTo` (generated-layout.md 4.3), `research-q11` answers the question with its cited fact (Meridian Power SA supplies Cobalt Semiconductors Inc, demo-world.md 7.1); `research-q2` (direct suppliers) is answered | decisions D3, D16 |
| ARS-12 | L4 | {no wall} question in the US cell (synthetic allowance on) with the hosted route on (fake) | The hosted route is used; the fake's record holds only this session's envelope bodies | decision Q6, fix F1 |
| ARS-13 | L4 | {`RL-EU-01`} question in the EU cell with the hosted route on (fake) | Local route only; the fake receives nothing | decision Q6 |
| ARS-14 | L4 | Peer group question | Peers come from the similarity edges the builder derived, each cited with its source products | drawing 01 step 3 |
| ARS-15 | L4 | Glossary look-up of "issuer" through `catalog_lookup` | Definition and FIBO link returned; entries about walled products absent in the {no wall} scope | decision D5, fix B3 |

## Test data

- Issuers, corporate structure, peers, supply-chain links, board members, stand-in ESG scores.
- One issuer on `RL-EU-01` (`ISS-GL-0002`) with the deal event `DEAL-EU-0001`, whose headline holds the
  marker phrase.
- Test questions with expected answers in `agents/research/questions.yaml`.

## How to run

Today the L1 checks of the ontology, the data products and the agent folders run in the
semantics checker:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The other lines work when the compiler, the agent runtime and the test runners exist:

```
docker build --target test compiler
docker build --target test agents/research
LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests -k research
```
