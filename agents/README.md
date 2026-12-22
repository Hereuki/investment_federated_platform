# Agents

This folder holds the source files of the five agents: Research, Risk,
Client, Trading and Ops. Each agent reads only its own view of the data. The
files here say what that view holds and which questions the agent may ask it.

These are source files only. The compiler (a later branch) reads them and
writes the generated files. Nothing here runs by itself.

A line marked with * says something that has not been verified yet.

The rules for every file are in `docs/contracts/generated-layout.md`,
section 4. The names and values of the demo are in
`docs/contracts/demo-world.md`. When this page and a contract differ, the
contract wins.

## What is in an agent folder

| File | What it says | Who reads it |
|---|---|---|
| `contract.yaml` | The terms of the ontology the agent may use, and the operations it may call. | compiler, policy |
| `projection.yaml` | What a view holds: classes, relations, weights, relation chains with their depth, scores, text chunks, series. | compiler, builder |
| `templates/<operation>.rq` | The query of one operation, in SPARQL, written in ontology terms. | compiler |
| `templates/<operation>.yaml` | The parameters and the result of that operation. | compiler |
| `questions.yaml` | Test questions with the answers we expect. | builder, ask screen |
| `instructions.md` | The text the model gets as its instructions. | model gateway |
| `agent.yaml` | A few settings of the agent. | agent runtime |

No file holds SQL or program code. A projection is a list of choices, not a
program.

## The five agents

| Agent | Surface | Purpose | Standing views | Its own operations |
|---|---|---|---|---|
| `research` | MCP | `investment_research` | no wall; restricted list | `issuer_peers`, `issuer_suppliers`, `issuer_officers`, `issuer_esg`, `issuer_deal_events`, `issuer_profile`, `issuer_instruments`, `issuer_macro_sensitivities` |
| `risk` | REST | `risk_oversight` | mandate 1; mandate 2 | `portfolio_factor_exposures`, `fund_holding_weight`, `portfolio_overview`, `holding_totals` |
| `client` | REST | `client_service` | mandate 1; mandate 2 | `mandate_restrictions`, `mandate_client`, `mandate_profile`, `mandate_portfolio`, `stewardship_engagements` |
| `trading` | REST | `trading` | mandate 1 | `portfolio_position`, `instrument_listing`, `portfolio_positions`, `instrument_issuer` |
| `ops` | MCP | `operations` | no wall | `funds_by_domicile`, `fund_regulation`, `fund_profile`, `fund_holdings` |

Each agent may also call some platform operations (`semantic_search`,
`series_at`, `latest_value`, `catalog_lookup`, `request_build`). Its
`contract.yaml` lists which.

`holding_totals` is the only total over groups (`aggregate: true`). It is the
only kind of answer that may cross regions.

### The slice: "Which factor exposures moved most this week?"

The first question the platform must answer end to end is the Risk question
"Which factor exposures moved most this week in mandate M-EU-001?".

It is answered by `portfolio_factor_exposures`. That operation returns the
current exposures of one portfolio, the largest size first.

The demo data holds one dated value for each exposure. So a change over one
week cannot be computed from a view. The Risk instructions tell the model to
give the current exposures and to say that the change is not in the view.
The entry `risk-slice` in `risk/questions.yaml` holds the question and the
eight expected values.

## How a team adds an operation

Say the Risk team wants an operation `portfolio_benchmark`.

1. **Check the terms.** Every class, relation and property the query needs
   must be in `ontology/` and in `terms` of `risk/contract.yaml`. If a class
   or relation is new to the agent, add it to `terms` and to `nodes` or
   `edges` of `risk/projection.yaml`.
2. **Write the query**: `risk/templates/portfolio_benchmark.rq`.
   - `SELECT` only (or `ASK`). Name each variable; no `SELECT *`.
   - A value from the caller is a blank: a variable named `?_p_<parameter>`.
     There is no other way to pass a value in.
   - Give the entity you were asked about back as a column:
     `BIND (?_p_portfolio AS ?portfolio)`.
   - Say what the subject of a row is: `?holding a ifp:Holding`. A subject
     that is a parameter needs no such line.
   - End with `ORDER BY`. The most important rows come first.
   - Do not write `LIMIT`, the build check or the provenance terms. The
     compiler adds them.
3. **Describe it**: `risk/templates/portfolio_benchmark.yaml`. It names the
   parameters with their types, the subject, the columns, one sentence per
   row (`statement`), the variable whose record gives the source of the fact
   (`provenance_of`) and the largest number of rows (`limit`).
   The local model reads only the statement of each row. Write it so that it
   can be understood alone. The type of a column is the type of the property
   it shows; a column that shows an entity has the type `entity`.
4. **List it**: add the name to `operations` in `risk/contract.yaml`. Keep
   the list sorted.
5. **Say what it is for**: one line in `risk/instructions.md`. Use no value
   of the demo data as an example there, and none in a description. These
   texts go to every session of the agent, behind every wall.
