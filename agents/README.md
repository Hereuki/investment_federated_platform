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
| `risk` | REST | `risk_oversight` | mandate 1; mandate 2 | `factor_exposure_changes`, `fund_holding_weight`, `holding_totals`, `portfolio_factor_exposures`, `portfolio_overview` |
| `client` | REST | `client_service` | mandate 1; mandate 2 | `mandate_restrictions`, `mandate_client`, `mandate_profile`, `mandate_portfolio`, `stewardship_engagements` |
| `trading` | REST | `trading` | mandate 1 | `portfolio_position`, `instrument_listing`, `portfolio_positions`, `instrument_issuer` |
| `ops` | MCP | `operations` | no wall | `funds_by_domicile`, `fund_regulation`, `fund_profile`, `fund_holdings` |

Each agent may also call some platform operations (`semantic_search`,
`series_at`, `latest_value`, `catalog_lookup`, `request_build`). Its
`contract.yaml` lists which.

`holding_totals` is the only total over groups (`aggregate: true`). It is the
only kind of answer that may cross regions. A total names no entity and no
record: its subject is a label only, and it has no `provenance_of`.

### The slice: "Which factor exposures moved most this week?"

The first question the platform must answer end to end is the Risk question
"Which factor exposures moved most this week in mandate M-EU-001?".

It is answered by `factor_exposure_changes`. That operation takes one
parameter, the portfolio. It returns every factor exposure of the portfolio
with its value, its value one week earlier and the change, the largest change
first (by its size, whatever its sign).

The template computes nothing. The data product `derived.factor_exposures`
supplies the value of the week before and the change as values of the
exposure (`ifp:previousExposureValue`, `ifp:weeklyChange`). A view holds only
the newest version of a record, so the template could not read the version of
the week before.

`portfolio_factor_exposures` stays. It gives the current sizes, the largest
first.

The entry `risk-slice` in `risk/questions.yaml` holds the question and the
eight expected rows. The entry `risk-slice-m002` asks the same behind the wall
of the second mandate.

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
     `BIND (?_p_portfolio AS ?portfolio)`. Every parameter of type `entity`
     comes back in every row, as an `entity` column or as the subject.
   - Say what the subject of a row is: `?holding a ifp:Holding`. A subject
     that is a parameter needs no such line.
   - Read only the properties the contract has for a class. Where
     `terms.properties` lists a class, a template reads the listed properties
     of it and no other.
   - End with `ORDER BY`. The most important rows come first. The last key is
     one that cannot be equal in two rows (the subject, or an entity column),
     so a cut at the limit is the same every time.
   - Do not write `LIMIT`, `OFFSET`, `FROM`, `GRAPH`, the build check or the
     provenance terms. The compiler adds what is needed.
   - At most one sub-query, and none inside it. No `GROUP BY` and no count or
     sum outside a sub-query, unless the template is a total.
3. **Describe it**: `risk/templates/portfolio_benchmark.yaml`. It names the
   parameters with their types, the subject, the columns, one sentence per
   row (`statement`), the variable whose record gives the source of the fact
   (`provenance_of`) and the largest number of rows (`limit`).
   The local model reads only the statement of each row. Write it so that it
   can be understood alone. The type of a column is the type of what its
   variable holds: the type of the property, `entity` for an entity, the type
   of the parameter for a blank (`enum` for an enum parameter; such a column
   states its `values`). A decimal column takes its scale from the one
   property it shows; a computed decimal column states `scale`.
4. **List it**: add the name to `operations` in `risk/contract.yaml`. Keep
   the list sorted.
5. **Say what it is for**: one line in `risk/instructions.md`. Use no value
   of the demo data as an example there, and none in a description. These
   texts go to every session of the agent, behind every wall. The file stays
   at or below 2,500 characters.
6. **Add a test question** to `risk/questions.yaml` with `use: [publish_test]`
   and the facts you expect. Take the values from the planted cases of
   `docs/contracts/demo-world.md`. A publish test must expect something: at
   least one fact or a `fact_count`. Every template has a publish test.
