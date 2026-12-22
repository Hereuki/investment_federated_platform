# Source files and generated files

Teams write **source** files. The **schema compiler** reads them and writes the **generated**
files under `generated/`. Generated files are committed, never edited by hand, and baked into
images when they are built. Nothing is compiled at run time.

Terms used here:

- **Ontology**: the shared vocabulary - classes (kinds of things), relations (links between
  them) and properties (values). Written in **Turtle**, a text format for such vocabularies.
- **SHACL shape**: a rule saying which properties a class has and of which type. The shapes are
  the one normative schema.
- **FIBO**: the industry-standard finance ontology. Each of our classes links to its FIBO
  equivalent, or says there is none.
- **SPARQL**: the query language for data described by an ontology.
- **Mapping**: the file that tells Ontop which table columns become which ontology terms.
- **Lens**: Ontop's declaration of a view and its keys.
- **ODCS**: Open Data Contract Standard, version 3.2.0 - the format of a data-product contract.

## 1. The folders at a glance

| Folder | Who writes it | What |
|---|---|---|
| `ontology/` | ontology stewards | classes, relations, shapes, stand-in taxonomies |
| `data-products/<family>/<product>/` | data-domain teams | contract, mapping, tags, synthetic generator |
| `agents/<agent>/` | each agent team | semantic contract, projection spec, templates, test questions, instructions |
| `policy/` | platform, reviewed by compliance | rules, walls, wall scopes, role table, purposes, model routing, caps |
| `systems/<system>/` | the system's owner | registration and contract of another internal system |
| `compiler/` | platform | the schema compiler and its tests |
| `generated/` | the compiler | everything in section 7 |

Common rules for source files: UTF-8, LF line endings, YAML 1.2 for `.yaml`. Source files are
**declarative**: no SQL, no code fragments (the only code a team writes is the synthetic
generator and the thin agent layer). Versions are `MAJOR.MINOR.PATCH`.

---

## 2. Ontology

### 2.1 Files

```
ontology/
  ifp.ttl                 header: prefixes, version, annotation properties, platform terms
  instruments/            classes.ttl  shapes.ttl      Security and instruments
  sectors/                classes.ttl  shapes.ttl      Sector hierarchy
  esg/                    classes.ttl  shapes.ttl      ESG framework
  risk/                   classes.ttl  shapes.ttl      Risk factors
  clients/                classes.ttl  shapes.ttl      Clients and mandates
  regulatory/             classes.ttl  shapes.ttl      Regulation
  governance/             classes.ttl  shapes.ttl      Corporate governance
  macro/                  classes.ttl  shapes.ttl      Macro indicators
  taxonomies/             <scheme>.ttl                 stand-in taxonomies (2.5)
```

The eight folders are the eight ontology domains. A term lives in exactly one of them.

### 2.2 Conventions

| Item | Rule |
|---|---|
| Ontology namespace | `ifp:` = `https://ifp.example/ontology#` |
| Entity addresses | `id:` = `https://ifp.example/id/`; an entity is `id:<class in snake_case>/<id>`, for example `id:issuer/ISS-GL-0001` |
| Taxonomy concepts | `tax:` = `https://ifp.example/taxonomy/`; a concept is `tax:<scheme>/<notation>` |
| Version | `owl:versionInfo` on the ontology header in `ifp.ttl` |
| Class name | PascalCase, singular: `ifp:Issuer`, `ifp:FactorExposure` |
| Relation name | camelCase verb phrase, direction from subject to object: `ifp:issuedBy`, `ifp:holdsInstrument` |
| Property name | camelCase noun: `ifp:weightPct`, `ifp:legalName` |
| Entity id | text, 1-64 characters from `A-Z a-z 0-9 . _ -` |
| Label and definition | every term has `rdfs:label` and `skos:definition`, in English |

Every class must carry (the compiler fails without them):

| Annotation | Meaning |
|---|---|
| `ifp:domain "<folder>"` | the ontology domain; must equal the folder the file is in |
| `ifp:coreGraph "<graph>"` | one or more of the eight core graphs: `security_corporate`, `fund_mandate_benchmark`, `people_governance`, `client`, `risk_factor_exposure`, `esg_stewardship`, `supply_chain_peer`, `macro_linkages` |
| **the FIBO link**: `ifp:fiboEquivalent <FIBO address>` **or** `ifp:noFiboEquivalent true` | exactly one of the two |
| `ifp:describesPerson true` | only on classes whose instances describe a natural person; drives per-person encryption in the audit store |

Relations: `a owl:ObjectProperty` with exactly one `rdfs:domain` and one `rdfs:range`. A relation
may carry attributes, each declared as
`ifp:attribute [ ifp:name "revenueSharePct" ; ifp:datatype xsd:decimal ]`.

Shapes: one `sh:NodeShape` per class, named `ifp:<Class>Shape`, with `sh:targetClass`.
A property shape for a value has `sh:path`, `sh:datatype`, `sh:maxCount 1` (always), and may have
`sh:minCount 1`, `sh:pattern`, `sh:minInclusive`, `sh:maxInclusive`, `sh:in`. A value that can
repeat is modelled as a relation, not as a property.

OWL is used only for the class hierarchy (`rdfs:subClassOf`).

Platform terms defined in `ifp.ttl` and mapped by the compiler for every contract (teams do not
declare them):

| Term | Meaning |
|---|---|
| `ifp:Build`, `ifp:buildId`, `ifp:buildProjection`, `ifp:buildWallScope`, `ifp:buildRegion` | the one-row build identity |
| `ifp:recSource`, `ifp:recValidFrom`, `ifp:recValidTo`, `ifp:recKnownAt` | provenance of any entity: its data product and time columns |
| `ifp:Link`, `ifp:linkRelation`, `ifp:linkFrom`, `ifp:linkTo`, `ifp:weight` | a link node, through which a relation's weight and attributes are read |

### 2.3 Example (`ontology/instruments/`)

`classes.ttl`:

```turtle
@prefix ifp:  <https://ifp.example/ontology#> .
@prefix owl:  <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .

ifp:Instrument a owl:Class ;
    rdfs:label "Instrument" ;
    skos:definition "A financial instrument that can be held or traded, such as a share or a bond." ;
    ifp:domain "instruments" ;
    ifp:coreGraph "security_corporate" ;
    ifp:fiboEquivalent <https://spec.edmcouncil.org/fibo/ontology/FBC/FinancialInstruments/FinancialInstruments/FinancialInstrument> .

ifp:Venue a owl:Class ;
    rdfs:label "Venue" ;
    skos:definition "A place where instruments are listed and traded." ;
    ifp:domain "instruments" ;
    ifp:coreGraph "security_corporate" ;
    ifp:noFiboEquivalent true .

ifp:listedOn a owl:ObjectProperty ;
    rdfs:label "listed on" ;
    skos:definition "The instrument is admitted to trading on the venue." ;
    rdfs:domain ifp:Instrument ;
    rdfs:range ifp:Venue .
```

`shapes.ttl`:

```turtle
@prefix ifp: <https://ifp.example/ontology#> .
@prefix sh:  <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

ifp:InstrumentShape a sh:NodeShape ;
    sh:targetClass ifp:Instrument ;
    sh:property [ sh:path ifp:name ;           sh:datatype xsd:string ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ifp:instrumentType ; sh:datatype xsd:string ; sh:minCount 1 ; sh:maxCount 1 ;
                  sh:in ( "equity" "bond" ) ] ;
    sh:property [ sh:path ifp:currency ;       sh:datatype xsd:string ; sh:maxCount 1 ;
                  sh:pattern "^[A-Z]{3}$" ] ;
    sh:property [ sh:path ifp:listedOn ;       sh:class ifp:Venue ] .
```

Each FIBO address must be checked against the published FIBO release when the class is written.

### 2.4 Types

| Shape datatype | Record and build column | In envelopes and JSON | OpenAPI |
|---|---|---|---|
| `xsd:string` | `text` | string | `type: string` |
| `xsd:integer` | `bigint` | integer | `type: integer` |
| `xsd:decimal` | `numeric` | string (`"4.2"`) | `type: string`, `format: decimal` |
| `xsd:boolean` | `boolean` | boolean | `type: boolean` |
| `xsd:date` | `date` | string `YYYY-MM-DD` | `type: string`, `format: date` |
| `xsd:dateTime` | `timestamptz` | string, UTC, `Z` | `type: string`, `format: date-time` |

Names: class `FactorExposure` -> tables `rec.factor_exposure`, `n_factor_exposure`; relation
`issuedBy` -> `rec.rel_issued_by`, `e_issued_by`; property `weightPct` -> column `weight_pct`.

### 2.5 Stand-in taxonomies (`ontology/taxonomies/<scheme>.ttl`)

No taxonomy licence is held. The repository holds only invented schemes with the same structure
as the licensed ones. Format: SKOS in Turtle.

