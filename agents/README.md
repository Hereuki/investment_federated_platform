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
   - End with `ORDER BY`. The most important rows come first.
   - Do not write `LIMIT`, the build check or the provenance terms. The
     compiler adds them.
3. **Describe it**: `risk/templates/portfolio_benchmark.yaml`. It names the
   parameters with their types, the subject, the columns, one sentence per
   row (`statement`), the variable whose record gives the source of the fact
   (`provenance_of`) and the largest number of rows (`limit`).
   The local model reads only the statement of each row. Write it so that it
   can be understood alone.
4. **List it**: add the name to `operations` in `risk/contract.yaml`. Keep
   the list sorted.
5. **Say what it is for**: one line in `risk/instructions.md`.
6. **Add a test question** to `risk/questions.yaml` with `use: [publish_test]`
   and the facts you expect. Take the values from the planted cases of
   `docs/contracts/demo-world.md`. Where no value is planted, state the rule
   for the answer in a comment and leave the values out.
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
spell them out. They are listed again under "Open points".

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

These are places where a contract is silent or two contracts differ. The
choice made here is given for each. All are marked * because nothing has run
against a real build yet.

- *No contract names an operation for the slice question. It is answered by
  `portfolio_factor_exposures`. A change over a week cannot be computed from
  one dated value per exposure.
- *The format of `questions.yaml` has no place for a value that differs
  between cells. The key `cells` was added.
- *The format has no place for the source of a fact, for "contains", for a
  range, or for the count of items outside the view. Comments in the
  `questions.yaml` files say what could not be written.
- *How a relation attribute and the provenance of a relation are read is not
  fixed. See the four points above.
- *The tables for relation chains, similar-item edges and scores have no
  ontology terms. No template can read them yet. The chains are declared so
  that the builder computes them; the templates read nodes, edges and link
  nodes only.
- *A weight may be read from a relation attribute, written
  `"suppliesTo.revenueSharePct"`. The contract shows only the form
  `"Class.property"`.
- *The contract sets no largest depth for a chain. Here a depth is at least 1
  and at most the number of steps of the path. The row cap of the platform
  (50000 rows for one view) is the only other limit.