7. **See what the generated data give.** The script below prints, for every
   test question, the rows the files of the generators give. An expected
   value must be among them:

   ```
   docker build -f tests/semantics/Dockerfile --target base -t semantics-base .
   docker run --rm --network none -v "$PWD:/repo:ro" -w /repo semantics-base \
     python tests/semantics/generatedworld.py risk
   ```

8. **Run the checks** (below). They tell you what is wrong, one line each.

A template for a total over groups (`aggregate: true`) has more rules
(`generated-layout.md`, 4.4): a `GROUP BY`; a column `group_size` of type
`integer`; no parameter other than `enum` or `boolean`; a subject with a
`label` only; no `provenance_of`; only columns of type `integer`, `decimal`,
`boolean` or `enum`, and an `enum` column states its `values`; the `SELECT`
returns exactly the variables of the columns.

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
then on the platform removes every fact that names it. A text chunk is
removed when ANY entity it references is restricted.

The entities a chunk references are recorded with the chunk (`refs`):

- its subject;
- every entity a placeholder of the text reads (`{heldIn.name}` reads the
  portfolio; `{^relation.property}` reads against the direction of a
  relation);
- every entity on a path of the key `refs` of the chunk profile, at each step
  of the path;
- every entity of the view whose name stands in the filled text as whole
  words (the name net; names shorter than 4 characters are not searched).

So a chunk may name another entity, when the projection says how to reach it:

| Subject of the chunk | The `refs` path it needs | Why |
|---|---|---|
| a holding | `[["ifp:holdsInstrument", "ifp:issuedBy"]]` | the id of a holding holds the id of its instrument, and an instrument stands for its issuer |
| an instrument | `[["ifp:issuedBy"]]` | an instrument stands for its issuer |
| an engagement | `[["ifp:engagesWith"]]` | the summary names the issuer |
| a deal event | `[["ifp:targets"]]` | the headline names the issuer |
| a mandate restriction | `[["ifp:excludesSector"]]` | the wording names the sector node it excludes |

A `refs` path starts at the subject and uses edges of the projection; `^`
before a relation follows it against its direction. The check `chunk_rule`
refuses a profile without its path.

The chunk profiles of the five agents:

| Agent | Profile | Subject | `refs` |
|---|---|---|---|
| `research` | `issuer_profile` | issuer | - |
| `research` | `instrument_profile` | instrument | issuer |
| `research` | `deal_note` | deal event | target issuer |
| `risk` | `holding_summary` | holding | instrument, then issuer |
| `risk` | `instrument_profile` | instrument | issuer |
| `risk` | `portfolio_summary` | portfolio | - |
| `risk` | `fund_summary` | fund | - |
| `client` | `mandate_summary` | mandate | - |
| `client` | `restriction_text` | mandate restriction | excluded sector node |
| `client` | `engagement_note` | engagement | issuer |
| `trading` | `instrument_profile` | instrument | issuer |
| `trading` | `portfolio_summary` | portfolio | - |
| `ops` | `fund_summary` | fund | - |
| `ops` | `regulation_summary` | regulation | - |

A chunk text uses only the properties the contract has for a class, because a
view copies no other. Risk and Trading have only the name of a mandate; the
objective of a mandate, a walled text, is in the Client views only.

### Test questions

- `scopes` lists the views the expected answer holds for.
- `{cell}` and `{CELL}` are replaced by the cell (`eu` / `EU`, `us` / `US`).
- `cells: [eu]` says that an entry holds in one cell only. It is a key of the
  format (`generated-layout.md`, 4.5). It is used where a planted value
  differs between the cells and is not part of an identifier. An entry
  without `cells` holds in both.
- An id has no cell suffix. Two entries share an id only when their `cells`
  do not overlap (`risk-q3` has one entry for each cell).
- A fact says `values` (a value per column), `contains` (a text inside a
  string column) or both. It may add `provenance`: the data product and the
  dates of the fact (`data_product`, `valid_from`, `valid_to`, `known_at`).
  A total has no provenance.
- Write a decimal number as text, with the fixed scale of its property
  (`generated-layout.md`, section 2, "Types"): a weight `"4.5"`, an exposure
  `"0.40"`, a quantity `"104000"`.
- Values are compared by the type of their column: an entity by its id, a
  decimal as a number, a date-time as a moment, every other value as exact
  text.