```turtle
@prefix ifp:  <https://ifp.example/ontology#> .
@prefix tax:  <https://ifp.example/taxonomy/> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

tax:sector-standin a skos:ConceptScheme ;
    skos:prefLabel "Stand-in sector hierarchy" ;
    ifp:standInFor "GICS" ;                 # the licensed scheme whose STRUCTURE this copies
    ifp:synthetic true ;
    ifp:conceptClass ifp:SectorNode ;       # concepts become entities of this class
    ifp:levels 4 .

tax:sector-standin/10 a skos:Concept ;
    skos:inScheme tax:sector-standin ; skos:notation "10" ; ifp:level 1 ;
    skos:prefLabel "Stand-in Sector A" .

tax:sector-standin/1010 a skos:Concept ;
    skos:inScheme tax:sector-standin ; skos:notation "1010" ; ifp:level 2 ;
    skos:prefLabel "Stand-in Group A1" ;
    skos:broader tax:sector-standin/10 .
```

Rules: every scheme has `ifp:standInFor`, `ifp:synthetic true` and `ifp:conceptClass`; names and
codes are invented; no text of a licensed scheme may appear. Schemes of the first build:
`sector-standin` (for GICS / ICB), `esg-standin` (SASB), `riskfactor-standin` (Barra),
`regulation-standin`, `macro-standin`. Concepts reach the record tables through a reference data
product like any other row. Membership of an entity in a concept is a dated relation
(for example `ifp:classifiedAs`), because it changes over time.

---

## 3. Data products

### 3.1 Folder

```
data-products/<family>/<product>/
  contract.odcs.yaml     the data contract (ODCS 3.2.0)
  mapping.yaml           source columns -> ontology terms
  product.yaml           wall-tag rule, residency tag, synthetic flag, lineage, targets
  generator.py           the synthetic generator
```

`<family>` is one of the five data-mesh families: `market`, `reference`, `alternative`,
`internal`, `derived`. The product id is `<family>.<product>`, for example `internal.holdings`.

### 3.2 `contract.odcs.yaml`

Standard ODCS 3.2.0. The compiler reads the fields shown; other ODCS fields may be present.

```yaml
apiVersion: v3.2.0
kind: DataContract
id: internal.holdings
name: Mandate holdings
version: 1.0.0
status: active
domain: internal
dataProduct: internal.holdings
description:
  purpose: Positions held in each client mandate's portfolio.
  limitations: Synthetic demo data.
schema:
  - name: holdings
    physicalName: holdings.jsonl
    description: One row per portfolio and instrument and reporting date.
    properties:
      - { name: holding_id,    logicalType: string, required: true, primaryKey: true, primaryKeyPosition: 1 }
      - { name: mandate_id,    logicalType: string, required: true }
      - { name: portfolio_id,  logicalType: string, required: true }
      - { name: instrument_id, logicalType: string, required: true }
      - { name: quantity,      logicalType: number, required: true }
      - { name: weight_pct,    logicalType: number, required: true }
      - { name: valid_from,    logicalType: date,   required: true }
      - { name: reported_at,   logicalType: timestamp, required: true }
    quality:
      - { metric: nullValues, mustBe: 0, description: "no empty holding_id" }
slaProperties:
  - { property: frequency, value: 1, unit: d }
  - { property: latency, value: 24, unit: h }
customProperties:
  - { property: ifpOwner, value: internal-data }
```

### 3.3 `mapping.yaml`

Maps each schema object of the contract to ontology terms. `{column}` inserts a source column.

```yaml
product: internal.holdings
version: 1.0.0
objects:
  holdings:
    time:
      valid_from: valid_from          # source column (required)
      valid_to: null                  # source column or null (= open)
      known_at: reported_at           # required when records_availability is true
    entities:
      - class: ifp:Holding
        id: "{holding_id}"
        properties:
          quantity: quantity          # ontology property: source column
          weightPct: weight_pct
    relations:
      - relation: ifp:heldIn
        from: { class: ifp:Holding,   id: "{holding_id}" }
        to:   { class: ifp:Portfolio, id: "{portfolio_id}", resolve: must_exist }
      - relation: ifp:holdsInstrument
        from: { class: ifp:Holding,    id: "{holding_id}" }
        to:   { class: ifp:Instrument, id: "{instrument_id}", resolve: must_exist }
    series: []                        # for series products, see below
```

`resolve`: `must_exist` (the target entity must already be in the record tables or in the same
batch; otherwise the row is rejected as `unresolved_entity`) or `none`.

A series product fills `series` instead of `entities`:

```yaml
    series:
      - series_id: "EOD-{instrument_id}"
        subject: { class: ifp:Instrument, id: "{instrument_id}", resolve: must_exist }
        kind: eod_close               # eod_close | factor_return | macro_value | trade_price | mandate_mark
        ts: price_date
        value: close
        unit: "{currency}"
```

### 3.4 `product.yaml`

```yaml
product: internal.holdings
family: internal
owner: internal-data
synthetic: true                       # the synthetic flag; false would mean real data
records_availability: true            # the source states when each row became available
residency: { kind: cell }             # the residency tag (rule below)
walls: { kind: column, column: mandate_id, wall_key: mandate }   # the wall-tag rule (below)
core_graphs: [fund_mandate_benchmark]
lineage:
  inputs: []                          # product ids this one is derived from
public_approved_by: null              # needed when family is internal and walls.kind is none
freshness_target_seconds: 86400
quality_target: "0.980"
ingest: { mode: batch }               # batch | stream
```

**Residency tag** - one of:

| Form | Rows get |
|---|---|
| `{ kind: global }` | `GLOBAL` |
| `{ kind: cell }` | the region of the cell that loads them (`EU` or `US`) |
| `{ kind: column, column: <name> }` | the value of that source column; a value that is neither `GLOBAL` nor this cell's region is rejected (`wrong_residency`) |

**Wall-tag rule** - one of:

| Form | Rows get | Strength class |
|---|---|---|
| `{ kind: none }` | `{}` - behind no wall | 0 |
| `{ kind: constant, walls: [RL-EU-01] }` | that set | 1 |
| `{ kind: column, column: <name>, wall_key: mandate \| restricted_list }` | the one wall named in that column; an empty value is rejected (`missing_wall_tag`), an unregistered one too (`unknown_wall`) | 2 |
| `{ kind: rows, column: <name> }` | the set listed in that column (an array), as computed by the producer | 3 |

There is no default. A product without a `walls` rule does not compile.

Rules the compiler and ingestion (EP1) enforce:

1. **A derived product may not be weaker than its inputs.** For every product in
   `lineage.inputs`: an input of class 0 allows any rule; an input of class 1 requires a rule of
   class 1 whose set contains the input's set, or class 2 or 3; an input of class 2 requires
   class 2 with the same `wall_key`, or class 3; an input of class 3 requires class 3. Otherwise
   the product does not compile (`weaker_wall_rule`), and ingestion refuses it with the same code.
2. **An internal product behind no wall needs a named approval**: `family: internal` with
   `walls.kind: none` requires a non-empty `public_approved_by`.
3. A product is registered `synthetic` in the catalog exactly as this file says. A build is
   stamped synthetic only if all its source products are.

### 3.5 `generator.py`

```python
def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write this product's landing files (3.6) into out_dir. Deterministic for a given
    (cell, seed): same input, same bytes. cell and region are None for a global product."""
```

Generators may import only the standard library and the helper package `seedlib` in
`data-products/_lib/`. They read the planted cases and row budgets of `demo-world.md`.

### 3.6 Landing files