6. **Add a test question** to `risk/questions.yaml` with `use: [publish_test]`
   and the facts you expect. Take the values from the planted cases of
   `docs/contracts/demo-world.md`. A publish test must expect something: at
   least one fact or a `fact_count`. Where no value is planted, make the
   question a routing example only (`use: [routing]`) and add a run on sample
   rows (`probes` in `tests/semantics/fixtures/agents/sample_world.yaml`).
7. **Run the checks** (below). They tell you what is wrong, one line each.

A template for a total over groups (`aggregate: true`) has more rules: a
column `group_size` of type `integer`, no parameter other than `enum` or
`boolean`, a `GROUP BY`, and no entity column.

### Relation attributes and link nodes

A relation can carry values of its own, for example the revenue share of a
supplier link. They are read through a link node:

```sparql
?link a ifp:Link ; ifp:linkRelation ifp:suppliesTo ;
      ifp:linkFrom ?supplier ; ifp:linkTo ?_p_issuer ;
      ifp:revenueSharePct ?revenue_share_pct .
```

Where a fact is about a relation, the template names the link node as
`provenance_of`. The source of the fact is then the data product of the
relation, not of one of its two ends.

### Text chunks and restricted entities

Compliance can restrict an entity, for example an issuer and its share. From
then on the platform removes every fact that names it. For a text chunk the
platform looks at the subject of the chunk only.

So a chunk text names its subject and nothing else that can be restricted:

- A chunk text does not follow a relation to an issuer or an instrument. Write
  `{name} is an instrument of type {instrumentType}.`, not
  `... issued by {issuedBy.name}.`
- No chunk has a holding as its subject. The id of a holding holds the id of
  the instrument held.

That is why no agent has a chunk for holdings or for ESG assessments. The
templates return these facts with the issuer or instrument as a column, which
the platform can see. See the open points for what this does not cover.

### Test questions

- `scopes` lists the views the expected answer holds for.
- `{cell}` and `{CELL}` are replaced by the cell (`eu` / `EU`, `us` / `US`).
- `cells: [eu]` says that an entry holds in one cell only. It is used where a
  planted value differs between the cells and is not part of an identifier.
  An entry without `cells` holds in both.
- Write decimal numbers as text (`"4.5"`). Values are compared as text.
- An entry has one operation. A question that needs two operations has two
  entries (`research-q3` and `research-q3b`).
- `must_not_contain` lists texts that must appear nowhere in the answer, for
  example the markers of another wall.
- A question that the demo world names (`docs/contracts/demo-world.md`,
  section 8) keeps the expected values and the count given there. The checks
  compare them.

## What the compiler will add

The compiler is not written yet (branch 08). From these files it will write:

- per template, a compiled template: each `?_p_<name>` becomes a slot with an
  encoder, the build-identity check and the provenance pattern are inserted,
  and `LIMIT` is set to `limit` + 1;
- per contract, the REST description and the MCP tool list, with the same
  operations on both;
- per projection, the plan the builder follows, and the mapping that lets
  Ontop read a build as a graph;
- the instructions with their hash, the test questions for the builder, and
  the lists for the catalog.

The files here rely on four things the compiler must do. The contracts do not
spell them out. "Open points" says more about each (points 1, 6, 7 and 8).

1. *A relation attribute is mapped on the link node as `ifp:<attribute name>`,
   for example `ifp:revenueSharePct`.
2. *A link node carries the provenance terms of its relation row, so that
   `provenance_of` may name a link node.
3. *The key `cells` in `questions.yaml` is honoured: an entry is run and shown
   only in the cells it lists.
4. *The provenance pattern is added at the outer level of a query, so that it
   works for `holding_totals`, whose rows come from a sub-query.

## How to run the checks

You need Docker and nothing else. From the root of the repository:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The build fails when a check fails. The last lines name each failed check and
say what to change. `TESTPLAN.md` lists every check.

## Open points

These are places where a contract is silent, or where two contracts differ.
Each point names the contract, the choice made here, and what is still open.
All are marked * because nothing has run against a real build yet.

### To decide before the compiler and the builder are written

1. *Test questions per cell. `generated-layout.md` 4.5 has no place for a
   value that differs between the cells and is not part of an identifier. The
   demo world needs it: `ops-q1` asks for `JUR-LU` in one cell and for
   `JUR-US` in the other, `research-q4` for two different issuers. The key
   `cells` was added here. Three contracts must follow: `generated-layout.md`
   4.5 (the key), `api/projection-builder.md` section 7 (a question is run
   only in its cells) and `api/ask-service.md` 5.2 (a question is suggested
   only in its cells). **Without that change a cell does not start.** A
   builder written to today's text runs every entry in both cells. The EU
   entries fail in the US cell, and the US entries fail in the EU cell. In
   each cell the builds of risk, client, ops and research (restricted list)
   are then never published. The US entries also have ids of their own
   (`ops-q1-us`, `risk-q3-us`), while the demo world uses one id for both
   cells. That belongs to the same decision.