- An entry has one operation. A question that needs two operations has two
  entries (`research-q3` and `research-q3b`).
- `must_not_contain` lists texts that must appear nowhere in the answer, for
  example the markers of another wall.
- The text and the parameters of a question hold no value of a walled or
  resident record. They are compiled into the routing form, which is in the
  images of both cells. Name a mandate, a portfolio or a regional fund by its
  id ("fund FND-{CELL}-0001"), not by its name. The name of a global record
  (an issuer, a global fund) may stand in a text. Such values belong among
  the expected values only, which stay with the builder
  (`generated-layout.md`, 4.5 and 4.6).
- A question that the demo world names (`docs/contracts/demo-world.md`,
  section 8) keeps the expected values and the count given there. The checks
  compare them.
- Every expected value is one the generators really write. The checks build
  the views from the generated files and run every publish test on them
  (`tests/semantics/test_agents_generated.py`).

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

The contracts now say what the compiler does with these files
(`generated-layout.md`, section 7): a relation attribute is read on the link
node as `ifp:<attribute name>`; a link node carries the record terms, so
`provenance_of` may name it; the provenance pattern and the identity check go
into the outermost group of the query; a total gets the identity check and no
provenance pattern.

*None of this has run: the compiler is not written yet.

## How to run the checks

You need Docker and nothing else. From the root of the repository:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The build fails when a check fails. The last lines name each failed check and
say what to change. `TESTPLAN.md` lists every check.

## Points the contracts closed

The first version of this page listed 19 open points: places where a contract
was silent or where two contracts differed. The contracts were changed, and
every point is closed. Each line names the decision and its id in
`docs/contracts/CHANGES-AFTER-SEMANTICS.md`.

| Point | Decision | Id |
|---|---|---|
| 1. Test questions per cell | `cells` is a key of the format; an entry of the other cell is skipped; ids are the same in both cells | S-09 |
| 2. Chunks and restricted entities | a chunk records every entity it references (`refs`), and is removed when any of them is restricted; the name net adds the entities a text names | S-15, S-79 |
| 3. The slice question | answered by `factor_exposure_changes`; the data product supplies the change | S-07 |
| 4. A total names a walled record | a total names no entity and no record; its columns are numbers, booleans and enums only | S-17, S-77 |
| 5. What `terms.properties` limits | both: what a template reads and what a view copies | S-16 |
| 6. Relation attributes | declared inside the relation, read as `ifp:<name>` on the link node | S-19 |
| 7. Provenance of a link node | a link node has the record terms; `provenance_of` may name it | S-22 |
| 8. Where the compiler adds its patterns | in the outermost group; at most one sub-query, not nested | S-23 |
| 9. Chains, similar-item edges, scores | they have no ontology terms in the first version; no template reads them | S-28 |
| 10. A weight from a relation attribute | allowed: `"suppliesTo.revenueSharePct"` | S-25 |
| 11. How weights combine along a chain | one of `product`, `min`, `max`, `sum`, in both contracts | S-26 |
| 12. The largest chain depth | a platform cap of 4 (`chain_depth_cap`) | S-27 |
| 13. How expected values are compared | by column type: an entity by its id, a decimal as a number | S-12 |
| 14. What a test question can say | `contains` and `provenance` were added; a range, "live", the count outside the view and a fixed time pair are tested with the running stack | S-11 |
| 15. The written form of a decimal | a fixed scale per property (`ifp:scale`) | S-13 |
| 16. The direction of a peer link | a peer pair is two links, one in each direction | S-58 |
| 17. Two templates without a publish test | a macro sensitivity and an engagement are planted; both templates have a publish test | S-14 |
| 18. The texts of the US mandate restrictions | written out in the demo world | S-59 |
| 19. The row budget | a research view stays under 6,000 rows and 300 chunks | S-55 |

## What is still open

- *Nothing here has run against a real view. The checks use rdflib as the
  SPARQL engine, on views built in memory from the generated files. Ontop,
  the builder and the query API come in later branches. `TESTPLAN.md` lists
  the places to try first.
- *The name net finds an entity by its `name` only. A text that names an
  entity by another word, or an entity that is not in the view, is not found
  (`docs/contracts/demo-world.md`, 7.7, says the same).