What `ref-publish` (global products) and `seed-data-<cell>` (the cell's products) write, and what
`ingest-batch` reads.

```
<landing root>/<product id>/
  <object>.jsonl        one JSON object per line, UTF-8, LF; keys = the contract's property names
  _manifest.json        written last; a folder without it is ignored
```

`_manifest.json`:

```json
{
  "product": "internal.holdings",
  "contract_version": "1.0.0",
  "cell": "eu",
  "seed": 20261221,
  "files": [ { "name": "holdings.jsonl", "rows": 44,
               "sha256": "5d41402abc4b2a76b9719d911017c592ae41e2f5c3a1b0d9e8f7a6b5c4d3e2f1" } ],
  "complete": true
}
```

One line of `holdings.jsonl`:

```json
{"holding_id":"HLD-PRT-EU-M001-INS-GL-0001","mandate_id":"M-EU-001","portfolio_id":"PRT-EU-M001","instrument_id":"INS-GL-0001","quantity":12500,"weight_pct":"3.1","valid_from":"2026-09-30","reported_at":"2026-09-30T18:00:00Z"}
```

Decimal values are written as strings (so no precision is lost); whole numbers may be JSON
numbers. Landing roots, as the reader `ingest-batch-<cell>` mounts them: `/landing/global`
(volume `global-ref`) and `/landing/cell` (volume `<cell>-landing`). The two writers each see
their own volume at `/landing` (`SEED_OUT_DIR` in `topology.yaml`): `ref-publish` writes the
root of `global-ref`, `seed-data-<cell>` the root of `<cell>-landing`. So the layout above is
relative to a landing root, whatever its mount path.

A writer leaves one file of its own in the root, `_seed.json`, written last of all:
`{"version": 1, "scope": "global" or "cell", "cell": "<cell>" or null, "seed": 20261221,
"products": ["<product id>", ...], "rows": <integer>, "complete": true}`. A second run with the
same values skips the work. A root marked complete with another seed, scope or list of
products is refused with a plain line that says to reset the volumes; it is never taken for
filled. The reader looks at product folders only and ignores this file.

---

## 4. Agents

### 4.1 Folder

```
agents/<agent>/
  contract.yaml          the semantic contract
  projection.yaml        the projection spec
  templates/<operation>.rq     the query template (SPARQL)
  templates/<operation>.yaml   its parameters and result
  questions.yaml         test questions with expected answers
  instructions.md        the agent's registered instructions
  agent.yaml             the thin team layer's settings
  Dockerfile             FROM ifp/agent-runtime; copies the generated files of this agent
agents/_runtime/         the platform-owned agent runtime
```

`<agent>` is `research`, `risk`, `client`, `trading` or `ops`.

### 4.2 `contract.yaml` - the semantic contract

```yaml
contract: risk
version: 1.0.0
owner: risk-team
caller: { kind: agent, agent: risk }
projection: risk
surface: rest                         # rest | mcp - which surface this agent uses
purpose: risk_oversight               # one id from policy/purposes.yaml
terms:
  classes: [ifp:Portfolio, ifp:Holding, ifp:Instrument, ifp:Issuer, ifp:Fund,
            ifp:RiskFactor, ifp:FactorExposure, ifp:Benchmark]
  relations: [ifp:heldIn, ifp:holdsInstrument, ifp:issuedBy, ifp:hasPortfolio,
              ifp:exposureOf, ifp:toFactor, ifp:benchmarkedAgainst]
  properties: {}                      # class -> list of properties; a class not listed = all its properties
operations: [fund_holding_weight, holding_totals, portfolio_factor_exposures, portfolio_overview]
platform_operations: [semantic_search, series_at, catalog_lookup, request_build]
guarantees:
  max_build_age_hours: 168            # a staler build is refused, not served
  min_quality_score: "0.900"          # a source below it is flagged in every fact's provenance
```

`platform_operations` may list `semantic_search`, `series_at`, `latest_value`, `catalog_lookup`,
`request_build`.

### 4.3 `projection.yaml` - the projection spec

Declarative; the builder runs it. A new algorithm needs a platform release.

```yaml
projection: risk
version: 1.0.0
row_cap: 20000                        # at most the platform cap (policy/caps.yaml)
nodes:
  - { class: ifp:Portfolio }
  - { class: ifp:Holding }
  - { class: ifp:Instrument }
  - { class: ifp:Issuer }
  - { class: ifp:Fund }
  - { class: ifp:RiskFactor }
  - { class: ifp:FactorExposure }
  - { class: ifp:Benchmark }
edges:
  - { relation: ifp:heldIn,          weight: { kind: constant, value: "1.0" } }
  - { relation: ifp:holdsInstrument, weight: { kind: attribute, source: "Holding.weightPct", scale: "0.01" } }
  - { relation: ifp:issuedBy,        weight: { kind: constant, value: "1.0" } }
chains:                               # relation chains and their depths (set per chain by the team)
  - name: portfolio_issuer
    path: ["^ifp:heldIn", "ifp:holdsInstrument", "ifp:issuedBy"]   # ^ = against the direction
    depth: 3                          # number of steps precomputed; table reach_portfolio_issuer
    combine: product                  # how weights combine along the path: product | min | sum
derived_edges:
  - name: similar_portfolio           # table d_similar_portfolio
    algorithm: jaccard                # jaccard | cosine | shared_neighbours
    between: ifp:Portfolio
    via: portfolio_issuer
    top_k: 5
scores:
  - { metric: pagerank, nodes: [ifp:Issuer], edges: [ifp:issuedBy, ifp:holdsInstrument] }
    # metric: pagerank | degree | community
chunks:
  - profile: holding_summary          # per-agent chunk text over the one shared embedding model
    subject: ifp:Holding
    text: "{heldIn.name} holds {holdsInstrument.name}: weight {weightPct} percent, quantity {quantity}."
series:
  - { kind: eod_close, subjects: ifp:Instrument, window_days: 30 }
extraction:
  enabled: false                      # relationship extraction by a model: designed, switched off
```

The wall scope, region and time pair are NOT in the spec: the builder applies them first, from
the build request.

### 4.4 Query templates

A template is a pair of files with the same base name; the base name is the operation name
(snake_case).

`templates/fund_holding_weight.rq` - SPARQL written in ontology terms:

```sparql
PREFIX ifp: <https://ifp.example/ontology#>
SELECT ?holding ?fund ?fund_name ?instrument ?instrument_name ?weight_pct
WHERE {
  ?_p_fund       a ifp:Fund ; ifp:name ?fund_name ; ifp:hasPortfolio ?portfolio .
  ?holding       a ifp:Holding ; ifp:heldIn ?portfolio ;
                 ifp:holdsInstrument ?_p_instrument ; ifp:weightPct ?weight_pct .
  ?_p_instrument ifp:name ?instrument_name .
  BIND (?_p_fund AS ?fund)
  BIND (?_p_instrument AS ?instrument)
}
```

Rules for the `.rq` file:

- `SELECT` (or `ASK`) only. No property paths of unknown length (`*`, `+`, `?`). No `SERVICE`.
- A typed blank is a variable named `?_p_<parameter>`. It is the ONLY way to pass a value in.
- Only terms listed in the contract.
- Teams do not write the build-identity check or the provenance pattern: the compiler inserts
  both (section 7.5).

`templates/fund_holding_weight.yaml`:

```yaml
operation: fund_holding_weight
version: 1.0.0
summary: Weight of one instrument in one fund's portfolio.
description: >-
  Returns the weight (percent of portfolio value) of the given instrument in the given fund,
  as of the view's time pair.
parameters:
  - { name: fund,       type: entity, class: ifp:Fund,       required: true,
      description: "Fund id, for example FND-GL-0001" }
  - { name: instrument, type: entity, class: ifp:Instrument, required: true,
      description: "Instrument id, for example INS-GL-0003" }
result:
  subject: { var: holding, class: ifp:Holding, label: "{fund_name} / {instrument_name}" }
  columns:
    - { name: fund,       var: fund,       type: entity }
    - { name: instrument, var: instrument, type: entity }
    - { name: weight_pct, var: weight_pct, type: decimal }
  statement: "{fund_name} holds {instrument_name} at a weight of {weight_pct}%."
  provenance_of: holding              # the variable whose row gives the fact's provenance
  limit: 100
aggregate: false                      # true = totals over groups; usable across regions
```

Parameter types and their encoders (the compiler names the encoder; the query API runs it):

| `type` | Accepts | Written into the SPARQL as | Refused when |
|---|---|---|---|
| `entity` | an entity id | `<https://ifp.example/id/<class>/<id>>` | not 1-64 characters of `A-Z a-z 0-9 . _ -` |
| `string` | text up to `max_length` (default 200) | a double-quoted literal with `\`, `"`, line breaks and control characters escaped | too long, or contains a character below U+0020 other than tab |
| `integer` | a JSON integer | `"<n>"^^xsd:integer` | not an integer, or outside `minimum` / `maximum` |
| `decimal` | a string matching `^-?\d{1,18}(\.\d{1,8})?$` | `"<n>"^^xsd:decimal` | no match |
| `date` | `YYYY-MM-DD` | `"<d>"^^xsd:date` | not a real date |
| `dateTime` | UTC timestamp with `Z` | `"<t>"^^xsd:dateTime` | wrong form |
| `boolean` | JSON boolean | `true` / `false` | - |
| `enum` | one of `values` | a double-quoted literal | not in the list |

A refused value is 422 `validation_failed`; the query is never built.

**Rules for a template with `aggregate: true`** (a total over groups; the only kind of answer
that may cross regions):

- `result.columns` holds a column named `group_size` of type `integer`: the number of
  underlying records in that row's group. The query API drops every row whose `group_size` is
  below `caps.xregion_min_group_size` and never returns the column's records themselves.
- Every parameter has type `enum` or `boolean`. A free value (an id, a number, a date) would let
  a caller narrow a group to one record, or subtract two totals to find one.
- The compiler refuses a template that breaks either rule (`aggregate_rule`, section 8).

### 4.5 `questions.yaml` - test questions with expected answers

Used three ways: as publish tests of a standing build, as examples for automatic routing, and as
suggested questions on the Ask screen. `{cell}` and `{CELL}` are replaced by the cell.

```yaml
agent: risk
questions:
  - id: risk-q2
    question: "What is the weight of Cobalt Semiconductors in the Aurora Global Equity Fund?"
    scopes: [m001, m002]              # wall scope slugs the expectation holds for
    time: latest
    use: [publish_test, routing, suggestion]
    expect:
      operation: fund_holding_weight
      parameters: { fund: FND-GL-0001, instrument: INS-GL-0003 }
      facts:
        - values: { weight_pct: "4.5" }
      fact_count: 1
      must_not_contain: ["WALLMARK-M{CELL}002-"]   # checked only in scope m001
```

`expect.facts` lists values every answer must contain; `fact_count` (optional) the exact number
of facts; `must_not_contain` strings that may appear nowhere in the envelopes.

### 4.6 `instructions.md` and `agent.yaml`

`instructions.md` is the text given to the model as the agent's instructions. It is registered:
the gateway accepts only the text whose hash is in the release (7.9).

```yaml
# agent.yaml
agent: risk
display_name: Risk agent
description: Holdings, factor exposures, benchmarks and macro links of a mandate.
max_steps: 6                          # model steps per run
answer: { citations: required, language: en }
```

---

## 5. Policy

```
policy/
  walls.yaml             the registered walls of each cell
  wall_scopes.yaml       named wall scopes and the standing builds
  role_agents.yaml       job role -> agents
  purposes.yaml          purposes
  model_routing.yaml     the model routing table
  caps.yaml              platform caps
  rego/                  OPA rules: session.rego, query.rego, model.rego, build.rego,
                         system_authz.rego, and one <name>_test.rego per file
```

`walls.yaml`:

```yaml
walls:
  - { id: M-EU-001, kind: mandate,         cell: eu, label: "Mandate M-EU-001" }
  - { id: M-EU-002, kind: mandate,         cell: eu, label: "Mandate M-EU-002" }
  - { id: RL-EU-01, kind: restricted_list, cell: eu, label: "Restricted list RL-EU-01" }
  - { id: M-US-001, kind: mandate,         cell: us, label: "Mandate M-US-001" }
  - { id: M-US-002, kind: mandate,         cell: us, label: "Mandate M-US-002" }
  - { id: RL-US-01, kind: restricted_list, cell: us, label: "Restricted list RL-US-01" }
```

`wall_scopes.yaml`:

```yaml
scopes:
  - { id: eu-public, slug: public, cell: eu, region: EU, walls: [],         label: "Public (EU)" }
  - { id: eu-m001,   slug: m001,   cell: eu, region: EU, walls: [M-EU-001], label: "Mandate M-EU-001 (EU)" }
  - { id: eu-m002,   slug: m002,   cell: eu, region: EU, walls: [M-EU-002], label: "Mandate M-EU-002 (EU)" }
  - { id: eu-rl01,   slug: rl01,   cell: eu, region: EU, walls: [RL-EU-01], label: "Restricted list RL-EU-01 (EU)" }
  - { id: eu-all,    slug: all,    cell: eu, region: EU, all_walls: true,   label: "All walls (EU)" }
  # ... the same five for us
standing_builds:                      # agent x scope slug, the same in every cell
  - { agent: research, scope: public }
  - { agent: research, scope: rl01 }
  - { agent: risk,     scope: m001 }
  - { agent: risk,     scope: m002 }
  - { agent: client,   scope: m001 }
  - { agent: client,   scope: m002 }
  - { agent: trading,  scope: m001 }
  - { agent: ops,      scope: public }
```

A wall scope is a set of walls: a row is visible in it only if every wall of the row is in the
set. "Public" means "behind no wall", not "published to the world". A working context, as a
person sees it, is one wall scope; its id is the context id.

`role_agents.yaml` (the first agent listed is the default for automatic routing):

```yaml
roles:
  research-analyst:   { agents: [research] }
  risk-analyst:       { agents: [risk, research] }
  client-manager:     { agents: [client] }
  trader:             { agents: [trading, research] }
  ops-analyst:        { agents: [ops] }
  data-steward:       { agents: [ops], steward: true }
  compliance-officer: { agents: [ops], steward: true, oversight: true, all_walls: true }
```

`purposes.yaml`:

```yaml
purposes:
  - { id: investment_research,    for: { agent: research } }
  - { id: risk_oversight,         for: { agent: risk } }
  - { id: client_service,         for: { agent: client } }
  - { id: trading,                for: { agent: trading } }
  - { id: operations,             for: { agent: ops } }
  - { id: stewardship,            for: { session_kind: steward, role: data-steward } }
  - { id: compliance_oversight,   for: { session_kind: steward, role: compliance-officer } }
  - { id: system_integration,     for: { session_kind: system } }
  - { id: build_verification,     for: { session_kind: build_test } }
  - { id: cross_region_aggregate, for: { session_kind: xregion } }
```

`model_routing.yaml` (the first matching rule decides which routes are permitted; `prefer` picks
among the permitted routes that are available):

```yaml
routes:
  local:  { plan_mode: guided }       # the model inside the cell (or the stub)
  hosted: { plan_mode: model }        # the hosted API; available only when a key is set
rules:
  - id: walled-or-resident
    when: { any_of: [session_walled, data_resident], not_all: [data_synthetic, cell_synthetic_demo] }
    permit: [local]
  - id: walled-or-resident-synthetic-demo
    when: { any_of: [session_walled, data_resident], all_of: [data_synthetic, cell_synthetic_demo] }
    permit: [local, hosted]
  - id: public-global
    when: {}
    permit: [local, hosted]
prefer: [hosted, local]
on_none: refuse                       # error no_model_permitted
```

Inputs: `session_walled` = the session's `walls` is not empty or `all_walls` is true;
`data_resident` / `data_synthetic` = the `resident` / `synthetic` stamp of the build (before the
question is sent) and of every envelope (during the run); `cell_synthetic_demo` = the cell
setting (`eu`: false, `us`: true).

`caps.yaml`:

```yaml
build_row_cap: 50000
slots_per_cell: 10
requested_builds_per_person_per_day: 3
requested_build_ttl_hours: 24
session_ttl_seconds: 600
xregion_min_group_size: 5                 # a total over fewer records is never returned
xregion_sessions_per_person_per_day: 20   # cross-region sessions one person may open in this cell per day
xregion_queries_per_session: 3            # totals one cross-region session may ask for
```

These eight numbers have one source: this file. Services read them from
`generated/policy/data.json` (`caps`), never from a setting of their own.

---

## 6. Systems (`systems/<system>/`)

Another internal system that may call the query API (dashboards, notebooks, applications).

```
systems/<system>/
  registration.yaml
  contract.yaml
  public_key.pem         optional: the system's own Ed25519 public key (tokens.md, 1.4)
```

`registration.yaml`:

```yaml
system: sample-dashboard
display_name: Sample dashboard
owner: platform
cells: [eu, us]
keycloak_client: sys-sample-dashboard
identity: sys-sample-dashboard        # the iss of its service assertions
wall_scope: public                    # first build: "no wall" only
purpose: system_integration
approved_by: { platform: demo-approval-0001, compliance: demo-approval-0002 }
```

`contract.yaml` - like an agent contract, but it reuses an existing projection and may list only
operations of that projection's own contract:

```yaml
contract: sys-sample-dashboard
version: 1.0.0
owner: platform
caller: { kind: system, system: sample-dashboard }
projection: ops                       # reads the ops builds of scope <cell>-public
surface: rest
purpose: system_integration
operations: [funds_by_domicile, fund_regulation]
platform_operations: []
guarantees: { max_build_age_hours: 168, min_quality_score: "0.900" }
```

---

## 7. Generated files

### 7.1 Layout

```
generated/
  release.json                              the release fingerprint (7.9)
  db/record/NNNN_<name>.sql                 record-table migrations (7.2)
  db/record/manifest.json                   which term is created by which migration
  ontop/<contract>/mapping.obda             the Ontop mapping of one contract (7.3)
  ontop/<contract>/ontology.ttl             the class hierarchy Ontop loads
  ontop/steward/mapping.obda                the steward mapping over the stw views
  ontop/steward/lenses.json                 the steward lenses (7.3)
  ontop/steward/ontology.ttl
  openapi/<contract>.openapi.json           one OpenAPI 3.1 document per contract (7.4)
  mcp/<contract>.tools.json                 the same operations as an MCP tool list (7.4)
  templates/<contract>/<operation>.json     compiled templates (7.5)
  templates/_platform/identity_probe.json   the build-identity probe
  contracts/<contract>.json                 the compiled semantic contract (7.10)
  instructions/<agent>.md                   copy of the registered instructions
  questions/<agent>.json                    compiled test questions
  builder/<projection>.plan.json            what the builder copies and computes (7.6)
  ingest/<product>.plan.json                compiled mapping and tag rules (7.6)
  checks/<product>.checks.json              data checks (7.7)
  catalog/products.json  glossary.json      what ingestion registers in the catalog (7.11)
  taxonomies/<scheme>.json                  flat concept lists for the generators
  policy/bundle/                            the OPA bundle (7.8)
  policy/data.json                          the same policy data for Python services
```

`<contract>` is each agent contract (`research`, `risk`, `client`, `trading`, `ops`) and each
system contract (`sys-sample-dashboard`).

Which image holds what (copied at image build):

| Image | Holds |
|---|---|
| `ifp/ontop` | `ontop/` |
| `ifp/opa` | `policy/bundle/` |
| `ifp/query-api` | `templates/`, `contracts/`, `openapi/`, `mcp/`, `policy/data.json`, `release.json` |
| `ifp/llm-gateway` | `contracts/`, `instructions/`, `mcp/`, `policy/data.json`, `release.json` |
| `ifp/agent-<agent>` | that agent's `contracts/`, `mcp/`, `openapi/`, `instructions/`, `questions/` |
| `ifp/ask-service` | `contracts/`, `questions/`, `policy/data.json`, `release.json` |
| `ifp/session-service`, `ifp/oversight-service`, `ifp/registry-api` | `policy/data.json`, `contracts/`, `release.json` |
| `ifp/projection-builder` | `builder/`, `templates/`, `questions/`, `contracts/`, `policy/data.json`, `release.json` |
| `ifp/first-builds` | `policy/data.json`, `contracts/`, `release.json` |
| `ifp/ingest` | `db/record/`, `ingest/`, `checks/`, `catalog/`, `policy/data.json`, `release.json` |
| `ifp/tick-ingest` | `ingest/market.ticks.plan.json`, `checks/market.ticks.checks.json`, `policy/data.json`, `release.json` |
| `ifp/catalog-api`, `ifp/audit-service` | `release.json` |
| `ifp/xregion-broker` | `policy/data.json`, `release.json` |
| `ifp/welcome` | `policy/data.json` |
| `ifp/portal` | nothing generated (it asks `ask-service` for everything it shows) |
| `ifp/seed-data` | `taxonomies/`, and the `data-products/` generators |
| `ifp/keys-init` | `systems/*/registration.yaml` and any `public_key.pem` |

Images that are not in this table hold nothing from `generated/`. A service without a route to
`audit-service` (the portal, the agents, the Ontop supervisors, `first-builds`, `tick-replay`,
`welcome`) does not write the audit event `release.loaded`; it logs the release hash on its own
standard output instead.

`ifp/query-api` and `ifp/projection-builder` both fill compiled templates (7.5). They use the
same routine, `ifp_common.templates.fill(template, parameters, platform_values)`, so a question
publish test run by the builder builds exactly the query the query API would build.

All generated JSON is written with sorted keys, two-space indentation, LF, a final newline, and
no timestamps.

### 7.2 Record-table migrations (`generated/db/record/`)

Plain SQL files, applied in order by `ingest-batch` as `record_owner`
(`ifp_common.migrate.apply_migrations`).

| File | Holds |
|---|---|
| `0001_ctl.sql` | `ctl` tables, `ctl.enforce_tags()`, `ctl.forbid_change()`, `ctl.count_outside_scope()`, grants |
| `0002_rec_tables.sql` | every `rec` table of ontology 1.0.0 with its indexes, triggers and policies (the pattern of `data-model.md`, 2.3-2.5) |
| `0003_ts_tables.sql` | `ts.series_value`, `ts.tick`, their partitions, triggers and policies |
| `0004_quarantine.sql` | `quarantine.rejected_record` |
| `0005_stw_views.sql` | the steward views |
| `0006_...` and later | additions made by later ontology versions |

Rule: **additive only**. A released file never changes. A new class, relation or property becomes
a new file (`CREATE TABLE` or `ALTER TABLE ... ADD COLUMN`, plus `CREATE OR REPLACE VIEW` for its
steward view). `manifest.json` records which term each file created, so that regenerating gives
the same files. A change that is not additive (rename, removal, change of type) does not
compile (`breaking_ontology_change`); in this build the only way through it is a new term and a
reset of the volumes.

`manifest.json`:

```json
{
  "ontology_version": "1.0.0",
  "migrations": [
    { "file": "0002_rec_tables.sql", "sha256": "...", "creates": ["ifp:Holding", "ifp:heldIn", "ifp:Holding.weightPct"] }
  ]
}
```

### 7.3 Ontop mappings and steward lenses

**Format: Ontop's native mapping language (`.obda`)**, one file per contract. It maps the build
tables of the contract's projection, restricted to the contract's terms, plus the platform terms.
The token `__BUILD_SCHEMA__` stands for the build's schema; the slot's supervisor replaces it
when it is assigned a build.

```
[PrefixDeclaration]
ifp:    https://ifp.example/ontology#
id:     https://ifp.example/id/
xsd:    http://www.w3.org/2001/XMLSchema#

[MappingDeclaration] @collection [[
mappingId   build_identity
target      id:build/{build_id} a ifp:Build ; ifp:buildId {build_id}^^xsd:string ; ifp:buildProjection {projection}^^xsd:string ; ifp:buildWallScope {wall_scope}^^xsd:string ; ifp:buildRegion {region}^^xsd:string .
source      SELECT build_id, projection, wall_scope, region FROM "__BUILD_SCHEMA__"."build_identity"

mappingId   n_holding
target      id:holding/{id} a ifp:Holding ; ifp:quantity {quantity}^^xsd:decimal ; ifp:weightPct {weight_pct}^^xsd:decimal ; ifp:recSource {source}^^xsd:string ; ifp:recValidFrom {valid_from}^^xsd:date ; ifp:recKnownAt {known_at}^^xsd:dateTime .
source      SELECT id, quantity, weight_pct, source, valid_from, known_at FROM "__BUILD_SCHEMA__"."n_holding"

mappingId   n_holding_valid_to
target      id:holding/{id} ifp:recValidTo {valid_to}^^xsd:date .
source      SELECT id, valid_to FROM "__BUILD_SCHEMA__"."n_holding" WHERE valid_to IS NOT NULL

mappingId   e_holds_instrument
target      id:holding/{src_id} ifp:holdsInstrument id:instrument/{dst_id} .
source      SELECT src_id, dst_id FROM "__BUILD_SCHEMA__"."e_holds_instrument"

mappingId   e_holds_instrument_link
target      id:link/holds_instrument/{src_id}/{dst_id} a ifp:Link ; ifp:linkRelation ifp:holdsInstrument ; ifp:linkFrom id:holding/{src_id} ; ifp:linkTo id:instrument/{dst_id} ; ifp:weight {weight}^^xsd:double .
source      SELECT src_id, dst_id, weight FROM "__BUILD_SCHEMA__"."e_holds_instrument"
]]
```

Build tables are real tables with real keys, so the per-contract mappings need **no lenses**.

The steward mapping (`ontop/steward/mapping.obda`) has the same targets over the views of schema
`stw` (all classes and relations, no build identity). Views give Ontop no keys, so the compiler
emits `ontop/steward/lenses.json` in Ontop's lens format, one lens per view:

```json
{
  "relations": [
    {
      "name": ["\"stwl\"", "\"holding\""],
      "base": ["\"stw\"", "\"holding\""],
      "type": "BasicLens",
      "uniqueConstraints": { "added": [ { "name": "holding_uq", "determinants": ["\"id\""] } ] },
      "nonNullConstraints": { "added": ["\"id\"", "\"source\"", "\"valid_from\"", "\"known_at\""] }
    }
  ]
}
```

The steward mapping reads the lenses (`"stwl"."holding"`), not the views directly. Each declared
key is also a data check of the steward slice. `ontop-steward` and `ontop-steward-allwalls` use
the same mapping and lenses; they differ only in the database role they sign in with.

### 7.4 OpenAPI document and MCP tool list

One OpenAPI 3.1 document per contract, served only to that contract's caller. One path per
operation: `POST /v1/<contract>/<operation>`. The request body holds the parameters; the answer
is a signed envelope.

```json
{
  "openapi": "3.1.0",
  "info": { "title": "IFP query API - contract risk", "version": "1.0.0" },
  "paths": {
    "/v1/risk/fund_holding_weight": {
      "post": {
        "operationId": "fund_holding_weight",
        "summary": "Weight of one instrument in one fund's portfolio.",
        "requestBody": { "required": true, "content": { "application/json": { "schema": {
          "type": "object", "additionalProperties": false, "required": ["fund", "instrument"],
          "properties": {
            "fund": { "type": "string", "pattern": "^[A-Za-z0-9._-]{1,64}$", "description": "Fund id, for example FND-GL-0001" },
            "instrument": { "type": "string", "pattern": "^[A-Za-z0-9._-]{1,64}$", "description": "Instrument id, for example INS-GL-0003" }
          } } } } },
        "responses": {
          "200": { "description": "A signed envelope.", "content": { "application/json": { "schema": { "$ref": "#/components/schemas/Envelope" } } } },
          "default": { "description": "A refusal or an error.", "content": { "application/json": { "schema": { "$ref": "#/components/schemas/Error" } } } }
        }
      }
    }
  },
  "components": { "schemas": { "Envelope": { "type": "object" }, "Error": { "type": "object" } } }
}
```

(`Envelope` and `Error` are written out in full by the compiler from `tokens.md`, section 4, and
the error shape in `README.md`.)

The MCP tool list of the same contract, served at `/mcp/<contract>`:

```json
{
  "contract": "risk",
  "version": "1.0.0",
  "tools": [
    {
      "name": "fund_holding_weight",
      "description": "Weight of one instrument in one fund's portfolio. Returns the weight (percent of portfolio value) of the given instrument in the given fund, as of the view's time pair.",
      "inputSchema": {
        "type": "object", "additionalProperties": false, "required": ["fund", "instrument"],
        "properties": {
          "fund": { "type": "string", "pattern": "^[A-Za-z0-9._-]{1,64}$", "description": "Fund id, for example FND-GL-0001" },
          "instrument": { "type": "string", "pattern": "^[A-Za-z0-9._-]{1,64}$", "description": "Instrument id, for example INS-GL-0003" }
        }
      }
    }
  ]
}
```

Rule: for every contract the set of OpenAPI `operationId`s equals the set of MCP tool names, and
each pair has the same input schema. The compiler fails otherwise, and a test checks it again.
Platform operations in the contract appear in both lists under their own names.

**Cross-region form of an aggregate operation.** For every operation with `aggregate: true` the
compiler writes a second entry in both lists:

| Thing | Name |
|---|---|
| OpenAPI path | `POST /v1/<contract>/<operation>/other-region` |
| OpenAPI `operationId` and MCP tool name | `<operation>__other_region` (two underscores) |
| `operation.name` in the envelope it returns | `<operation>/other-region` |
| `operation.contract` in the envelope | `<contract>` |

The input schema is the one of `<operation>`. A reader that compares a tool call with the
envelope it produced (`api/llm-gateway.md`, 6.4) maps the tool name to the envelope name by
replacing a final `__other_region` with `/other-region`. No operation name may itself end in
`__other_region` (`aggregate_rule`).

### 7.5 Compiled templates

`generated/templates/<contract>/<operation>.json` - what the query API loads. The compiler has:

1. checked the SPARQL (it parses; only contract terms; no forbidden constructs; every
   `?_p_<name>` is a declared parameter and every declared parameter is used);
2. replaced each `?_p_<name>` by a slot `{{name}}` and named its encoder;
3. **inserted the build-identity check** (the four `{{_...}}` slots, filled by the query API from
   the session token and the registry, never from the request). A template without it cannot be
   produced;
4. inserted the provenance pattern for `provenance_of`.

```json
{
  "contract": "risk",
  "operation": "fund_holding_weight",
  "version": "1.0.0",
  "kind": "graph",
  "aggregate": false,
  "identity_check": true,
  "parameters": [
    { "name": "fund", "encoder": "entity", "class": "fund", "required": true },
    { "name": "instrument", "encoder": "entity", "class": "instrument", "required": true }
  ],
  "platform_slots": ["_build_id", "_projection", "_wall_scope", "_region"],
  "sparql": "PREFIX ifp: <https://ifp.example/ontology#>\nSELECT ?holding ?fund ?fund_name ?instrument ?instrument_name ?weight_pct ?_prov_source ?_prov_valid_from ?_prov_valid_to ?_prov_known_at\nWHERE {\n  ?_build a ifp:Build ; ifp:buildId {{_build_id}} ; ifp:buildProjection {{_projection}} ; ifp:buildWallScope {{_wall_scope}} ; ifp:buildRegion {{_region}} .\n  {{fund}} a ifp:Fund ; ifp:name ?fund_name ; ifp:hasPortfolio ?portfolio .\n  ?holding a ifp:Holding ; ifp:heldIn ?portfolio ; ifp:holdsInstrument {{instrument}} ; ifp:weightPct ?weight_pct .\n  {{instrument}} ifp:name ?instrument_name .\n  BIND ({{fund}} AS ?fund)\n  BIND ({{instrument}} AS ?instrument)\n  ?holding ifp:recSource ?_prov_source ; ifp:recValidFrom ?_prov_valid_from ; ifp:recKnownAt ?_prov_known_at .\n  OPTIONAL { ?holding ifp:recValidTo ?_prov_valid_to }\n}\nLIMIT 101",
  "result": {
    "subject": { "var": "holding", "class": "ifp:Holding", "label": "{fund_name} / {instrument_name}" },
    "columns": [
      { "name": "fund", "var": "fund", "type": "entity" },
      { "name": "instrument", "var": "instrument", "type": "entity" },
      { "name": "weight_pct", "var": "weight_pct", "type": "decimal" }
    ],
    "statement": "{fund_name} holds {instrument_name} at a weight of {weight_pct}%.",
    "limit": 100
  },
  "source_sha256": "sha256:0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0"
}
```

Platform slots are encoded as `string`. `LIMIT` is `limit + 1`, so the query API can set
`truncated`.

**The reserved fall-back: `translated_sql`.** The owner accepted Ontop and asked to keep
"translate at build time" as a fall-back. A compiled graph template may therefore carry one more
member, written when the compiler is run with `--translate` (it asks Ontop, in its development
mode inside the compiler's test image, for the SQL of the template and stores the result):

```json
"translated_sql": {
  "sql": "SELECT h.id AS holding, ... FROM n_holding h JOIN build_identity b ON b.build_id = $1 AND b.projection = $2 AND b.wall_scope = $3 AND b.region = $4 WHERE f.id = $5 AND i.id = $6 LIMIT 101",
  "parameters": ["_build_id", "_projection", "_wall_scope", "_region", "fund", "instrument"],
  "columns": ["holding", "fund", "fund_name", "instrument", "instrument_name", "weight_pct", "_prov_source", "_prov_valid_from", "_prov_valid_to", "_prov_known_at"],
  "ontop_version": "5.5.0"
}
```

| Field | Meaning |
|---|---|
| `sql` | one PostgreSQL `SELECT` with positional parameters `$1`...; table names are unqualified, so the reader's `search_path` (the build schema) decides the build. It keeps the build-identity join: no row comes back from a wrong build |
| `parameters` | the slot name bound to each `$n`, in order. Values are bound, never pasted into the text |
| `columns` | the result columns, named as the SPARQL variables, in the same order |
| `ontop_version` | the Ontop version that produced the SQL |

The member is optional; a template without it works only with the engine `ontop`. Which engine
runs is the query API's setting `QUERY_ENGINE` (`api/query-api.md`). The committed release has
the member for at least `risk/fund_holding_weight`, so the equivalence test of the query API can
run. A release that sets `QUERY_ENGINE=translated_sql` must have it for every graph template
(the query API refuses to start otherwise).

`generated/templates/_platform/identity_probe.json` - run by the query API before every
operation, including vector search and series reads:

```json
{
  "operation": "_identity_probe",
  "platform_slots": ["_build_id", "_projection", "_wall_scope", "_region"],
  "sparql": "PREFIX ifp: <https://ifp.example/ontology#>\nASK { ?_build a ifp:Build ; ifp:buildId {{_build_id}} ; ifp:buildProjection {{_projection}} ; ifp:buildWallScope {{_wall_scope}} ; ifp:buildRegion {{_region}} . }",
  "sql": "SELECT build_id, projection, wall_scope, region FROM build_identity"
}
```

The SPARQL form goes through the slot; the SQL form is used on the query API's own connection as
the build's reader (whose `search_path` is the build schema). A mismatch is a refusal,
409 `build_identity_mismatch`, with an alarm - never an empty answer.

### 7.6 Plans for the builder and for ingestion

`generated/builder/<projection>.plan.json` - the projection spec made concrete: the record tables
to select from, the build tables to create (names, columns, types, keys), the lineage (source
products), and the weighting, chain, derived-edge, score, chunk and series steps.

```json
{
  "projection": "risk",
  "version": "1.0.0",
  "row_cap": 20000,
  "sources": ["internal.holdings", "internal.mandates", "reference.fund_holdings", "reference.security_master"],
  "nodes": [
    { "class": "ifp:Holding", "record_table": "rec.holding", "build_table": "n_holding",
      "columns": [ { "name": "quantity", "type": "numeric" }, { "name": "weight_pct", "type": "numeric" } ] }
  ],
  "edges": [
    { "relation": "ifp:holdsInstrument", "record_table": "rec.rel_holds_instrument", "build_table": "e_holds_instrument",
      "from": "n_holding", "to": "n_instrument",
      "weight": { "kind": "attribute", "table": "n_holding", "column": "weight_pct", "scale": "0.01" } }
  ],
  "chains": [ { "name": "portfolio_issuer", "table": "reach_portfolio_issuer", "depth": 3, "combine": "product",
                "steps": [ { "edge": "e_held_in", "reverse": true }, { "edge": "e_holds_instrument", "reverse": false },
                           { "edge": "e_issued_by", "reverse": false } ] } ],
  "derived_edges": [ { "name": "similar_portfolio", "table": "d_similar_portfolio", "algorithm": "jaccard",
                       "between": "n_portfolio", "via": "reach_portfolio_issuer", "top_k": 5 } ],
  "scores": [ { "metric": "pagerank", "nodes": ["n_issuer"], "edges": ["e_issued_by", "e_holds_instrument"] } ],
  "chunks": [ { "profile": "holding_summary", "subject": "n_holding",
                "text": "{heldIn.name} holds {holdsInstrument.name}: weight {weightPct} percent, quantity {quantity}." } ],
  "series": [ { "kind": "eod_close", "subject_table": "n_instrument", "window_days": 30 } ],
  "extraction": { "enabled": false }
}
```

Rules for `sources`:

- It lists every data product one of the plan's record tables is fed by, sorted.
- A product with `ingest: { mode: stream }` (in the demo: `market.ticks`) is never listed and no
  plan copies `ts.tick`. Ticks reach an answer only through `live.latest_value`
  (`latest_value`), which is not part of a build. The compiler refuses a projection that names a
  stream product (`stream_source_in_plan`).
- For each series step, `window_days` is the length of the window defined in `data-model.md`,
  section 2.8.

`generated/ingest/<product>.plan.json` - the mapping made concrete, with the tag rules:

```json
{
  "product": "internal.holdings",
  "contract_version": "1.0.0",
  "family": "internal",
  "synthetic": true,
  "records_availability": true,
  "residency": { "kind": "cell" },
  "walls": { "kind": "column", "column": "mandate_id", "wall_key": "mandate" },
  "lineage_inputs": [],
  "objects": {
    "holdings": {
      "file": "holdings.jsonl",
      "time": { "valid_from": "valid_from", "valid_to": null, "known_at": "reported_at" },
      "writes": [
        { "table": "rec.holding", "id": "{holding_id}",
          "columns": { "quantity": "quantity", "weight_pct": "weight_pct" } },
        { "table": "rec.rel_held_in", "src_id": "{holding_id}", "dst_id": "{portfolio_id}",
          "resolve": { "table": "rec.portfolio", "mode": "must_exist" } }
      ]
    }
  }
}
```

### 7.7 Data checks (`generated/checks/<product>.checks.json`)

Derived from the shapes of the mapped classes and from the contract. `severity: reject` sends the
row to the quarantine (`shape_violation`); `severity: score` only lowers the quality score
(share of rows passing all `score` checks).

```json
{
  "product": "internal.holdings",
  "checks": [
    { "id": "holdings.holding_id.required", "object": "holdings", "kind": "required", "column": "holding_id", "severity": "reject" },
    { "id": "holdings.weight_pct.range", "object": "holdings", "kind": "range", "column": "weight_pct", "min": "0", "max": "100", "severity": "reject" },
    { "id": "holdings.quantity.type", "object": "holdings", "kind": "datatype", "column": "quantity", "datatype": "xsd:decimal", "severity": "reject" },
    { "id": "holdings.reported_at.not_future", "object": "holdings", "kind": "not_future", "column": "reported_at", "severity": "score" }
  ]
}
```

Check kinds: `required`, `datatype`, `pattern`, `range`, `in`, `unique`, `not_future`.

### 7.8 Policy bundle (`generated/policy/bundle/`)

A standard OPA bundle, baked into `ifp/opa`:

```
generated/policy/bundle/
  .manifest               {"revision": "<policy sha256>", "roots": ["ifp", "system"]}
  data.json               policy data under the key "ifp"
  ifp/session.rego  ifp/query.rego  ifp/model.rego  ifp/build.rego
  system/authz.rego       refuses every write to OPA's own policy and data interface
```

`data.json` (and the identical `generated/policy/data.json`):

```json
{
  "ifp": {
    "caps": { "build_row_cap": 50000, "requested_build_ttl_hours": 24, "requested_builds_per_person_per_day": 3,
              "session_ttl_seconds": 600, "slots_per_cell": 10, "xregion_min_group_size": 5,
              "xregion_queries_per_session": 3, "xregion_sessions_per_person_per_day": 20 },
    "contracts": {
      "risk": { "caller": { "agent": "risk", "kind": "agent" }, "operations": ["fund_holding_weight", "holding_totals", "portfolio_factor_exposures", "portfolio_overview"],
                "platform_operations": ["catalog_lookup", "request_build", "semantic_search", "series_at"],
                "projection": "risk", "purpose": "risk_oversight", "surface": "rest" }
    },
    "model_routing": { "prefer": ["hosted", "local"], "rules": [] },
    "purposes": { "risk_oversight": { "agent": "risk" } },
    "role_agents": { "risk-analyst": { "agents": ["risk", "research"] } },
    "standing_builds": [ { "agent": "risk", "scope": "m001" } ],
    "wall_scopes": { "eu-m001": { "cell": "eu", "label": "Mandate M-EU-001 (EU)", "region": "EU", "slug": "m001", "walls": ["M-EU-001"] } },
    "walls": { "M-EU-001": { "cell": "eu", "kind": "mandate", "label": "Mandate M-EU-001" } }
  }
}
```

The example is cut short: each map shows one entry. The real file holds every contract, purpose,
role, wall scope and wall, the complete `caps` (all eight numbers, as shown), every rule of
`model_routing` with its `routes`, and the full `standing_builds` list. Keys under `ifp`:

| Key | From | Shape |
|---|---|---|
| `caps` | `policy/caps.yaml` | the eight numbers |
| `contracts` | every `contract.yaml` | per contract: `caller`, `operations` (names), `platform_operations`, `projection`, `purpose`, `surface`. Everything else about a contract is in `contracts/<contract>.json` (7.10) |
| `model_routing` | `policy/model_routing.yaml` | `routes`, `rules`, `prefer`, `on_none`, unchanged |
| `purposes` | `policy/purposes.yaml` | per purpose: `agent` or `session_kind` |
| `role_agents` | `policy/roles.yaml` | per role: `agents` (the default first) |
| `standing_builds` | `policy/wall_scopes.yaml` | array of `{ agent, scope }` |
| `wall_scopes` | `policy/wall_scopes.yaml` | per scope id: `cell`, `label`, `region`, `slug`, `walls` |
| `walls` | `policy/walls.yaml` | per wall id: `cell`, `kind`, `label` |

`plan_mode` appears in `model_routing.routes` and as gateway settings
(`LOCAL_PLAN_MODE`, `HOSTED_PLAN_MODE`). The policy file is the default; a gateway setting that is
not empty wins, and the gateway logs the value it uses at start.

OPA decision paths (input and result are fixed by the policy contract of the access zone):
`ifp/session/allow`, `ifp/query/allow`, `ifp/model/routes`, `ifp/build/allow`.

### 7.9 Release fingerprint (`generated/release.json`)

One document that names exactly what was released. Every service reads it at start and reports it
in a `release.loaded` audit event; envelopes and manifests quote its parts.

```json
{
  "release": "sha256:cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aabb22",
  "ontology_version": "1.0.0",
  "compiler_version": "1.0.0",
  "parts": {
    "ontology": "sha256:...",
    "contracts": "sha256:...",
    "mappings": "sha256:aa11bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff00112233",
    "templates": "sha256:...",
    "policy": "sha256:bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aa",
    "checks": "sha256:...",
    "record_migrations": "sha256:..."
  },
  "contract_versions": { "risk": "1.0.0", "sys-sample-dashboard": "1.0.0" },
  "instructions": { "risk": "sha256:..." },
  "files": { "ontop/risk/mapping.obda": "sha256:..." }
}
```

Each part is the SHA-256 of the sorted list of `<path> <file sha256>` lines of its files;
`release` is the SHA-256 over the parts in key order. `files` lists every generated file except
`release.json` itself. (`...` above stands for 64 hex characters.)

---

### 7.10 Compiled contract (`generated/contracts/<contract>.json`)

One file per contract. It joins `contract.yaml`, `agent.yaml` and the summary line of each
template, so that a service needs no other file to describe an agent. Readers: `query-api`,
`llm-gateway`, `ask-service`, `session-service`, `oversight-service`, `registry-api`,
`projection-builder`, `first-builds` and the agent's own image.

```json
{
  "agent": "risk",
  "caller": { "agent": "risk", "kind": "agent" },
  "contract": "risk",
  "description": "Holdings, factor exposures, benchmarks and macro links of a mandate.",
  "display_name": "Risk agent",
  "guarantees": { "max_build_age_hours": 168, "min_quality_score": "0.900" },
  "max_steps": 6,
  "operations": [
    { "aggregate": false, "name": "fund_holding_weight",
      "summary": "Weight of one instrument in one fund's portfolio." },
    { "aggregate": true, "name": "holding_totals",
      "summary": "Number of holdings of the mandate portfolio, by weight band." },
    { "aggregate": false, "name": "portfolio_factor_exposures",
      "summary": "Factor exposures of one portfolio." },
    { "aggregate": false, "name": "portfolio_overview",
      "summary": "Size, benchmark and largest holdings of one portfolio." }
  ],
  "owner": "risk-team",
  "platform_operations": ["catalog_lookup", "request_build", "semantic_search", "series_at"],
  "projection": "risk",
  "purpose": "risk_oversight",
  "surface": "rest",
  "terms": {
    "classes": ["ifp:Benchmark", "ifp:FactorExposure", "ifp:Fund", "ifp:Holding", "ifp:Instrument",
                "ifp:Issuer", "ifp:Portfolio", "ifp:RiskFactor"],
    "properties": {},
    "relations": ["ifp:benchmarkedAgainst", "ifp:exposureOf", "ifp:hasPortfolio", "ifp:heldIn",
                  "ifp:holdsInstrument", "ifp:issuedBy", "ifp:toFactor"]
  },
  "version": "1.0.0"
}
```

| Field | Type | From | Notes |
|---|---|---|---|
| `contract` | string | `contract.yaml` | the file's base name |
| `version` | string | `contract.yaml` | |
| `owner` | string | `contract.yaml` | |
| `caller` | object | `contract.yaml` | `{ "kind": "agent", "agent": "<agent>" }` or `{ "kind": "system", "system": "<system>" }` |
| `agent` | string or null | `caller.agent` | null for a system contract |
| `display_name` | string | `agent.yaml`; for a system contract `registration.yaml` | shown on the Ask screen |
| `description` | string or null | `agent.yaml` | null for a system contract |
| `projection` | string | `contract.yaml` | |
| `purpose` | string | `contract.yaml` | |
| `surface` | string | `contract.yaml` | `rest` or `mcp` |
| `operations` | array of objects | the templates | sorted by `name`. `name`; `summary` (the template's `summary`, the line `ask-service` shows as progress); `aggregate` (boolean) |
| `platform_operations` | array of strings | `contract.yaml` | sorted |
| `guarantees.max_build_age_hours` | integer | `contract.yaml` | the value services call `max_age_hours` when they show it |
| `guarantees.min_quality_score` | string | `contract.yaml` | |
| `max_steps` | integer or null | `agent.yaml` | model steps per run; null for a system contract |
| `terms` | object | `contract.yaml` | `classes`, `relations` (sorted), `properties` |

The cross-region form of an aggregate operation (7.4) is not a separate entry: it exists for
exactly the operations with `aggregate: true`. In the demo that is `holding_totals`
(`demo-world.md`, sections 3 and 8).

**Quality below the contract's floor.** `guarantees.min_quality_score` has no field of its own in
a fact. A reader compares `provenance.quality_score` of the fact (`tokens.md`, 4.4) with the
contract's `min_quality_score`; a lower or null score is shown as "below the quality target". The
platform operation `catalog_lookup` with kind `quality_below_target` lists such sources.

### 7.11 Catalog lists (`generated/catalog/`)

Read by `ingest-batch`, which registers their content in `catalog-api` (`api/catalog-api.md`,
5.1 and 5.2) before it loads data.

`products.json` - every data product, as the body of `PUT /v1/products/{product_id}` plus the
keys the registration needs:

```json
{
  "owners": [ { "kind": "data-domain", "name": "Internal data", "owner": "internal-data" } ],
  "products": [
    { "product": "internal.holdings", "family": "internal", "name": "Holdings of internal mandates",
      "owner": "internal-data", "contract_version": "1.0.0",
      "contract": { "apiVersion": "v3.0.2", "kind": "DataContract", "id": "internal.holdings" },
      "residency": { "kind": "cell" }, "synthetic": true, "records_availability": true,
      "wall_rule": { "column": "mandate_id", "kind": "column", "wall_key": "mandate" },
      "core_graphs": ["fund_mandate_benchmark"], "lineage_inputs": [],
      "public_approved_by": null, "freshness_target_seconds": 86400,
      "quality_target": "0.980", "ingest_mode": "batch" }
  ]
}
```

| Key | Meaning |
|---|---|
| `owners[]` | the body of `PUT /v1/owners`: every owner named by a product or a contract |
| `products[].product` | the product id; the remaining keys are copied from `product.yaml` (3.4) and `contract.odcs.yaml` (3.2). `contract` is the whole ODCS document as JSON (cut short in the example) |
| `products[].residency` | the residency rule; `ingest-batch` turns it into the cell's value (`GLOBAL`, `EU` or `US`) when it registers the product |
| `products[].wall_rule` | the `walls` rule of `product.yaml`; `ingest-batch` adds the list of this cell's walls the rule can produce |
| `products[].public_approved_by` | string or null; the approval that ingestion checks for an internal product behind no wall |
| `products[].ingest_mode` | `batch` or `stream` |

`glossary.json` - the body of `PUT /v1/glossary`: `{ "terms": [ ... ] }`, one entry per class,
relation, property and taxonomy concept, with the fields `term`, `kind` (`class`, `relation`,
`property`, `concept`), `label`, `definition`, `domain`, `fibo_iri` (string or null) and
`describes_person` (boolean), sorted by `term`.

---

## 8. The compiler

Package `compiler` (folder `compiler/`), Python, using rdflib and pySHACL. Image `ifp/compiler`,
built `FROM ifp/python-base`.

| Command | Does | Exit code |
|---|---|---|
| `python -m compiler validate [--root DIR]` | checks the source files only | 0 ok, 2 errors |
| `python -m compiler build [--root DIR] [--out DIR]` | validates, then writes `generated/` (default `--out` = `<root>/generated`) | 0 ok, 2 errors |
| `python -m compiler check [--root DIR]` | validates, generates in memory and compares with the committed `generated/` | 0 identical, 1 differences (prints each path), 2 errors |
| `python -m compiler explain <generated path> [--root DIR]` | prints which source files a generated file comes from | 0 |

`--root` defaults to the current directory (the repository root). Errors are printed one per
line as `<source file>:<line>: <code>: <plain sentence>`.

**The rule "regenerating changes nothing".** `build` is deterministic: the same source files give
the same bytes (sorted keys and lists, LF, no timestamps, no host names, no random ids). `check`
must exit 0 on every commit. It runs as part of the compiler image's `test` build target
(`docker build --target test`), so no tool is needed on the host. Developers write generated
files back to the repository with the container equivalent of `build`:
`docker compose -f tools/compose.tools.yaml run --rm compiler build` (the one place a repository
folder is mounted into a container; it is a developer tool, not part of the default start).

What `validate` enforces (the contract gate), each with its error code:

| Code | Rule |
|---|---|
| `missing_fibo_link` | every class has `ifp:fiboEquivalent` or `ifp:noFiboEquivalent true`, not both |
| `missing_annotation` | every class has a domain equal to its folder, at least one core graph, a label and a definition |
| `unknown_term` | a contract, mapping, projection or template uses only terms the ontology has |
| `term_outside_contract` | a template uses only terms of its contract |
| `forbidden_sparql` | no path of unknown length, no update, no `SERVICE`, `SELECT` or `ASK` only |
| `parameter_mismatch` | declared parameters and `?_p_` variables are the same set |
| `weaker_wall_rule` | section 3.4, rule 1 |
| `missing_public_approval` | section 3.4, rule 2 |
| `missing_wall_rule` | every product has a `walls` rule and a `residency` rule |
| `surface_parity` | OpenAPI operations and MCP tools of a contract are the same set |
| `row_cap_too_high` | a projection's `row_cap` is at most `caps.build_row_cap` |
| `unknown_operation` | a test question or a system contract names only existing operations; a system contract only operations of the projection's own contract |
| `unknown_scope` | standing builds, test questions and registrations name only existing scopes and agents |
| `breaking_ontology_change` | section 7.2 |
| `taxonomy_not_stand_in` | every taxonomy scheme has `ifp:standInFor` and `ifp:synthetic true` |
| `aggregate_rule` | a template with `aggregate: true` has a `group_size` integer column and only `enum` or `boolean` parameters; no operation name ends in `__other_region` (4.4, 7.4) |
| `stream_source_in_plan` | no projection names a data product whose `ingest.mode` is `stream` (7.6) |

---

## Choices made here

- Namespaces use the reserved example domain: `https://ifp.example/ontology#`, `https://ifp.example/id/`.
- The FIBO link is `ifp:fiboEquivalent <address>`; the explicit "no equivalent" marker is
  `ifp:noFiboEquivalent true`. The person marker is `ifp:describesPerson true`.
- Folder names of the eight domains: `instruments`, `sectors`, `esg`, `risk`, `clients`,
  `regulatory`, `governance`, `macro`.
- A property has at most one value; repeating values are relations.
- Relation weights and attributes are read through a generated link node (`ifp:Link`).
- A data-product folder has four files; wall rule, residency tag, synthetic flag and lineage sit
  together in `product.yaml`. Wall rules have four forms with a strength class.
- Landing files are JSON Lines with a `_manifest.json` written last.
- A template is a `.rq` file plus a `.yaml` file; a typed blank is a variable `?_p_<name>`;
  compiled slots are `{{name}}`.
- The compiler inserts both the build-identity check and the provenance pattern.
- Mapping format: Ontop native `.obda`, with the token `__BUILD_SCHEMA__` replaced by the slot's
  supervisor. Lenses only for the steward views.
- A system contract reuses an agent's projection and a subset of its operations.
- The standing builds list lives in `policy/wall_scopes.yaml`.
- Each agent has exactly one purpose; the role table lists a default agent first.
- Model routing prefers the hosted route when it is permitted and a key is set, else local.
- Generated JSON: sorted keys, two-space indentation, no timestamps.
- After the review: the compiled contract (7.10) and the catalog lists (7.11) have a fixed shape;
  the cross-region form of an aggregate operation is named `<operation>__other_region` as a tool
  and `<operation>/other-region` in the envelope; aggregate templates carry `group_size` and take
  only `enum` or `boolean` parameters; no plan lists a stream product; the eight caps live only
  in `policy/caps.yaml`; a compiled template may carry `translated_sql`, the reserved fall-back
  to Ontop at run time.