2. *Chunks and restricted entities. `api/query-api.md` 4.2 removes a chunk
   only when its subject is restricted. `api/projection-builder.md` step 4
   and `data-model.md` 3.3 (`chunk`) give a chunk only its subject. So a chunk
   that names another entity stays when that entity is restricted, against
   `demo-world.md` 7.7. The example chunk of `generated-layout.md` 4.3 and 7.6
   (`holding_summary`) is such a chunk. The choice here is in "Text chunks and
   restricted entities" above; the Risk projection has no `holding_summary`.
   Still open: a text of the subject itself can name an issuer (a deal
   headline, an engagement summary, the name of a bond). Only the ids of the
   entities a chunk names, stored with the chunk and seen by the filter, close
   that. It needs a change of `data-model.md` 3.3 and `api/query-api.md` 4.2.
3. *The slice question. No contract names an operation for "Which factor
   exposures moved most this week?". `generated-layout.md` 4.2, 7.8 and 7.10
   fix the four Risk operations, and `demo-world.md` 7.3 plants one dated
   value for each exposure. The question is answered by
   `portfolio_factor_exposures`; the answer says that the change over a week
   is not in the view.
4. *A total names a walled record. `holding_totals` has the mandate portfolio
   as its subject and as the source of its facts; the format offers nothing
   else. So a total that crosses to the other cell carries the id of that
   portfolio (`PRT-<cell>-M<number>`) and the provenance of that one record.
   `api/query-api.md` 5.5 says that totals name no entity. The id follows
   from the context the person chose, so it is kept. The owner should accept
   this or give totals a subject of their own.
5. *What `terms.properties` limits. `generated-layout.md` 4.2 says that a
   class not listed brings all its properties. It does not say whether the
   list also limits what a build copies and what the mapping shows, or only
   what a template may name. Here Risk and Trading list
   `ifp:Mandate: [ifp:name]`, because no template of theirs reads more. If
   the list limits the build, the objective of a mandate (a walled text) is
   no longer copied into their builds.

### For the compiler (branch 08)

6. *A relation attribute is read on the link node as `ifp:<attribute name>`.
   `generated-layout.md` 7.3 does not say so.
7. *A link node carries the provenance terms of its relation row, so that
   `provenance_of` may name a link node. `data-model.md` 3.3 gives the edge
   tables the tag columns; `generated-layout.md` 7.3 and 7.5 do not say that
   the mapping shows them.
8. *The provenance pattern is added at the outer level of a query, so that it
   works for `holding_totals`, whose rows come from a sub-query
   (`generated-layout.md` 7.5).
9. *The tables for relation chains, similar-item edges and scores have no
   ontology terms (`generated-layout.md` 7.3). No template can read them yet.
   The chains are declared so that the builder computes them; the templates
   read nodes, edges and link nodes only.
10. *A weight may be read from a relation attribute, written
    `"suppliesTo.revenueSharePct"`. `generated-layout.md` 4.3 shows only the
    form `"Class.property"`.
11. *How weights combine along a chain. `generated-layout.md` 4.3 lists
    `product`, `min` and `sum`; `api/projection-builder.md` step 3 also lists
    `max`. The files here use the three of 4.3.
12. *The contracts set no largest depth for a chain. Here a depth is at least
    1 and at most the number of steps of the path. The row cap of the platform
    (50000 rows for one view) is the only other limit.

### For the builder

13. *A publish test compares values "as strings" (`api/projection-builder.md`
    section 7). The expected facts here give an entity as its id
    (`fund: FND-GL-0001`); a result row holds the full address. The builder
    must compare an entity column by its id.
14. *The format of `questions.yaml` (`generated-layout.md` 4.5) has no place
    for the source of a fact, for "contains", for a range, for "live" or for
    the count of items outside the view. Comments in the `questions.yaml`
    files say what could not be written.

### For the data products (the generators)

15. *Values are compared as text, and a value of a graph template keeps the
    form the slot returns (`api/query-api.md` 6.2). So the generators and the
    mapping must give exactly the forms the expected facts use: a total ESG
    score `62` (not `62.0`), a quantity `104000`, a revenue share `35.0`, a
    weight `4.5`. No contract states the form of a decimal value.
16. *`issuer_peers` reads the peer links that start at the issuer, as the
    ontology defines `ifp:peerOf`. `research-q1` gives its two facts only if
    the generator writes both planted links from `ISS-GL-0001` outward.
    `demo-world.md` 7.1 does not say which way a peer link is written.
17. *Two templates have no publish test: `issuer_macro_sensitivities`
    (Research) and `stewardship_engagements` (Client). `demo-world.md` plants
    no sensitivity of an issuer and fixes the status of no engagement, so a
    test could expect nothing. They are run on sample rows by the checks.
    `issuer_macro_sensitivities` is the only template that reads
    `ifp:sensitivityBeta`, so no real build tests that attribute. One planted
    value for each template would close this.
18. *The texts of the US mandate restrictions. `demo-world.md` 7.3 gives the
    texts for the EU cell and only the ids for the US cell. The same texts
    are expected in both cells.
19. *The row budget. `demo-world.md` section 6 says that the largest build
    (research, no wall) stays under 3,000 rows. Counted by hand it has about
    4,800 rows: 2,700 series points, about 990 graph rows, the chains and the
    similar-issuer edges. It is above 3,000 even without the chains. The
    `row_cap` of 12000 holds. No check asserts the 3,000.
