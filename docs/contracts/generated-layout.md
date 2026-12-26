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
- **SPARQL** (until branch 54): the query language for data described by an ontology, the
  template language of the Ontop engine.
- **Mapping** (until branch 54): the file that tells Ontop which table columns become which
  ontology terms.
- **Lens**: Ontop's declaration of a view and its keys (until branch 54).
- **Cypher**: Neo4j's query language. From branch 43 teams write look-ups and traversals in
  Cypher; the compiler parses and checks every query and writes every projection and algorithm
  call (drawing 07, decisions 4a).
- **Syntax tree**: the parsed structure of a query. The checker walks it node by node against a
  closed allow-list (4.4).
- **Label map**: the generated file that turns ontology terms into Neo4j labels, relationship
  types and properties (7.13).
- **Engine**: what answers a compiled template: `ontop` (until branch 54) or `neo4j`. The query
  API picks it per contract (`QUERY_ENGINE_<CONTRACT>`, until branch 54; `api/query-api.md`).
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
| Label and definition | every term has `rdfs:label` and `skos:definition`, in English. Other names of a term are `skos:altLabel`. These three are the glossary: there is no glossary file. A label or other name leads to exactly one term |

Every class must carry (the compiler fails without them):

| Annotation | Meaning |
|---|---|
| `ifp:domain "<folder>"` | the ontology domain; must equal the folder the file is in |
| `ifp:coreGraph "<graph>"` | one or more of the eight core graphs: `security_corporate`, `fund_mandate_benchmark`, `people_governance`, `client`, `risk_factor_exposure`, `esg_stewardship`, `supply_chain_peer`, `macro_linkages` |
| **the FIBO link**: `ifp:fiboEquivalent <FIBO address>` **or** `ifp:noFiboEquivalent true` | exactly one of the two |
| `ifp:describesPerson true` | only on classes whose instances describe a natural person; drives per-person encryption in the audit store |

Relations: `a owl:ObjectProperty` with exactly one `rdfs:domain` and one `rdfs:range`. When the
same link is needed from two classes, two relations are written (`ifp:hasPortfolio` from a
fund, `ifp:hasMandatePortfolio` from a mandate). A relation may carry attributes, each declared
as
`ifp:attribute [ ifp:name "revenueSharePct" ; ifp:datatype xsd:decimal ; ifp:scale 1 ]`.
Inside this declaration `ifp:name` is the key that names the attribute; everywhere else
`ifp:name` is the value property "name". Rules for attributes:

- An attribute name is camelCase, unique among the attributes of all relations, and different
  from every property name (`attribute_name_clash`).
- An attribute becomes the column `<name in snake_case>` of the relation's tables. A template
  reads it as `ifp:<name>` on the relation's link node (4.4, 7.3).
- An attribute has at most one value per link. Its declaration may also hold
  `sh:minInclusive`, `sh:maxInclusive` and `sh:in`; the compiler turns them into `range` and
  `in` checks (7.7). Its `rdfs:label`, `skos:altLabel` and `skos:definition` are written inside
  the declaration too.

Value properties: `a owl:DatatypeProperty` with one `rdfs:range`, declared once, in the folder
of the domain that owns it. A property may be used by classes of other domains; which classes
use it is said by their shapes. Relations and value properties carry `ifp:domain` and at least
one `ifp:coreGraph` like a class, and no FIBO link. There is no "reference only" mark: every
class and relation of the eight domains is in at least one core graph.

Every property and every attribute of type `xsd:decimal` carries `ifp:scale <n>` (0 to 8): the
number of decimals of its values (2.4). Without it the ontology does not compile
(`missing_scale`).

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
| `ifp:Link`, `ifp:linkRelation`, `ifp:linkFrom`, `ifp:linkTo`, `ifp:weight` | a link node, through which a relation's weight, attributes and provenance are read |
| `ifp:DataProduct` | the class of a data product: the subject class of catalog facts (`api/query-api.md`, 6.5) |
| `ifp:OntologyDomain`, `ifp:CoreGraph`, their sixteen named individuals (one per domain, one per core graph) and `ifp:graphKind` (`entity` or `analytical`) | the lists the annotations `ifp:domain` and `ifp:coreGraph` take their values from |
| the marks (annotation properties): `ifp:domain`, `ifp:coreGraph`, `ifp:fiboEquivalent`, `ifp:noFiboEquivalent`, `ifp:describesPerson`, `ifp:attribute`, `ifp:datatype`, `ifp:scale`, `ifp:standInFor`, `ifp:synthetic`, `ifp:conceptClass`, `ifp:idPrefix`, `ifp:levels`, `ifp:level`, `ifp:graphKind` | what this section and 2.5 use to mark terms and schemes |

A term declared in `ifp.ttl` is a platform term. The compiler makes no record table, no build
table and no glossary entry for it, and asks it for no domain, core graph or FIBO link. Only
`ifp:Build`, the provenance terms and `ifp:Link` are mapped: in the Ontop mappings (until branch 54) of
7.3, and in the label map of 7.13, where `ifp:Build` is the one `:Build` node of a build
and `ifp:Link` is a relationship with its attributes, never a node.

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
    ifp:fiboEquivalent <https://spec.edmcouncil.org/fibo/ontology/FBC/FunctionalEntities/Markets/Exchange> .

ifp:listedOn a owl:ObjectProperty ;
    rdfs:label "listed on" ;
    skos:definition "The instrument is admitted to trading on the venue." ;
    ifp:domain "instruments" ;
    ifp:coreGraph "security_corporate" ;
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

Each FIBO address must be checked against the published FIBO release when the class is written:
it must be a class of that release and not deprecated. A class without an equivalent (for
example `ifp:Mandate`) carries `ifp:noFiboEquivalent true`. There is no third state "not verified":
a class whose link cannot be verified carries `ifp:noFiboEquivalent true` until it can. The
verified links of ontology 1.0.0 are listed in `ontology/README.md`.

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

**The written form of a decimal** (fixed here, and nowhere else). A decimal value has a fixed
number of decimals: the `ifp:scale` of its property or attribute. It is written with exactly
that many decimals by the generators in landing files, and by the platform in envelopes, in
statements, in chunk texts and in expected facts:

| Scale | Written | Properties and attributes of ontology 1.0.0 |
|---|---|---|
| 0 | `"62"`, `"457"`, `"5"` (no point) | `quantity`, `totalScore`, `environmentScore`, `socialScore`, `governanceScore`, `limitPct` |
| 1 | `"4.5"`, `"4.0"`, `"35.0"` | `weightPct`; attribute `revenueSharePct` |
| 2 | `"0.42"`, `"0.00"`, `"-0.12"`, `"710001.11"` | `navAmount`, `indicativeValue`, `exposureValue`, `previousExposureValue`, `weeklyChange`; attribute `sensitivityBeta` |

A negative value has a leading `-`. There is no `+`, no exponent and no thousands separator.
The record and build columns stay `numeric` without a declared scale.

At the border, ingestion accepts a value with fewer decimals than the scale (`"4"` for `"4.0"`)
and rejects one with more (check kind `scale`, 7.7). In a landing file a decimal is a JSON
string. A JSON number is accepted only when it is a whole number (`457`); any other JSON number
in a decimal column fails the check `datatype`.

The query API writes every decimal of a graph template with the scale named in the compiled
template (7.5), whatever form the slot returned. (Ontop, until branch 54, returns a stored value
as it is stored and a computed sum with twenty decimals.) The one routine for it is
`ifp_common.decimals.fixed(value, scale)` (`tokens.md`, 8.12): exactly `scale` decimals, rounded
half up; a zero is never written with a minus sign. The builder uses the same routine for a
decimal in a chunk text. Series and live values (`numeric(20,8)`) are not graph values; their
form is fixed in `api/query-api.md`, 6.2.

**Decimals in Neo4j: scaled integers** (drawing 07, decision 14; from branch 44). Neo4j has no
decimal type. A decimal property or attribute is stored in a slot as an INTEGER: the value times
10 to the power of its `ifp:scale` (`weightPct` 4.5, scale 1, is stored as 45). The export (7.6)
writes it so; a value whose scaled form is outside the signed 64-bit range fails the build with
`decimal_out_of_range`. The query API turns a returned integer back into the written form with
`ifp_common.decimals.from_scaled(value, scale)` and then the rule above. A decimal parameter is
bound as an integer at the scale of the property it is compared with
(`ifp_common.decimals.to_scaled(text, scale)`, the scale written by the compiler, 7.5). Inside a
query a decimal may only be added, subtracted or summed with decimals of the same scale (4.4,
`decimal_expression`); `avg`, `*`, `/` and every mixed-scale expression are refused.

| Shape datatype | Stored in a Neo4j slot as |
|---|---|
| `xsd:string` | STRING |
| `xsd:integer` | INTEGER |
| `xsd:decimal` | INTEGER, scaled by `ifp:scale` |
| `xsd:boolean` | BOOLEAN |
| `xsd:date` | DATE |
| `xsd:dateTime` | DATETIME, in UTC |

### 2.5 Stand-in taxonomies (`ontology/taxonomies/<scheme>.ttl`)

No taxonomy licence is held. The repository holds only invented schemes. Nothing of a licensed
or other real scheme is copied: not its names, not its codes and not the form of its codes. A
stand-in has the same kind of structure as the scheme it replaces (a tree with levels, or a flat
list), as the owner decided; its numbers of levels and of nodes are its own. Format: SKOS in
Turtle.

```turtle
@prefix ifp:  <https://ifp.example/ontology#> .
@prefix tax:  <https://ifp.example/taxonomy/> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

tax:sector-standin a skos:ConceptScheme ;
    skos:prefLabel "Stand-in sector hierarchy" ;
    ifp:standInFor "GICS / ICB" ;           # the kind of scheme this replaces; nothing of it is copied
    ifp:synthetic true ;
    ifp:conceptClass ifp:SectorNode ;       # concepts become entities of this class
    ifp:idPrefix "SEC-" ;                   # entity id of a concept = this prefix + its notation
    ifp:levels 3 .

tax:sector-standin\/A a skos:Concept ;
    skos:inScheme tax:sector-standin ; skos:notation "A" ; ifp:level 1 ;
    skos:prefLabel "Stand-in Sector A" .

tax:sector-standin\/A1 a skos:Concept ;
    skos:inScheme tax:sector-standin ; skos:notation "A1" ; ifp:level 2 ;
    skos:prefLabel "Stand-in Group A1" ;
    skos:broader tax:sector-standin\/A .
```

Rules:

- Every scheme has `ifp:standInFor`, `ifp:synthetic true`, `ifp:conceptClass`, `ifp:idPrefix`
  and `ifp:levels`. Names and codes are invented. No text of a real scheme may appear.
- **The code-form test.** The codes of a scheme, taken together over all its levels, may not
  have the form of the codes of a real scheme, licensed or public. One capital letter at the
  first level of the sector stand-in is also how public statistical classifications letter
  their sections; the form `A`, `A1`, `A1a` over three levels is no scheme's.
- **The label test.** A label may use an ordinary word of finance (`Stand-in Momentum Factor`,
  `Stand-in Policy Rate`, `Stand-in Sector A`). The labels of a scheme, taken together, may not
  be the list of a real scheme. For that reason two risk factors are `CARRY` and `TERM`: with
  the two words they replace, the eight factor words were, in name and in number, the eight
  factor groups of one licensed factor classification.
- The address of a concept is `tax:<scheme>/<notation>`. In a Turtle short name the `/` is
  escaped, as above; the address itself is `https://ifp.example/taxonomy/sector-standin/A1`.
- A concept becomes an entity of the scheme's concept class with the id
  `<idPrefix><notation>` (`SEC-A1`), `code` = the notation, `name` = the label and, in a scheme
  with levels, `hierarchyLevel` = the level. `skos:broader` becomes the scheme's part-of
  relation.

Schemes of the first build:

| Scheme | `ifp:standInFor` | Concept class | Id prefix | Levels (nodes) | Code form | Part-of relation |
|---|---|---|---|---|---|---|
| `sector-standin` | GICS / ICB | `ifp:SectorNode` | `SEC-` | 3 (4, 12, 24) | a letter; a letter and a digit; a letter, a digit and a small letter: `A`, `A1`, `A1a` | `ifp:partOfSector` |
| `esg-standin` | SASB | `ifp:EsgTopic` | `EST-` | 2 (3, 9) | `XA`, `XB` or `XC`, alone or with one digit: `XA`, `XA1` | `ifp:partOfTopic` |
| `riskfactor-standin` | Barra | `ifp:RiskFactor` | `FAC-` | 1 (8) | one word in capitals: `VALUE` | - |
| `regulation-standin` | a licensed regulatory taxonomy | `ifp:Regulation` | `REG-` | 1 (6) | region and number: `GL-01`, `EU-02` | - |
| `macro-standin` | a licensed macro indicator taxonomy | `ifp:MacroIndicator` | `MAC-` | 1 (8) | four digits, running: `0001` | - |

`ifp:standInFor` is free text that names the kind of scheme replaced; the five values above are
the only ones of ontology 1.0.0.

The shape patterns that hold the code forms: `SectorNode.code` `^[A-Z]([1-9][a-z]?)?$`;
`EsgTopic.code` `^X[A-C][1-9]?$`. The eight risk factor codes are `VALUE`, `MOMENTUM`, `SIZE`,
`QUALITY`, `LOWVOL`, `GROWTH`, `CARRY`, `TERM`. The full lists are in `demo-world.md`, 7.1 and
7.8.

Code forms a stand-in may not use. The semantics checker holds them as patterns, one list per
scheme, and applies them to every `skos:notation` and to the `code` of every row that loads
the scheme:

| Scheme | Refused | Because |
|---|---|---|
| `sector-standin` | a code of digits only | the code form of licensed sector schemes |
| `esg-standin` | `E`, `S` or `G`, alone or followed by digits; one of `EC`, `EN`, `LA`, `HR`, `SO`, `PR` followed by digits; a code that starts with two capital letters, a hyphen and two capital letters | the code forms of public sustainability reporting standards and of the framework named in `ifp:standInFor` |
| `riskfactor-standin` | the codes `YIELD` and `LIQUIDITY` | they complete the list of a licensed factor classification |

Concepts reach the record tables through a data product like any other row. In the demo:
sector nodes through `reference.sector_classification`, risk factors through
`reference.risk_factors`, regulations through `reference.funds`, macro indicators through
`alternative.macro_linkages`, ESG topics through `internal.engagements`. Membership of an
entity in a concept is a dated relation (for example `ifp:classifiedAs`), because it changes
over time. The compiler also writes each scheme as a flat list for the generators (7.12).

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

Three points the ODCS form does not show by itself:

- **A check that only lowers the quality score** is an ODCS custom quality rule on the
  property:
  `quality: [ { type: custom, engine: ifp, implementation: not_future, severity: score, dimension: timeliness } ]`.
  `engine` is always `ifp`; `implementation` is a check kind of 7.7 (in the first build only
  `not_future` is written this way; the other kinds come from the shapes, from `required` and
  from the primary key); `severity` is `score` or `reject`.
- **`required: true` means "never null".** A field that is in every row or message but may be
  null (the `unit` of a tick) is written `required: false`, and its description says that it
  is always present.
- **Versions.** An object that holds several dated versions of one entity (fund holdings,
  factor exposures) has a primary key of the id column and the `valid_from` column, and also
  the availability column when a version can be restated.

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

`resolve` may be written on both ends of a relation (`from` and `to`) and on the `subject` of a
series. `must_exist`: the entity must already be in the record tables, or be accepted earlier
in the same file, or be written by the same row; otherwise the row is rejected as
`unresolved_entity`. `none`: no check; this is also the meaning of a missing key. Every end
that the same row does not write should say `must_exist`: a link from or to an entity nobody
loads is otherwise not noticed. The load order follows from `must_exist` on either end
(`api/ingest.md`, A7).

A relation with attributes names the source column of each attribute:

```yaml
    relations:
      - relation: ifp:suppliesTo
        from: { class: ifp:Issuer, id: "{supplier_id}", resolve: must_exist }
        to:   { class: ifp:Issuer, id: "{customer_id}", resolve: must_exist }
        attributes:
          revenueSharePct: revenue_share_pct     # relation attribute: source column
```

A relation whose `from` or `to` id is built from a null or empty source column writes no link
row; that is not an error. A link that must exist is enforced by the data contract (the column
is `required: true`).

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

In a series object `time.valid_from` names the same column as `ts`. One object may hold more
than one kind of series (the tick stream holds prices and marks): then each `series` entry
carries `when: { column: kind, equals: trade_price }`, and a row is written by the first entry
whose `when` holds. An entry without `when` takes every row.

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
row_budget: 120                       # record rows per cell after the first load; null for a stream
```

`freshness_target_seconds` is the contract's `frequency` (a batch product) or `latency` (a
stream product) of `slaProperties`, in seconds. `row_budget` is the number of `demo-world.md`,
section 6; the generators and the tests read it, and it is not copied into the catalog lists
(7.11).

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
`data-products/_lib/`. They read the planted cases and row budgets of `demo-world.md`. The
stand-in lists come from `generated/taxonomies/<scheme>.json` (7.12); `seedlib` may hold a copy
of them as long as a test proves the copy equal to `ontology/taxonomies/`.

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
{"holding_id":"HLD-PRT-EU-M001-INS-GL-0001","mandate_id":"M-EU-001","portfolio_id":"PRT-EU-M001","instrument_id":"INS-GL-0001","quantity":457,"weight_pct":"3.1","valid_from":"2026-09-30","reported_at":"2026-09-30T18:00:00Z"}
```

A decimal value has exactly the decimals of 2.4 (`"weight_pct":"3.1"`). Of the JSON numbers
only a whole number is accepted in a decimal column (`"quantity":457`).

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
  templates/<operation>.rq     the query template in SPARQL (until branch 54)
  templates/<operation>.cypher the query template in Cypher: look-ups and traversals (from branch 43)
  templates/<operation>.yaml   its parameters and result; an algorithm template is this file only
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
  classes: [ifp:Portfolio, ifp:Holding, ifp:Instrument, ifp:Issuer, ifp:Fund, ifp:Mandate,
            ifp:RiskFactor, ifp:FactorExposure, ifp:Benchmark, ifp:MacroIndicator]
  relations: [ifp:heldIn, ifp:holdsInstrument, ifp:issuedBy, ifp:hasPortfolio,
              ifp:hasMandatePortfolio, ifp:exposureOf, ifp:toFactor, ifp:benchmarkedAgainst,
              ifp:sensitiveTo]
  properties:                         # class -> the only properties of it this contract has
    ifp:Mandate: [ifp:name]           # a class not listed here = all its properties
operations: [factor_exposure_changes, fund_holding_weight, holding_totals,
             portfolio_factor_exposures, portfolio_overview]
platform_operations: [semantic_search, series_at, catalog_lookup, request_build]
guarantees:
  max_build_age_hours: 168            # a staler build is refused, not served
  min_quality_score: "0.900"          # a source below it is flagged in every fact's provenance
```

`platform_operations` may list `semantic_search`, `series_at`, `latest_value`, `catalog_lookup`,
`request_build`.

Two keys added for the Neo4j engine (from branch 43; both optional, both reviewed with the
contract):

```yaml
subgraphs:                            # the approved subgraph types an algorithm template may run on
  supply_chain:
    classes: [ifp:Issuer]
    relations: [ifp:suppliesTo]
    weight: true                      # project the relationship property weight
    orientation: undirected           # undirected | natural
    size_rule: { max_nodes: 17728, max_relationships: 62520 }   # at most the caps of section 5
defining_relations:                   # the deny expansion (7.13), applied in this order
  - { relation: ifp:holdsInstrument, deny: subject }   # a holding in a restricted instrument is denied
  - { relation: ifp:issuedBy,        deny: subject }   # an instrument of a restricted issuer is denied
```

| Key | Rule |
|---|---|
| `subgraphs.<name>.classes`, `relations` | terms of this contract only; at least one class |
| `subgraphs.<name>.weight` | true only if every listed relation has a weight in the projection (4.3) |
| `subgraphs.<name>.size_rule` | `max_nodes` at most `caps.projection_max_nodes`, `max_relationships` at most `caps.projection_max_relationships`; left out = the caps. The compiler counts before it projects (4.4, "Algorithm templates") |
| `defining_relations[].relation` | a relation of this contract |
| `defining_relations[].deny` | `subject` (a node whose relation points at a denied node is denied) or `object` (the other way round) |

**What `terms` limits.** `classes` and `relations` are the only ones a template of this contract
may name, the only ones its projection may list, the only ones its Ontop mapping holds (until branch 54),
and the only labels and relationship types its Cypher may name (from branch 43).
`properties` narrows a class further. Its form is `ifp:<Class>: [ifp:<property>, ...]`; `{}`
means no class is narrowed. For a class listed there, only the listed properties exist for
this contract, and that limits two things alike:

- what a template may read (`term_outside_contract`);
- what a build copies: the build table of the class has only those property columns, the
  mapping holds only them, and a chunk text or weight source of the projection may use only
  them.

How the compiler applies the first limit: a read `?x ifp:<property> ?v` is admitted when `?x`
is typed in the query (`?x a ifp:<Class>`, or `?x` is an entity parameter of that class) and
the contract has the property for that class; for a subject without a type, when at least one
class of the contract has the property. The barrier itself is the second limit: a column that
was not copied cannot be read by any query.

A class that is not listed keeps all its properties. Relation attributes and the platform
terms are never narrowed. A system contract has no `terms`; it reads the builds of an agent's
projection as that agent's contract shaped them. Example: the Risk and Trading contracts list
`ifp:Mandate: [ifp:name]`, so their builds do not hold a mandate's `objective`.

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
  - { class: ifp:Mandate }
  - { class: ifp:RiskFactor }
  - { class: ifp:FactorExposure }
  - { class: ifp:Benchmark }
  - { class: ifp:MacroIndicator }
edges:
  - { relation: ifp:heldIn,          weight: { kind: constant, value: "1.0" } }
  - { relation: ifp:holdsInstrument, weight: { kind: attribute, source: "Holding.weightPct", scale: "0.01" } }
  - { relation: ifp:issuedBy,        weight: { kind: constant, value: "1.0" } }
chains:                               # relation chains and their depths (set per chain by the team)
  - name: portfolio_issuer
    path: ["^ifp:heldIn", "ifp:holdsInstrument", "ifp:issuedBy"]   # ^ = against the direction
    depth: 3                          # number of steps precomputed; table reach_portfolio_issuer
    combine: product                  # how weights combine along the path: product | min | max | sum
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
    refs: [["ifp:holdsInstrument", "ifp:issuedBy"]]   # more entities this text is about (below)
series:
  - { kind: factor_return, subjects: ifp:RiskFactor, window_days: 30 }
  - { kind: macro_value, subjects: ifp:MacroIndicator, window_days: 365 }
extraction:
  enabled: false                      # relationship extraction by a model: designed, switched off
```

The wall scope, region and time pair are NOT in the spec: the builder applies them first, from
the build request.

Rules the compiler checks (the example is cut short: it does not list every edge):

- `nodes` and `edges` name only classes and relations of the projection's own contract. Both
  ends of every edge are nodes. A build copies, for each node, only the properties the
  contract has for that class (4.2).
- **Weight.** `kind: constant` with a `value`, or `kind: attribute` with a `source` and a
  `scale`. A `source` is `"<Class>.<property>"`, a decimal or integer property of the class at
  one end of the edge (`"Holding.weightPct"`), or `"<relation>.<attribute>"`, an attribute of
  the edge's own relation (`"suppliesTo.revenueSharePct"`, with `scale: "0.01"`). The weight is
  the value times `scale`.
- **Chains.** A `path` connects: each step starts at the class the step before ended at.
  `depth` is at least 1, at most the number of steps of the path, and at most
  `caps.chain_depth_cap` (section 5). `combine` is `product`, `min`, `max` or `sum`. A break of
  one of these is `chain_rule`.
- **Derived tables have no ontology terms.** `reach_<chain>`, `d_<name>` and `score` are not
  mapped in the first build, so no template reads them. They serve the builder's own steps (a
  derived edge reads a chain) and later releases. A template that needs a chain walks its
  relations step by step, with a fixed number of steps. **They are never imported into Neo4j**
  (drawing 07): they stay in the staging schema, so no build-time influence escapes the
  restriction rule and no centrality (`score` holds PageRank and degree) is served. The export
  plan (7.6) leaves them out, and the checker knows no label for them.
- **Series.** `kind` is one of the batch series kinds `eod_close`, `factor_return`,
  `macro_value`. The stream kinds `trade_price` and `mandate_mark` are never part of a build
  (`stream_source_in_plan`).
- **Chunk text.** A `text` takes values from the subject's own properties (`{weightPct}`) and
  from entities one relation away (`{heldIn.name}`; a relation read against its direction is
  written `{^contactFor.name}`). Nothing farther (`chunk_rule`). A placeholder whose relation
  has no target in the build gives an empty text; one with several targets gives their values
  in the order of the targets' ids, joined by `, `. A decimal is written in the form of 2.4.
- **Referenced entities of a chunk.** Every chunk records the entities it is about:
  1. its subject;
  2. every entity a `{relation.property}` placeholder reads;
  3. every entity on a path of the optional key `refs`, at each step of the path and not only
     at its end;
  4. every entity of the build whose `name` stands in the filled text as whole words. The
     builder finds these itself (`api/projection-builder.md`, step 4), so a forgotten `refs`
     entry does not leak a name.

  `refs` is a list of paths; a path is a list of relations that are edges of the projection,
  `^` for against the direction, starting at the subject. The query API removes a chunk when
  any of these entities is restricted (`api/query-api.md`, 4.2). A team lists in `refs` every
  entity that the text, or the id of the subject, names without a placeholder: for a holding
  its instrument and the issuer of it (the id of a holding holds the id of the instrument);
  for an instrument its issuer; for an engagement or a deal the issuer its summary or headline
  names. With that, chunks about holdings, engagements and assessments are allowed. A text
  that names an entity by a word that is not its `name`, or an entity that is not in the
  build, cannot be covered: a known limit (`demo-world.md`, 7.7).

### 4.4 Query templates

A template is a pair of files with the same base name; the base name is the operation name
(snake_case).

**Two engines during the migration** (drawing 07; the delivery plan, phase H). A template may
have a SPARQL form (`.rq`, the Ontop engine, until branch 54) and, from branch 43, a Cypher form
(`.cypher`, for the Neo4j engine), with one `.yaml` for both. Each switch branch (47, 49, 50, 51,
52) adds the Cypher form of its agent's templates; a reader from another team checks every
rewrite against its `.rq` (kept until branch 54) and its test questions, and the parity suite
(`tests/parity/`) compares both engines value by value. The compiled template states which
engines it supports (`engines`, 7.5): `ontop` when a `.rq` exists (until branch 54), `neo4j` when
a `.cypher` exists or the template is an algorithm template. The `.rq` files stay until branch 54.

**Three kinds** (key `kind` of the `.yaml`, default `graph`):

| `kind` | What | Engines | Written by the team as |
|---|---|---|---|
| `graph` (a look-up) | a node, its properties, its neighbours, a fixed chain, a total | both | `.rq` (until branch 54) and/or `.cypher` |
| `traversal` | reach and paths of unknown depth along a relation: complete, or stopped at the budget | `neo4j` only | `.cypher` (one step, or a bounded pattern) |
| `algorithm` | communities, paths and similarity on an approved subgraph | `neo4j` only | `.yaml` only: subgraph type, algorithm, parameters. No Cypher |

The rules of the `.yaml` file and the aggregate rules below hold for every engine. The rules of
the Cypher form, the checker's closed allow-list, the deny filter and the traversal and algorithm
templates follow after the aggregate example ("The Cypher form").

#### The SPARQL form (`.rq`, until branch 54)

`templates/fund_holding_weight.rq` - SPARQL written in ontology terms (until branch 54):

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
ORDER BY ?holding
```

Rules for the `.rq` file:

- `SELECT` (or `ASK`) only. No property paths of unknown length (`*`, `+`, `?`). No `SERVICE`.
  No `SELECT *`, no `LIMIT` or `OFFSET` (the compiler adds the limit), no `FROM`, no `GRAPH`.
- A typed blank is a variable named `?_p_<parameter>`. It is the ONLY way to pass a value in.
- Only terms listed in the contract, and for a class narrowed by `terms.properties` only the
  listed properties (4.2).
- Prefixes: a template declares `ifp:` and may declare `xsd:`; no other prefix. The compiler
  adds the `xsd:` declaration to the compiled text when the template has none, because the
  encoders below write `^^xsd:...`.
- **Link nodes.** The attributes, the weight and the provenance of a relation are read on its
  link node:
  `?link a ifp:Link ; ifp:linkRelation ifp:suppliesTo ; ifp:linkFrom ?supplier ; ifp:linkTo ?customer ; ifp:revenueSharePct ?share .`
  The relation must be in the contract.
- At most one sub-query, not nested. The subject variable and the `provenance_of` variable
  must be visible in the outermost `WHERE` group (projected by the sub-query); the compiler
  puts its two insertions there. A template with `aggregate: false` has no `GROUP BY` and no
  aggregate function outside the sub-query: the inserted `?_prov_` variables could not be
  selected beside them.
- Rows are ordered: a `SELECT` template ends with an `ORDER BY`, so that a cut at `limit` is
  the same every time (`ASK` is exempt). Expressions such as `DESC(ABS(?x))` are allowed. The
  last key is one that cannot be equal in two rows (the subject, or an entity that is unique
  in the result).
- Teams do not write the build-identity check or the provenance pattern: the compiler inserts
  both (section 7.5).

#### The `.yaml` file (every engine)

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
kind: graph                           # graph (default) | traversal | algorithm (from branch 43)
```

Rules for the `.yaml` file:

- `result.subject.var` and `provenance_of` name variables the query returns (the `SELECT` of the
  SPARQL form, until branch 54; the `RETURN` aliases of the Cypher form). `provenance_of` is
  bound to an entity or to a link (`?link` in SPARQL, until branch 54; a relationship variable in
  Cypher); for a link the fact's provenance is that of the relation row.
- `kind: traversal` adds `node_cap` (integer, 1 to `caps.projection_max_nodes`) and a
  `traversal` block; `kind: algorithm` adds `node_cap` and an `algorithm` block (both under "The
  Cypher form" below). A traversal or algorithm template has `aggregate: false`.
- **The subject has its class** (`subject_class`). The query types the subject variable with
  the class of `result.subject.class`: it holds `?<var> a <class>` (SPARQL, until branch 54) or
  binds the node with the class's label, `(<var>:<Label>)` (Cypher), or the variable is bound
  from an entity parameter of that class. The restriction rule and the per-person encryption
  take the class of a fact's subject from here.
- A column of type `entity` holds an entity; the query API returns its id. Every parameter of
  type `entity` comes back in every row, as an `entity` column or as the subject, so that the
  restriction rule can see it (`parameter_mismatch`).
- **The type of a column fits what its variable is bound to** (`column_type`): `entity` for an
  entity; the type of the property or relation attribute for a value (2.4); the parameter's
  type for a variable bound from a typed blank; `integer` for a `COUNT`. A column filled by
  another expression states the type the expression gives. A column of type `enum` may state
  `values`, the closed list of its texts; in a total it must (below).
- A column of type `decimal` takes its scale (2.4) from the property or attribute its variable
  is bound to in the query (`?holding ifp:weightPct ?weight_pct` in SPARQL, until branch 54;
  `holding.weightPct AS weight_pct` in Cypher: scale 1). A decimal column that is computed, or
  bound to more than one property, states it:
  `{ name: total, var: total, type: decimal, scale: 2 }`. Otherwise `missing_scale`. A
  computed value is rounded half up to that scale. In Cypher a computed decimal is only `sum`,
  `+` or `-` of decimals of that same scale (`decimal_expression`).

Parameter types and their encoders (the compiler names the encoder; the query API runs it). The
SPARQL column is the Ontop engine's, until branch 54; the Cypher column is the Neo4j engine's,
where a value is never written into the query text: the query API encodes it, sends it in the
`parameters` of `POST /v1/run` and the supervisor binds it as a Cypher parameter
(`api/neo4j-supervisor.md`).

| `type` | Accepts | Written into the SPARQL as (until branch 54) | Bound into the Cypher as | Refused when |
|---|---|---|---|---|
| `entity` | an entity id | `<https://ifp.example/id/<class>/<id>>` | a STRING parameter, the id itself (compared with the node property `id`) | not 1-64 characters of `A-Z a-z 0-9 . _ -` |
| `string` | text up to `max_length` (default 200) | a double-quoted literal with `\`, `"`, line breaks and control characters escaped | a STRING parameter, unchanged | too long, or contains a character below U+0020 other than tab |
| `integer` | a JSON integer | `"<n>"^^xsd:integer` | an INTEGER parameter | not an integer, outside `minimum` / `maximum`, or outside the signed 64-bit range |
| `decimal` | a string matching `^-?\d{1,18}(\.\d{1,8})?$` | `"<n>"^^xsd:decimal` | an INTEGER parameter: the value times 10 to the power of the scale the compiler wrote for the parameter (the scale of the property it is compared with, 2.4), by `ifp_common.decimals.to_scaled` | no match; more decimals than that scale; the scaled value outside the signed 64-bit range |
| `date` | `YYYY-MM-DD` | `"<d>"^^xsd:date` | a DATE parameter | not a real date |
| `dateTime` | UTC timestamp with `Z` | `"<t>"^^xsd:dateTime` | a DATETIME parameter in UTC | wrong form |
| `boolean` | JSON boolean | `true` / `false` | a BOOLEAN parameter | - |
| `enum` | one of `values` | a double-quoted literal | a STRING parameter | not in the list |

A refused value is 422 `validation_failed`; the query is never built (SPARQL, until branch 54)
or never sent to the slot (Cypher). A list parameter (for `UNWIND`) is not offered to teams in this release.

**Rules for a template with `aggregate: true`** (a total over groups; the only kind of answer
that may cross regions):

- `result.columns` holds a column named `group_size` of type `integer`: the number of
  underlying records in that row's group. The query API drops every row whose `group_size` is
  below `caps.xregion_min_group_size` and never returns the column's records themselves.
- Every parameter has type `enum` or `boolean`. A free value (an id, a number, a date) would let
  a caller narrow a group to one record, or subtract two totals to find one.
- **A total names no entity and no record.** `result.subject` has only a `label` (no `var`, no
  `class`) and there is no `provenance_of`. The compiler inserts the build-identity check and
  no provenance pattern. In the envelope the fact's `subject` is
  `{ "class": null, "id": null, "label": <the filled label> }`. Its `provenance` has
  `data_product`, `owner`, `valid_from`, `valid_to`, `known_at` and `quality_score` null;
  `freshness_ok` is true only if every source of the build is fresh; `synthetic` is the
  build's stamp (`tokens.md`, 4.4).
- **A total carries no free text.** Every column has the type `integer`, `decimal`, `boolean`
  or `enum`, and an `enum` column states `values`: the closed list of the group labels. There
  is no `entity`, `string`, `date` or `dateTime` column: a text could carry a name (a client,
  an objective with its marker) and a date could single out one record. The `SELECT` (SPARQL until branch 54)
  or the final `RETURN` (Cypher) returns exactly the variables of the columns
  and no other. `label` names `enum` columns only;
  `statement` names columns only.
- **A total that stays in its cell** (branch 39) says `cross_region: false` beside `aggregate:
  true`. It follows every rule above, but it is not offered to the other cell: no
  `<operation>__other_region` form in the tool lists, the compiled contract's operation entry and
  the compiled template carry `"cross_region": false`, and the query API refuses its other-region
  path (404 `not_found`). The counts of a view (`issuer_count`, `instrument_count` of `research`,
  `fund_count`, `instrument_count` of `ops`) are such totals. The key is written only as `false`
  and only on a total; `holding_totals` stays the one total that may cross regions.
- The compiler refuses a template that breaks any of these rules (`aggregate_rule`, section 8).
  At run time the query API checks every row of a total again: a value of an `enum` column
  that is not in `values`, or any value that is an address, ends the request with 500
  `internal_error` and nothing is returned (`api/query-api.md`, 9).

- In Cypher (from branch 43) the same rules hold, plus: the total has no `$deny` (it is a
  look-up, kind `graph`; totals keep restricted entities unnamed, as today); its parameters are
  bound, never pasted; `group_size` is a `count(...)` in the final `RETURN`.

#### The aggregate of the demo (its SPARQL form until branch 54)

The aggregate of the demo, `templates/holding_totals.rq` (SPARQL form, until branch 54):

```sparql
PREFIX ifp: <https://ifp.example/ontology#>
SELECT ?weight_band (COUNT(?holding) AS ?holding_count) (COUNT(?holding) AS ?group_size)
WHERE {
  ?mandate a ifp:Mandate ; ifp:hasMandatePortfolio ?portfolio .
  ?holding a ifp:Holding ; ifp:heldIn ?portfolio ; ifp:weightPct ?weight_pct .
  BIND (IF(?weight_pct >= 3.0, "large", "other") AS ?weight_band)
}
GROUP BY ?weight_band
ORDER BY ?weight_band
```

and the result part of `templates/holding_totals.yaml`:

```yaml
parameters: []
result:
  subject: { label: "Weight band {weight_band}" }
  columns:
    - { name: weight_band,   var: weight_band,   type: enum, values: [large, other] }
    - { name: holding_count, var: holding_count, type: integer }
    - { name: group_size,    var: group_size,    type: integer }
  statement: "The mandate portfolio has {holding_count} holdings in the weight band {weight_band}."
  limit: 10
aggregate: true
```

Its Cypher form, `templates/holding_totals.cypher` (written in branch 49 with the Risk switch):

```cypher
MATCH (:Mandate)-[:HAS_MANDATE_PORTFOLIO]->(:Portfolio)<-[:HELD_IN]-(holding:Holding)
WITH holding, CASE WHEN holding.weightPct >= 3.0 THEN 'large' ELSE 'other' END AS weight_band
RETURN weight_band, count(holding) AS holding_count, count(holding) AS group_size
ORDER BY weight_band
```

The compiler writes the literal `3.0` as `30`: a decimal literal compared with a decimal property
is scaled by that property's scale (`weightPct`, scale 1). The parity suite compares both forms on
the same build (`tests/parity/TESTPLAN.md`).

#### The Cypher form (`.cypher`, from branch 43)

A Cypher template is a read-only query in the property-graph terms of the label map (7.13):
a class is a node label (`ifp:Holding` -> `:Holding`), an object property a relationship type
(`ifp:holdsInstrument` -> `:HOLDS_INSTRUMENT`), a datatype property a node property
(`ifp:weightPct` -> `weightPct`), a relation attribute a relationship property
(`revenueSharePct`), and a link (`ifp:Link`) the relationship itself with its `weight`,
attributes and provenance; a link is never a node of its own. Every node has the property `id`
(the entity id). The provenance and tag columns are the properties `source`, `validFrom`,
`validTo`, `knownAt`, `walls`, `residency` of every node and relationship.

`templates/holdings_of_fund.cypher` - a look-up (drawing 07, "Operations by kind"):

```cypher
MATCH (:Fund {id: $fund})-[:HAS_PORTFOLIO]->(:Portfolio)<-[:HELD_IN]-(holding:Holding)
      -[:HOLDS_INSTRUMENT]->(instrument:Instrument)
RETURN holding.id AS holding, $fund AS fund, instrument.id AS instrument,
       instrument.name AS instrument_name, holding.weightPct AS weight_pct
ORDER BY holding
```

The team writes no `LIMIT`, no `:Build` match, no provenance columns and no `$deny`: the
compiler adds them (7.5). Rules for the `.cypher` file:

- **Parsed, then checked.** The compiler parses the text with the shared Cypher parser
  (`ifp_common.cypher`, branch 43) into a syntax tree. Every node of the tree must be in the
  closed allow-list below; anything else is refused, with the code named. There is no wildcard:
  a construct, function or procedure that is not named in these tables is refused, also when a
  later Neo4j version adds it.
- **Parameters only.** A value comes in only as a declared parameter `$<name>`. Every declared
  parameter is used and every `$<name>` is declared (`parameter_mismatch`). The names `$deny`
  and every name that starts with `$_` are the platform's; a team text that uses one is refused
  (`compiler_only_function`), except `$_frontier` and `$_visited` in the step of a stepwise
  traversal (below).
- **Labels and relationship types from the label map and the contract only**
  (`label_not_in_contract`): one label per node pattern, no label expression (`|`, `&`, `!`,
  `%`); relationship types of the contract, alternatives with `|` allowed, no `%` and no `!`.
  The label `:Build` and the properties `walls`, `residency`, `_fastrp` and every property whose
  name starts with `_` are never named in team text. A property is read only where the contract
  has it for the node's class (`term_outside_contract`, 4.2); `id`, `source`, `validFrom`,
  `validTo` and `knownAt` exist on every node and relationship.
- **Every node is labelled or reached by a typed relationship.** A node pattern without a label
  stands only between two typed relationships (as `(:Portfolio)` could be written `()` in the
  example). `MATCH (n)` alone is refused (`clause_not_allowed`).
- **Ordered rows.** The final `RETURN` is followed by `ORDER BY`, whose last key cannot be equal
  in two rows (the subject, or an entity that is unique in the result), as in SPARQL until branch 54. `SKIP`
  may follow with an integer literal or an integer parameter.
- **No aggregate in the final `RETURN` of a template with `aggregate: false`**: aggregates
  (`count`, `sum`, `min`, `max`, `collect`) are allowed in a `WITH` before it and inside
  `COUNT {}` and `COLLECT {}`, so the compiler can add the provenance columns beside the subject
  (the rule of the SPARQL sub-query until branch 54, carried over). The subject variable and the
  `provenance_of` variable are visible in the final `RETURN`.
- **Variable-length, quantified and shortest-path patterns** are allowed only in
  `kind: traversal` (`pattern_kind`), always with an upper bound that is an integer literal of
  at most `caps.chain_depth_cap` (`unbounded_pattern`), with one relationship type set per
  pattern, and only in the forms the deny filter reaches (the table below). Reach of unknown
  depth is never one pattern: it is a stepwise traversal (below).
- **Decimals** (2.4): a decimal property is a scaled integer. It may be compared with another
  decimal of the same scale, with a decimal parameter (the compiler writes the parameter's
  scale, 7.5) or with a decimal literal (the compiler scales it); it may be added, subtracted or
  summed with decimals of the same scale. Everything else that touches a decimal (`avg`, `*`,
  `/`, `%`, `^`, `toString`, `toInteger`, `toFloat`, a mix of scales, a comparison with an
  integer column) is refused (`decimal_expression`). A float literal anywhere else is refused.
- **What the restriction rule needs** stays as in SPARQL (until branch 54): the subject has its class
  (`subject_class`), every entity parameter comes back in every row (`parameter_mismatch`), and
  every column has the type of what it is bound to (`column_type`); an `entity` column is the
  `id` of a labelled node or an entity parameter.

**The closed allow-list: clauses** (team text):

| Clause | Allowed | Note |
|---|---|---|
| `MATCH` | yes | patterns as above |
| `OPTIONAL MATCH` | yes | with its own `WHERE` |
| `WHERE` | yes | after `MATCH`, `OPTIONAL MATCH`, `WITH`, and inside a subquery expression |
| `WITH` | yes | with `DISTINCT` and aliases; not `WITH *`; no `ORDER BY`, `SKIP` or `LIMIT` after `WITH` |
| `UNWIND` | yes | over a list expression of the query (for example `nodes(p)`); there are no list parameters |
| `RETURN` | yes, exactly once, last | with `DISTINCT` and aliases; not `RETURN *` |
| `ORDER BY` | yes, after the final `RETURN` only | the last key unique |
| `SKIP` | yes, after `ORDER BY` | an integer literal or integer parameter |
| `LIMIT` | **no** (`limit_in_template`) | the compiler adds `limit + 1` |
| `UNION`, `UNION ALL` | no (`clause_not_allowed`) | |
| `CALL` (a procedure), `CALL { }` and `CALL () { }` (subqueries), `CALL { } IN TRANSACTIONS` | no (`clause_not_allowed`; a procedure name also `procedure_not_allowed`) | no procedure in team text at all |
| `USE` | no | there is one database; `USE system` is an administration route |
| `CREATE`, `INSERT` (the GQL form of `CREATE`*), `MERGE`, `SET`, `DELETE`, `DETACH DELETE`, `NODETACH DELETE`*, `REMOVE`, `FOREACH` | no | every write clause, by name (\* to be checked against the 5.26 grammar in branch 43; the closed list refuses them in any case) |
| `LOAD CSV`, `FINISH` | no | |
| `SHOW ...`, `TERMINATE ...` | no | |
| the prefixes `EXPLAIN`, `PROFILE`, `CYPHER` | no | |
| every administration command (`CREATE`, `DROP`, `ALTER`, `RENAME`, `GRANT`, `DENY`, `REVOKE`, `START`, `STOP`, `ENABLE` of a user, role, database, alias, server, index or constraint) | no | |

**The closed allow-list: expressions** (team text). "`$deny`" says how the compiler's deny
filter reaches the form in `kind: traversal` and `kind: algorithm` (look-ups get no `$deny`).

| Expression | Allowed | `$deny` |
|---|---|---|
| node pattern `(v:Label {key: value})` in `MATCH` / `OPTIONAL MATCH` | yes | `NOT v.id IN $deny` in the clause's `WHERE` (an unnamed node is named by the compiler, `_n1`, `_n2`, ...); in `OPTIONAL MATCH` the condition stands in its own `WHERE`, so a denied neighbour gives null, not a row |
| relationship pattern `-[r:TYPE {key: value}]->`, either direction | yes | both ends are node patterns and are filtered; nothing else reaches a relationship's ends |
| path variable `p = ...` | yes | the inner nodes: `all(_x IN nodes(p) WHERE NOT _x.id IN $deny)` |
| bounded variable-length `-[:TYPE*m..n]->` | `traversal` only | as a path: the compiler names the path if the team did not and adds the `all(...)` condition |
| quantified path pattern `((a)-[:TYPE]->(b)){m,n}`, one relationship inside | `traversal` only | as a path, every inner node |
| `shortestPath(...)`, `allShortestPaths(...)` with `*m..n` | `traversal` only | the `all(...)` condition on the path, in its `WHERE` |
| `SHORTEST k`, `ANY SHORTEST`, `ALL SHORTEST`, path selectors and path modes (`WALK`, `TRAIL`, `ACYCLIC`) | no (`clause_not_allowed`) | |
| pattern comprehension `[(a)-[:T]->(b) WHERE ... \| expr]` | yes | `NOT x.id IN $deny` for every node of its pattern, in its `WHERE` |
| `EXISTS { ... }`, `COUNT { ... }`, `COLLECT { ... }` (one level, no nesting; `MATCH`, `WHERE`, `WITH`, `RETURN` inside) | yes | every node of its patterns, in its `WHERE` |
| a pattern used as a predicate outside `EXISTS { }` (`WHERE (a)-->(b)`) | no (`deny_unfilterable`) | |
| literals: string, integer, boolean, `null` | yes | - |
| float literal | only as a decimal literal compared with a decimal property (scaled by the compiler) | - |
| list literal `[a, b]`, index `l[0]`, slice `l[1..3]` | yes | - |
| map literal | only as the property map of a node or relationship pattern | - |
| map projection `v {.a, .b}`, `v {.*}` | no (`clause_not_allowed`) | |
| parameter `$name` | declared parameters only | - |
| property access `v.property` | contract properties, `id`, `source`, `validFrom`, `validTo`, `knownAt` | - |
| dynamic property access `v[expr]` | no | |
| comparison `=`, `<>`, `<`, `<=`, `>`, `>=` | yes | - |
| `IS NULL`, `IS NOT NULL` | yes | - |
| `AND`, `OR`, `XOR`, `NOT` | yes | - |
| `IN` (a list) | yes | - |
| `STARTS WITH`, `ENDS WITH`, `CONTAINS` | yes | - |
| regular expression `=~` | no | the cost of a pattern cannot be bounded |
| arithmetic `+`, `-` | yes; on decimals only the same scale | - |
| arithmetic `*`, `/`, `%`, `^`, unary `-` | integers only | - |
| `CASE ... WHEN ... THEN ... ELSE ... END` (both forms) | yes | - |
| label predicate `v:Label` in `WHERE` | yes, one label of the contract | - |
| list comprehension `[x IN list WHERE ... \| expr]` | yes | lists of nodes come from paths or patterns that are already filtered |
| quantifiers `all()`, `any()`, `none()`, `single()` | yes | - |
| `reduce()` | no | |
| `DISTINCT` inside an aggregate | yes | - |

**The closed allow-list: functions.** One row per function, by name. A namespaced function
(`db.*`, `dbms.*`, `apoc.*`, `gds.*`, `vector.*`, `tx.*`) is never allowed in team text. Which code: a
name in the compiler-only table below gives `compiler_only_function`; every other function not in
this table gives `function_not_allowed`.

| Function | In team text | Why |
|---|---|---|
| `coalesce` | yes | |
| `toString` | yes, not on a decimal | a scaled integer would be written wrong |
| `toInteger` | yes, not on a decimal | |
| `toBoolean` | yes | |
| `toFloat` | no | no floating-point values in an envelope (`tokens.md`, 4.1) |
| `toLower`, `toUpper` | yes | |
| `trim`, `ltrim`, `rtrim` | yes | |
| `replace`, `substring`, `left`, `right`, `split`, `reverse` | yes | |
| `size` | yes | |
| `isEmpty` | yes | |
| `head`, `last` | yes | |
| `tail` | yes | |
| `range` | no | it builds id lists; with a node look-up by number it was review B1's first hole |
| `nodes`, `relationships` | yes | of a path variable only |
| `length` | yes | of a path variable only |
| `type` | yes | the relationship type |
| `labels`, `keys`, `properties` | no | they reach every property of a node or link (`properties(r)` on a link to a restricted node: review B1 item 6), the platform properties included |
| `startNode`, `endNode` | no | they reach a node the pattern did not bind, past the deny filter (review B1 item 6) |
| `id`, `elementId` | no | internal ids change between loads and are a way to address nodes past the patterns |
| `count` | yes | |
| `sum` | yes; on decimals only of one scale | |
| `min`, `max` | yes | |
| `collect` | yes | |
| `avg` | no | gives a float; on decimals it breaks "rounded half up" |
| `stDev`, `stDevP`, `percentileCont`, `percentileDisc` | no | floats |
| `abs`, `sign` | yes | |
| `round`, `ceil`, `floor`, `sqrt`, `exp`, `log`, `log10`, `e`, `pi`, `sin`, `cos`, `tan`, `cot`, `asin`, `acos`, `atan`, `atan2`, `haversin`, `degrees`, `radians` | no | floats |
| `rand`, `randomUUID` | no | not deterministic |
| `date`, `datetime`, `localdatetime`, `localtime`, `time`, `duration`, `timestamp` and their `.realtime`, `.statement`, `.transaction`, `.truncate`, `.between` forms | no | dates come from properties and parameters only; "now" is not the build's time pair |
| `point`, `point.distance`, `distance` | no | |
| `valueType`, `nullIf`, `exists` | no | |

**Compiler-only functions and procedures.** These are written only by the compiler, in the
compiled text of 7.5, or by the supervisor's own load sequence; a team text that names one is
refused with `compiler_only_function` (a function) or `procedure_not_allowed` (a procedure).
They are exactly the slot's procedure allow-list (`deploy/images/neo4j-slot/neo4j.conf`,
`dbms.security.procedures.allowlist`); Neo4j loads no other GDS name.

| Name | Kind | Written by | Where |
|---|---|---|---|
| `gds.graph.project` (the Cypher-aggregation **function**, `RETURN gds.graph.project($_graph, source, target, ...)`) | function | compiler | the projection of an algorithm template, from the deny-filtered input with the `:Build` match |
| `gds.graph.project` (the native **procedure**, `CALL gds.graph.project(...)`) | procedure | supervisor | load step 4 only (FastRP), before the database is read-only and before anything is admitted; never in a compiled template |
| `gds.graph.drop`, `gds.graph.exists` | procedure | supervisor | `finally` after every algorithm, and the sweeper; always with the graph name the supervisor made (`$_graph`) |
| `gds.fastRP.write` | procedure | supervisor | load step 4 only |
| `gds.louvain.stream`, `gds.louvain.stream.estimate` | procedure | compiler | algorithm `louvain` |
| `gds.leiden.stream`, `gds.leiden.stream.estimate` | procedure | compiler | algorithm `leiden` |
| `gds.wcc.stream`, `gds.wcc.stream.estimate` | procedure | compiler | algorithm `wcc` |
| `gds.bfs.stream`, `gds.bfs.stream.estimate` | procedure | compiler | algorithm `bfs` |
| `gds.shortestPath.dijkstra.stream`, `gds.shortestPath.dijkstra.stream.estimate` | procedure | compiler | algorithm `dijkstra` |
| `gds.shortestPath.yens.stream`, `gds.shortestPath.yens.stream.estimate` | procedure | compiler | algorithm `yens` |
| `gds.similarity.jaccard` | function | compiler | algorithm `jaccard`, on neighbour lists the compiler builds with `$deny` |
| `gds.similarity.cosine` | function | compiler | algorithm `cosine`, on the stored `_fastrp` vectors of candidates within the node cap |
| `gds.util.asNode` | function | compiler | the mapping back from a stream's node ids to nodes, followed by `NOT n.id IN $deny` again |

Refused in team text **by name**, whatever the context: `gds.util.asNode`, `gds.util.asNodes`,
the native projection `gds.graph.project`, `gds.graph.project.cypher` (its node and relationship
queries are strings the checker cannot see into), every other `gds.graph.*` procedure
(`gds.graph.list` shows the names of other requests' projections), any GDS call with a graph-name
argument (the compiler's text uses `$_graph` only, which the supervisor makes unique per
request), and every procedure of `db.*`, `dbms.*`, `tx.*`. The allow-list of the slot cannot
exclude Neo4j's built-in `db.*`, `dbms.*` and `tx.*` procedures (measured, branch 40, NSF-02), so
the checker and the supervisor's "compiled templates only" rule are the barriers against them.

**The deny filter** (drawing 07; the owner's answer 1 of the second review). For `kind:
traversal` and `kind: algorithm` only, the compiler injects `$deny` (the expanded list of
restricted ids the query API sends per query, 7.13) on every node the query touches: named
nodes, unnamed nodes, inner path nodes, the nodes of pattern comprehensions and of `COUNT {}`,
`EXISTS {}` and `COLLECT {}`, and both ends of every relationship (they are node patterns; the
functions that would reach a relationship's ends otherwise are refused). A form it cannot filter
is refused (`deny_unfilterable`). Look-ups (`kind: graph`, totals included) get no `$deny`: they
keep today's output filter and today's semantics (`api/query-api.md`, 4.2). Totals keep
restricted entities unnamed; a fixed chain such as `issuer_suppliers_of_suppliers` does not
filter its middle nodes, as today. Both are known limits (drawing 07, "Walls and restrictions").

**Traversal templates** (`kind: traversal`). Two forms:

| Form | What the team writes | Answer |
|---|---|---|
| `stepwise` (reach of unknown depth) | one step: from the nodes of `$_frontier` one relation away, leaving out `$_visited`. The supervisor runs the step level by level within one `POST /v1/run`, the frontier and the visited set bound as parameters, until the frontier is empty or a cap ends it | complete, or stopped: at the budget (`graph_budget_seconds`) or at the node cap (the visited set is bounded by `node_cap`), with the number of steps reached. Rows of the levels reached are returned |
| `bounded` | one query with bounded variable-length, quantified or shortest-path patterns (at most `caps.chain_depth_cap` steps) | complete, or 409 `operation_budget_spent` when it does not finish within the budget (a single query has no partial result) |

`templates/supplier_reach.cypher` (stepwise):

```cypher
MATCH (customer:Issuer)<-[:SUPPLIES_TO]-(supplier:Issuer)
WHERE customer.id IN $_frontier AND NOT supplier.id IN $_visited
RETURN DISTINCT supplier.id AS supplier, supplier.name AS supplier_name, customer.id AS customer
ORDER BY supplier
```

and in its `.yaml`:

```yaml
kind: traversal
parameters:
  - { name: start, type: entity, class: ifp:Issuer, required: true }
traversal: { form: stepwise, seed: start, frontier_column: supplier }
node_cap: 2000
result:
  subject: { var: supplier, class: ifp:Issuer, label: "{supplier_name}" }
  columns:
    - { name: supplier, var: supplier, type: entity }
    - { name: customer, var: customer, type: entity }
  statement: "{supplier_name} supplies {customer}, {_step} steps from the start."
  provenance_of: supplier
```

Rules: `seed` names an entity parameter, the first frontier; `frontier_column` an `entity` column,
the next frontier; the step uses `$_frontier` and `$_visited` exactly as above. The supervisor adds
the integer column `_step` (1 for the first level); rows come level by level, each level in the
step's own order. A traversal has no `limit`: the node cap bounds it, and the compiler sets the
limit to `node_cap`. `parameter_mismatch` holds for the seed through the column `customer` of
level 1 or the subject; the compiler checks that the seed's id is returned in the rows of level 1.
Every fact of a traversal is marked `derived` (reach and paths are query-time derived results,
whose input is deny-filtered: `tokens.md`, 4.4); its `_prov_walls` column is the union of the
walls of the nodes on the way.

**Algorithm templates** (`kind: algorithm`). The team writes the `.yaml` only:

```yaml
operation: supplier_communities
version: 1.0.0
kind: algorithm
summary: Communities of issuers along supply links.
parameters: []
algorithm:
  name: louvain                       # louvain | leiden | wcc | bfs | dijkstra | yens | jaccard | cosine
  subgraph: supply_chain              # an approved subgraph type of the contract (4.2)
  parameters: { maxLevels: 10, maxIterations: 10 }
node_cap: 5000
result:
  subject: { var: member, class: ifp:Issuer, label: "{member_name}" }
  columns:
    - { name: community, var: community, type: entity }      # the canonical id
    - { name: member,    var: member,    type: entity }
    - { name: community_size, var: community_size, type: integer }
  statement: "{member_name} belongs to the community of {community} ({community_size} members)."
  limit: 500
aggregate: false
```

| `algorithm.name` | Parameters the team may set (others are fixed by the compiler) | Answer columns the compiler provides |
|---|---|---|
| `louvain` | `maxLevels` 1 to 10, `maxIterations` 1 to 20 | `member`, `community` (canonical id), `community_size` |
| `leiden` | `maxLevels` 1 to 10 | as `louvain` |
| `wcc` | none | as `louvain` |
| `bfs` | the entity parameters `source` and `target`, `maxDepth` 1 to 20 | `step`, `node` (one row per node of the path) |
| `dijkstra` | the entity parameters `source` and `target` | `step`, `node`, `cost` (decimal, scale 3; the subgraph needs `weight: true`) |
| `yens` | the entity parameters `source` and `target`, `k` 1 to 3 | `path` (1 to k), `step`, `node`, `cost` (decimal, scale 3) |
| `jaccard` | the entity parameter `node`, `k` 1 to 10 | `node`, `similar`, `score` (decimal, scale 3) |
| `cosine` | the entity parameter `node`, `k` 1 to 10 | `node`, `similar`, `score` (decimal, scale 3); marked `model-derived` |

What the compiler writes for an algorithm template (7.5, member `algorithm`), run by the
supervisor in this order within one budget (`graph_budget_seconds`):

1. **The count** (the size rule, owner's decision of 2026-12-25, left-out item 24 (b)): one query
   counts the nodes and relationships the projection would hold, with the `:Build` match and
   `$deny`. Above the subgraph type's `size_rule` (at most `caps.projection_max_nodes` and
   `caps.projection_max_relationships`) or above `node_cap` nodes: 413 `algorithm_too_large`,
   nothing is projected. The GDS estimate does not cover the projection (measured, branch 40,
   NSF-07: 328.6 MiB at `build_row_cap`, the step that ran out of heap at 512 MiB), so this count
   is the guard; the heap stays 768 MiB.
2. **The projection**: the Cypher-aggregation `gds.graph.project($_graph, ...)` from the
   deny-filtered input with the `:Build` match: the subgraph type's labels and relationship types,
   `weight` when the type says so, `undirectedRelationshipTypes` when it is `undirected`.
3. **The estimate**: `gds.<algorithm>.stream.estimate($_graph, ...)` on the projection's real
   counts. A refusal by GDS's own memory check (the estimate above the free heap*): 413
   `algorithm_too_large`.
4. **The stream call**: `gds.<algorithm>.stream($_graph, {concurrency: 1, randomSeed: 42, ...})`
   (`randomSeed` where the algorithm takes one), with `maxIterations` and `maxLevels` as written.
5. **The mapping back**: `gds.util.asNode(nodeId)`, then `NOT n.id IN $deny` again, then the
   answer columns. A community is named by its **canonical id, the smallest member id**, so two
   loads of a build give the same answer. Similarity never runs all pairs: `jaccard` compares the
   given node with the candidates within `node_cap`, on neighbour lists the compiler builds as
   `COLLECT { MATCH ... WHERE ... RETURN DISTINCT id(x) }` under `$deny`, each neighbour once (CMP-65); `cosine` reads the stored `_fastrp` vectors of the
   candidates within `node_cap`. A similarity score or a path cost, a float in GDS, is returned
   by the compiler's text as a scaled integer at the column's scale, so no float reaches an
   envelope.

**Similarity is stream-only** (owner's decision of 2026-12-25): `jaccard` and `cosine` compare the
given node with the candidates on the stored graph (`gds.similarity.jaccard` and
`gds.similarity.cosine` are functions), so they have no projection and no estimate. The compiler
writes two texts and the supervisor runs them in this order within the one budget:

1. **The count** (the size rule, as step 1): one query, with the `:Build` match and `$deny` on
   every node, returning `nodes` = every candidate the stream may compare - every node of the
   subject's class outside `$deny` (for `cosine` only those with `_fastrp`), the given node included -
   and `relationships` = the relationships of the subgraph type that touch one of them, both ends
   outside `$deny`, each counted once. Above the `size_rule` or above `node_cap` nodes: 413
   `algorithm_too_large`, the stream is not run.
2. **The stream**: the text of step 5 alone, with `$deny` bound. It keeps `ORDER BY c.id LIMIT
   <node_cap>` on the candidates; because the count already refuses above `node_cap`, that limit
   never cuts a candidate (it is a guard, not a truncation).

`algorithm.project` and `algorithm.estimate` are null and no text of the two names `$_graph`: there is
no graph to project, track or drop. Every other algorithm has all four texts.

The supervisor drops the projection in `finally` and its sweeper drops any older than the budget
(`api/neo4j-supervisor.md`). An algorithm over the budget answers 409 `operation_budget_spent`
with no partial result. Every fact of an algorithm is marked `derived`; `cosine` facts are also
marked `model-derived` and cite only the two nodes; the query API withholds them on a build that
holds a currently restricted entity (409 `derived_withheld`). The compiler adds the column
`_prov_walls`: the union of the walls of the nodes the value was computed from (`tokens.md`,
4.4, `provenance.walls`).

A build of a mandate scope holds exactly one mandate, so the template names none. The fact that
crosses to the other cell holds a band, two counts and nothing else.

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
        - values: { fund: FND-GL-0001, weight_pct: "4.5" }
          provenance: { data_product: reference.fund_holdings, valid_from: "2026-09-30" }
      fact_count: 1
      must_not_contain: ["WALLMARK-"]              # this answer may hold no wall marker at all
  - id: risk-q3
    question: "What is the value of the M-EU-001 portfolio and what is it measured against?"
    scopes: [m001]
    cells: [eu]                       # holds in the EU cell only; a second entry risk-q3 has cells: [us]
    time: latest
    use: [publish_test, routing, suggestion]
    expect:
      operation: portfolio_overview
      parameters: { portfolio: PRT-EU-M001 }
      facts:
        - values: { nav_amount: "710001.11", currency: EUR, benchmark: BMK-GL-0001 }
      fact_count: 1
  - id: client-q3
    question: "Which regulation governs this mandate and what is its objective?"
    scopes: [m001]
    cells: [eu]
    time: latest
    use: [publish_test, routing, suggestion]
    expect:
      operation: mandate_profile
      parameters: { mandate: MND-EU-001 }
      facts:
        - values: { regulation: REG-EU-01 }
          contains: { objective: "WALLMARK-MEU001-K7Q2" }
      fact_count: 1
```

(The third entry belongs to `agents/client/questions.yaml`; it is shown here for the key
`contains`.)

| Key | Meaning |
|---|---|
| `id` | unique among the entries that hold in one cell: two entries may share an id only if their `cells` do not overlap. The ids of `demo-world.md`, section 8, are used as they are in both cells; there are no ids with a cell suffix |
| `scopes` | the wall scope slugs the entry holds for |
| `cells` | optional: `[eu]` or `[us]`; left out = both cells. Wherever the running cell is not in the list the entry is skipped: by the builder (publish tests), by `ask-service` (suggestions and routing examples) and by the agent runtime (guided mode) |
| `time` | `latest` or `fixed` (branch 39). `latest`: the entry holds for a view of the latest data. `fixed`: a routing example for a run whose time pair is fixed (an earlier date): `use` is exactly `[routing]`, so it is never a publish test (the builder tests the standing build, which is `latest`) nor a suggestion. In `guided` mode, among the entries with the same question text, those whose `time` is the run's time mode are taken; when none of them is, all are taken (`api/agent-runtime.md`, 7). So the latest-price question of `trading-q3` (`latest_value`) has a second entry `trading-q3-fixed` with `time: fixed` that reads the closing price with `series_at` |
| `use` | any of `publish_test`, `routing`, `suggestion`. `publish_test` is allowed only when `expect.operation` is a template of the contract: platform operations do not go through the builder's test |
| `expect.operation`, `expect.parameters` | exactly one operation per entry. A question that needs two operations is two entries with the same question text and the ids `<id>` and `<id>b`; both may carry `routing`, only the first carries `suggestion`. The `__other_region` form of an operation is never named |
| `expect.facts[].values` | column name to expected value: some result row must hold all of them |
| `expect.facts[].contains` | column name to text: in the same row the value of that `string` column must contain the text |
| `expect.facts[].provenance` | any of `data_product`, `valid_from`, `valid_to`, `known_at`: the same row's provenance must equal them. They are compared with the provenance columns of the compiled query: `?_prov_source`, `?_prov_valid_from`, `?_prov_valid_to`, `?_prov_known_at` in SPARQL (until branch 54); `_prov_source`, `_prov_valid_from`, `_prov_valid_to`, `_prov_known_at` in Cypher. Not allowed when the operation is a total: it has no provenance |
| `expect.fact_count` | optional: the exact number of facts. Left out when part of the answer is generated |
| `expect.must_not_contain` | strings that may appear nowhere in the result |

An entry with `publish_test` must expect something: at least one fact or a `fact_count`.

**How expected values are compared** (by the builder's publish tests and by every other test
that uses these entries):

| Column type | Expected value is written as | Compared |
|---|---|---|
| `entity` | the entity id: `FND-GL-0001` | with the id at the end of the returned address |
| `decimal` | a string in the form of 2.4: `"4.5"` | as numbers, so `"4.5"` equals `4.50`; a scaled integer from a Neo4j slot (45) is turned back with the column's scale first (2.4). The written form is tested at the query API, not here |
| `integer`, `boolean` | the value | by value |
| `string`, `enum`, `date` | the text | exactly, character by character |
| `dateTime` | UTC with `Z`: `"2026-12-18T06:00:00Z"` | as moments: both sides are read as timestamps (Ontop, until branch 54, returns `+00:00` where the contract writes `Z`; Neo4j returns a DATETIME) |

**What an entry cannot say** is tested at level L3 by the stack tests, from `demo-world.md`:
the range of a value and `live` (`trading-q3`); the number of items outside the view
(`research-q4` in scope `public`); a fixed time pair (case P1); totals from the other cell
(`risk-x1`).

The compiler writes two forms of each file. Both are `{ "agent": ..., "questions": [ ... ] }`.
Every compiled entry carries `cells` (both cells when the source left it out); entries are
sorted by `id`, then by their first cell. `{cell}` and `{CELL}` are kept; the reader fills
them.

| File | Holds | In the image of |
|---|---|---|
| `generated/questions/<agent>.json`, the routing form | every entry, with the keys `id`, `question`, `scopes`, `cells`, `time`, `use` and, under `expect`, only `operation` and `parameters` | `ask-service`, the agent |
| `generated/questions/<agent>.tests.json`, the test form | only the entries with `publish_test`, with every key | `projection-builder` only |

**Expected values are test data and stay with the builder.** `expect.facts`, `fact_count` and
`must_not_contain` are in no other image. They are never stored in a database, never embedded,
never written to a log or an audit payload and never sent to a model. A question text and its
parameters hold identifiers, never a value of a walled or resident record (4.6). So a mandate,
a portfolio and a regional fund are named by their ids ("fund FND-{CELL}-0001"), never by
their names; the name of a global record (an issuer, a global fund) may stand in a text. The
rule covers every key of the routing form, because that form is in images of both cells.

One source file holds the entries of both cells, and the images are the same in both cells. So
the builder's image holds the expected values of both cells, as the image of the generators
holds the planted values of both. That is right for the demo only, where every value is
invented. With real data an expected value of a walled or resident fact may not be written
into `questions.yaml` at all, because the repository and the images are behind no wall; such an
entry states `fact_count` and `must_not_contain` only.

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

Rules:

- `instructions.md` is not empty and at most 2,500 characters: the context of the local model
  is small (`instructions_rule`).
- **No walled or resident value in a text the platform shows or sends.** The instructions go
  to the model in every session of every scope, and the description is shown on the Ask
  screen. So `instructions.md`, `agent.yaml`, the `summary` and `description` of a template,
  the description of a parameter and the text of a question hold no value of a walled or
  resident record. The compiler cannot know which values are walled. The semantics checker
  tests the rule for the planted values of `demo-world.md` (the text and number markers, the
  planted client and contact names, the names of the regional funds, the planted exposures
  and mandate holdings; code `planted_value`), and the barrier tests search every prompt for
  the markers. In `questions.yaml` it tests the keys of the routing form (4.5); the expected
  values are test data and may hold these values.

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
chain_depth_cap: 4                        # largest depth of a relation chain in a projection spec
slots_per_cell: 10
requested_builds_per_person_per_day: 3
requested_build_ttl_hours: 24
session_ttl_seconds: 600
xregion_min_group_size: 5                 # a total over fewer records is never returned
xregion_sessions_per_person_per_day: 20   # cross-region sessions one person may open in this cell per day
xregion_queries_per_session: 3            # totals one cross-region session may ask for
```

These nine numbers have one source: this file. A team sets the depth of each chain itself, up
to `chain_depth_cap` (the deepest chain of the first build has depth 4). Services read them from
`generated/policy/data.json` (`caps`), never from a setting of their own.

**Caps added for drawing 07** (the owner's final values, decisions 4a; the file itself changes in
branch 45, together with the code that reads it). Four of them are settings today and become
caps, so every reader has one source: the gateway's `LOCAL_FACTS_PER_ENVELOPE`,
`LOCAL_RESULTS_RESERVE_CHARS` and `LOCAL_PROMPT_BUDGET_CHARS` (`api/llm-gateway.md`; its start
check "reserve below budget" then reads one file) and the runtime's `AGENT_GUIDED_MAX_OPERATIONS`
(`api/agent-runtime.md`). Those settings go in branch 45.

```yaml
local_facts_per_envelope: 12              # facts of one envelope shown to the local model (the envelope keeps every fact)
local_results_reserve_chars: 3000         # results of this turn: the reserve inside the prompt budget
local_prompt_budget_chars: 9000           # the largest transcript the local route accepts
agent_guided_max_operations: 4            # operations of one guided run, name look-ups included
graph_budget_seconds: 20                  # one traversal or algorithm; look-ups keep QUERY_TIMEOUT_SECONDS
algorithms_per_cell: 1                    # algorithms running at once in a cell (the algorithm lock)
algorithm_lock_wait_seconds: 3            # then 429 algorithm_busy
projection_max_nodes: 17728               # the size rule's ceiling per algorithm projection
projection_max_relationships: 62520       # the same, relationships
graph_calls_per_session: 4                # PROPOSED, for the owner: traversals and algorithms of one session
algorithm_calls_per_person_per_hour: 30   # PROPOSED, for the owner: algorithms of one person, per query API instance
```

| Cap | Value and source |
|---|---|
| `local_facts_per_envelope`, `local_results_reserve_chars`, `local_prompt_budget_chars`, `agent_guided_max_operations` | the values of today's settings, kept by the owner (12, 3,000, 9,000, 4) |
| `graph_budget_seconds` | 20, the owner's final value. `QUERY_TIMEOUT_SECONDS` (20) stays the look-up's setting and `TURN_TIMEOUT_SECONDS` (540) the hard stop of a turn; there is no session deadline. The slot's `db.transaction.timeout` is this budget plus a margin of 5 s (`deploy/images/neo4j-slot/neo4j.conf`) |
| `algorithms_per_cell`, `algorithm_lock_wait_seconds` | 1 and 3, the owner's final values (`api/query-api.md`, the algorithm lock) |
| `projection_max_nodes`, `projection_max_relationships` | 17,728 and 62,520: the per-request projection measured at `build_row_cap` in branch 40 (nine relationship types with `weight`, undirected, after 250 denied ids; 328.6 MiB, which a heap of 768 MiB holds; `docs/runbook.md` 3.6, NSM-02). The owner's size rule (left-out item 24 (b)); a subgraph type may set lower limits (4.2) |
| `graph_calls_per_session`, `algorithm_calls_per_person_per_hour` | **proposed, not the owner's**: drawing 07 names "calls per session and per person" without values. 4 equals `agent_guided_max_operations`; 30 per hour is a guess. Counted in memory per query API instance, like `xregion_queries_per_session` (`api/query-api.md`). The owner sets the values before branch 45 |

Two caps of drawing 07 are not in this file: the node cap is per template and is carried in the
compiled template (`node_cap`, at most `projection_max_nodes`), and the 30 s mark is a measured
target for warm answers, never a refusal. `slots_per_cell` (10) stays the cap of the slots
inside the cap: during the migration the Neo4j pool has 2 extra spare slots per cell, and a
switching agent's second slots, outside it (the delivery plan, phase H, rule 4). From branch 45
the file holds twenty numbers (eighteen of them the owner's).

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
  ontop/<contract>/mapping.obda             the Ontop mapping of one contract (7.3; until branch 54)
  ontop/<contract>/ontology.ttl             the class hierarchy Ontop loads (until branch 54)
  ontop/steward/mapping.obda                the steward mapping over the stw views (until branch 54)
  ontop/steward/lenses.json                 the steward lenses (7.3; until branch 54)
  ontop/steward/ontology.ttl                (until branch 54)
  graph/label_map.json                      ontology terms -> labels, relationship types, properties (7.13; from branch 43)
  graph/deny/<contract>.json                the deny expansion per class, as SQL on staging (7.13; from branch 43)
  graph/steward.export.json                 what the steward loaders export from the stw views (7.3; from branch 46)
  openapi/<contract>.openapi.json           one OpenAPI 3.1 document per contract (7.4)
  mcp/<contract>.tools.json                 the same operations as an MCP tool list (7.4)
  templates/<contract>/<operation>.json     compiled templates (7.5)
  templates/_platform/identity_probe.json   the build-identity probe
  templates/_platform/<name>.json           the platform's Neo4j templates: build check and publish tests (7.5; from branch 44)
  contracts/<contract>.json                 the compiled semantic contract (7.10)
  instructions/<agent>.md                   copy of the registered instructions
  questions/<agent>.json                    compiled test questions, routing form (4.5)
  questions/<agent>.tests.json              compiled test questions, test form (4.5)
  builder/<projection>.plan.json            what the builder copies and computes (7.6)
  builder/<projection>.export.json          what the builder exports to a Neo4j slot, and how it loads (7.6; from branch 43)
  ingest/<product>.plan.json                compiled mapping and tag rules (7.6)
  checks/<product>.checks.json              data checks (7.7)
  catalog/products.json  glossary.json      what ingestion registers in the catalog (7.11)
  taxonomies/<scheme>.json                  flat concept lists for the generators (7.12)
  policy/bundle/                            the OPA bundle (7.8)
  policy/data.json                          the same policy data for Python services
```

`<contract>` is each agent contract (`research`, `risk`, `client`, `trading`, `ops`) and each
system contract (`sys-sample-dashboard`).

Which image holds what (copied at image build):

| Image | Holds |
|---|---|
| `ifp/ontop` (until branch 54) | `ontop/` |
| `ifp/neo4j-slot` (from branch 42) | `templates/` (the supervisor runs only the `cypher` of a compiled template baked into the image, by template id), `graph/label_map.json` (constraints and indexes at load step 3), `builder/*.export.json` (the import options and the FastRP settings of load steps 1 and 4), `graph/steward.export.json` (the steward load sequence), `policy/data.json` (`caps`), `release.json` |
| `ifp/steward-loader` (from branch 46) | `graph/steward.export.json`, `release.json` |
| `ifp/opa` | `policy/bundle/` |
| `ifp/query-api` | `templates/`, `contracts/`, `openapi/`, `mcp/`, `graph/deny/` (from branch 45), `policy/data.json`, `release.json` |
| `ifp/llm-gateway` | `contracts/`, `instructions/`, `mcp/`, `policy/data.json`, `release.json` |
| `ifp/agent-<agent>` | that agent's `contracts/`, `mcp/`, `openapi/`, `instructions/` and `questions/<agent>.json` (the routing form; never the test form) |
| `ifp/ask-service` | `contracts/`, the routing forms `questions/<agent>.json` (never a test form), `policy/data.json`, `release.json` |
| `ifp/session-service`, `ifp/oversight-service`, `ifp/registry-api` | `policy/data.json`, `contracts/`, `release.json` |
| `ifp/projection-builder` | `builder/` (plans and, from branch 44, export plans), `templates/`, `graph/label_map.json` (from branch 44), the test forms `questions/<agent>.tests.json`, `contracts/`, `policy/data.json`, `release.json` |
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
`audit-service` (the portal, the agents, the Ontop supervisors (until branch 54), the Neo4j
supervisors, the steward loaders, `first-builds`, `tick-replay`, `welcome`) does not write the
audit event `release.loaded`; it logs the release hash on its own standard output instead.

`ifp/query-api` and `ifp/projection-builder` both fill compiled templates (7.5). They use the
same routine, `ifp_common.templates.fill(template, parameters, platform_values)`, so a question
publish test run by the builder builds exactly the query the query API would build. That holds
for the SPARQL form, until branch 54. For the Cypher form nobody fills text: both encode the
parameters with the same routine, `ifp_common.templates.encode(template, parameters)` (the
encoders of 4.4, decimals scaled), and send them to the slot's `POST /v1/run`; the supervisor
binds them (`api/neo4j-supervisor.md`).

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

### 7.3 Ontop mappings and steward lenses (until branch 54); the steward export (from branch 46)

#### Ontop mappings and steward lenses (until branch 54)

The Ontop engine's files. They stay until branch 54, while any contract or the steward route
still runs on Ontop; the Neo4j engine uses the label map of 7.13 instead.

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
target      id:link/holds_instrument/{src_id}/{dst_id} a ifp:Link ; ifp:linkRelation ifp:holdsInstrument ; ifp:linkFrom id:holding/{src_id} ; ifp:linkTo id:instrument/{dst_id} ; ifp:weight {weight}^^xsd:double ; ifp:recSource {source}^^xsd:string ; ifp:recValidFrom {valid_from}^^xsd:date ; ifp:recKnownAt {known_at}^^xsd:dateTime .
source      SELECT src_id, dst_id, weight, source, valid_from, known_at FROM "__BUILD_SCHEMA__"."e_holds_instrument"

mappingId   e_holds_instrument_link_valid_to
target      id:link/holds_instrument/{src_id}/{dst_id} ifp:recValidTo {valid_to}^^xsd:date .
source      SELECT src_id, dst_id, valid_to FROM "__BUILD_SCHEMA__"."e_holds_instrument" WHERE valid_to IS NOT NULL
]]
```

What a per-contract mapping holds:

- One node mapping per class of the contract, with the columns of the properties the contract
  has for that class (4.2) and the provenance terms. A NULL column gives no triple.
- For every relation of the contract: the plain triple, and the **link node**. The link node
  has the address `id:link/<relation in snake_case>/<src id>/<dst id>` and carries
  `ifp:linkRelation`, `ifp:linkFrom`, `ifp:linkTo`, `ifp:weight`, the four provenance terms
  (`ifp:recSource`, `ifp:recValidFrom`, `ifp:recKnownAt`, and `ifp:recValidTo` where it is
  set) from the tag columns of the relation's row, and one term `ifp:<attributeName>` per
  attribute of the relation, from the attribute's column. In the research mapping:

  ```
  mappingId   e_supplies_to_link_revenue_share_pct
  target      id:link/supplies_to/{src_id}/{dst_id} ifp:revenueSharePct {revenue_share_pct}^^xsd:decimal .
  source      SELECT src_id, dst_id, revenue_share_pct FROM "__BUILD_SCHEMA__"."e_supplies_to" WHERE revenue_share_pct IS NOT NULL
  ```

- `reach_<chain>`, `d_<name>`, `score`, `chunk` and `tick_slice` are not mapped: they have no
  ontology terms. The platform operations read `chunk` and `tick_slice` in SQL.

Build tables are real tables with real keys, so the per-contract mappings need **no lenses**.

The steward mapping (`ontop/steward/mapping.obda`) has the same targets over the views of schema
`stw` (all classes and relations, no build identity). Views give Ontop no keys, so the compiler
emits `ontop/steward/lenses.json` in Ontop's lens format, one lens per view:

```json
{
  "relations": [
    {
      "name": ["\"stwl\"", "\"holding\""],
      "baseRelation": ["\"stw\"", "\"holding\""],
      "type": "BasicLens",
      "columns": { "added": [], "hidden": [] },
      "uniqueConstraints": { "added": [ { "name": "holding_uq", "determinants": ["\"id\""] } ] },
      "nonNullConstraints": { "added": ["\"id\"", "\"source\"", "\"valid_from\"", "\"known_at\""] }
    }
  ]
}
```

The steward mapping reads the lenses (`"stwl"."holding"`), not the views directly. Each declared
key is also a data check of the steward slice. `ontop-steward` and `ontop-steward-allwalls` use
the same mapping and lenses; they differ only in the database role they sign in with.

#### The steward export (Neo4j, from branch 46)

The steward copies of drawing 07 are loaded from the same views of schema `stw` (`data-model.md`,
2.9); there are no lenses. Two loaders (`steward-loader-ro-<cell>` signed in as `steward_ro`,
`steward-loader-allwalls-<cell>` as `steward_allwalls`; `api/jobs.md`) read the views as their
own role, so row-level security decides the rows exactly as it does for the Ontop (until branch 54) steward
endpoints today, and write a copy into their own volume. The standby instance of their copy
loads it (`api/neo4j-supervisor.md`, the steward load sequence). The compiler writes what they
export, `generated/graph/steward.export.json`:

```json
{
  "version": 1,
  "label_map": "sha256:...",
  "nodes": [
    { "view": "stw.holding", "label": "Holding", "file": "nodes_Holding.csv", "order_by": ["id"],
      "columns": [ { "column": "id", "header": "id:ID" },
                   { "column": "weight_pct", "header": "weightPct:long", "scale": 1 },
                   { "column": "walls", "header": "walls:string[]" },
                   { "column": "residency", "header": "residency" },
                   { "column": "valid_from", "header": "validFrom:date" },
                   { "column": "known_at", "header": "knownAt:datetime" },
                   { "column": "source", "header": "source" } ] }
  ],
  "relationships": [
    { "view": "stw.rel_holds_instrument", "type": "HOLDS_INSTRUMENT", "file": "rels_HOLDS_INSTRUMENT.csv",
      "order_by": ["src_id", "dst_id"],
      "columns": [ { "column": "src_id", "header": ":START_ID" }, { "column": "dst_id", "header": ":END_ID" } ] }
  ],
  "allwalls_only": [
    { "view": "stw.rejected_record", "label": "RejectedRecord", "file": "nodes_RejectedRecord.csv", "order_by": ["id"] }
  ],
  "stamp": { "file": "stamp.json", "label": "LoadStamp", "properties": ["role", "loadedAt", "batch", "recordedUpTo"] },
  "import": { "id_type": "string", "array_delimiter": ";", "ignore_empty_strings": true, "threads": 1 },
  "indexes": [ { "label": "Holding", "property": "id", "kind": "unique" } ]
}
```

| Item | Rule |
|---|---|
| What a copy holds | every class and relation of the ontology as its `stw` view shows it to the loader's role: the current slice (2.8 with `:as_of` = the load date, `:known_at` = the load time), frozen at load. The `steward_ro` copy holds rows behind no wall only; the `steward_allwalls` copy every row and the quarantine (`stw.rejected_record`, label `RejectedRecord`, written only by the allwalls loader: `allwalls_only`). Series (`ts`) are not copied; the steward lenses had none either |
| Decimals, dates | as in a slot (2.4): scaled integers, DATE and DATETIME |
| The load stamp | `stamp.json` holds `role` = `current_user` of the loader's PostgreSQL session (`steward_ro` or `steward_allwalls`, the role row-level security really applied), `loaded_at` (the moment the loader read the views), `batch` (the newest ingest batch id the copy contains) and `recorded_up_to` (the largest `recorded_at` it read). The loader writes it into the copy as the one `:LoadStamp` node. An instance refuses a copy whose stamped role is not its own (`api/neo4j-supervisor.md`) |
| No GDS, no FastRP | a steward copy has no `_fastrp` property and no `:Build` node; GDS is not loaded on a steward instance |
| Order | every file sorted by its `order_by`, imported with one thread, as a slot (7.6) |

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
the error shape in `README.md`. The `Envelope` is the form from branch 45 that `api/query-api.md`
5.1 fills: `kind` includes `traversal` and `algorithm`; `completion` and `engine` are required in the
body (null, or the objects of `tokens.md` 4.3, the Ontop engine with `gds` and `seed` null, the
Neo4j engine with both set); `marks` (`[]`, `["derived"]` or `["derived", "model-derived"]`) and
`provenance.walls` (null or a list of strings) are required in every fact. An envelope stored
before branch 45 does not pass it; readers of stored envelopes follow `tokens.md` 4.4.)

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

`generated/templates/<contract>/<operation>.json` - what the query API loads, and, from branch
42, what the Neo4j slot's supervisor runs by template id. During the migration one compiled
template carries the SPARQL form (until branch 54) beside the Cypher form and states which
engines it supports (`engines`); the query API refuses to start when a contract it runs on
`neo4j` has a template without `neo4j` in `engines` (`api/query-api.md`).

#### The SPARQL form (until branch 54)

For the SPARQL form the compiler has:

1. checked the SPARQL (it parses; only contract terms; no forbidden constructs; every
   `?_p_<name>` is a declared parameter and every declared parameter is used);
2. replaced each `?_p_<name>` by a slot `{{name}}` and named its encoder; added the `xsd:`
   prefix declaration when the template has none;
3. **inserted the build-identity check** (the four `{{_...}}` slots, filled by the query API from
   the session token and the registry, never from the request). A template without it cannot be
   produced;
4. inserted the provenance pattern for `provenance_of` (an entity or a link node). Both
   insertions go into the outermost `WHERE` group. A template with `aggregate: true` gets the
   identity check and no provenance pattern: its SPARQL has no `?_prov_` variable and its
   compiled `result.subject` is `{ "var": null, "class": null, "label": ... }`;
5. written the `scale` of every column of type `decimal` (2.4, 4.4).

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
  "sparql": "PREFIX ifp: <https://ifp.example/ontology#>\nPREFIX xsd: <http://www.w3.org/2001/XMLSchema#>\nSELECT ?holding ?fund ?fund_name ?instrument ?instrument_name ?weight_pct ?_prov_source ?_prov_valid_from ?_prov_valid_to ?_prov_known_at\nWHERE {\n  ?_build a ifp:Build ; ifp:buildId {{_build_id}} ; ifp:buildProjection {{_projection}} ; ifp:buildWallScope {{_wall_scope}} ; ifp:buildRegion {{_region}} .\n  {{fund}} a ifp:Fund ; ifp:name ?fund_name ; ifp:hasPortfolio ?portfolio .\n  ?holding a ifp:Holding ; ifp:heldIn ?portfolio ; ifp:holdsInstrument {{instrument}} ; ifp:weightPct ?weight_pct .\n  {{instrument}} ifp:name ?instrument_name .\n  BIND ({{fund}} AS ?fund)\n  BIND ({{instrument}} AS ?instrument)\n  ?holding ifp:recSource ?_prov_source ; ifp:recValidFrom ?_prov_valid_from ; ifp:recKnownAt ?_prov_known_at .\n  OPTIONAL { ?holding ifp:recValidTo ?_prov_valid_to }\n}\nORDER BY ?holding\nLIMIT 101",
  "result": {
    "subject": { "var": "holding", "class": "ifp:Holding", "label": "{fund_name} / {instrument_name}" },
    "columns": [
      { "name": "fund", "var": "fund", "type": "entity" },
      { "name": "instrument", "var": "instrument", "type": "entity" },
      { "name": "weight_pct", "var": "weight_pct", "type": "decimal", "scale": 1 }
    ],
    "statement": "{fund_name} holds {instrument_name} at a weight of {weight_pct}%.",
    "limit": 100
  },
  "source_sha256": "sha256:0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0"
}
```

Platform slots are encoded as `string`. The compiler adds `LIMIT` after the template's
`ORDER BY`; it is `limit + 1`, so the query API can set `truncated`. A column of type `enum`
keeps its `values`.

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
(the query API refuses to start otherwise). The member goes in branch 54 with `QUERY_ENGINE`.

#### The Cypher form (from branch 43; `ontop` stays in `engines` until branch 54)

For the Cypher form (4.4) the compiler has:

1. parsed the `.cypher` file into a syntax tree with `ifp_common.cypher` and checked every node
   of it against the closed allow-list of 4.4, the contract's terms and the label map (7.13);
   every rule of 4.4 that the SPARQL form (until branch 54) had holds under the same name;
2. named the encoder of every parameter and, for a decimal parameter, the scale it is bound at
   (`cypher_parameters`);
3. **inserted the `:Build` match** as the first clause:
   `MATCH (_b:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, region: $_region})`.
   The supervisor binds the four values from the checked request (`api/neo4j-supervisor.md`): a
   wrong build returns nothing. A template without it cannot be produced;
4. inserted the provenance columns for `provenance_of` (a node or a relationship):
   `<var>.source AS _prov_source, <var>.validFrom AS _prov_valid_from, <var>.validTo AS
   _prov_valid_to, <var>.knownAt AS _prov_known_at`, and, for a traversal or an algorithm,
   `_prov_walls`. A total gets the `:Build` match and no provenance column;
5. for `kind: traversal` and `kind: algorithm` only: inserted `$deny` on every node the query
   touches (4.4, "The deny filter"); look-ups get none;
6. scaled every decimal literal by the scale of the property it is compared with;
7. added `LIMIT <limit + 1>` after the final `ORDER BY` (`node_cap` for a traversal);
8. for an algorithm template: written the count, the projection, the estimate, the stream call
   and the mapping back (4.4, "Algorithm templates");
9. written the `scale` of every column of type `decimal`.

The compiled template of 4.4's example, as it is after the Risk switch (branch 49), with both
forms:

```json
{
  "contract": "risk",
  "operation": "fund_holding_weight",
  "version": "1.0.0",
  "kind": "graph",
  "engines": ["neo4j", "ontop"],
  "aggregate": false,
  "identity_check": true,
  "deny": false,
  "parameters": [
    { "name": "fund", "encoder": "entity", "class": "fund", "required": true },
    { "name": "instrument", "encoder": "entity", "class": "instrument", "required": true }
  ],
  "platform_slots": ["_build_id", "_projection", "_wall_scope", "_region"],
  "sparql": "<the SPARQL form shown above; until branch 54>",
  "cypher": "MATCH (_b:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, region: $_region})\nMATCH (fund_node:Fund {id: $fund})-[:HAS_PORTFOLIO]->(:Portfolio)<-[:HELD_IN]-(holding:Holding)-[:HOLDS_INSTRUMENT]->(instrument_node:Instrument {id: $instrument})\nRETURN holding.id AS holding, $fund AS fund, fund_node.name AS fund_name, $instrument AS instrument, instrument_node.name AS instrument_name, holding.weightPct AS weight_pct, holding.source AS _prov_source, holding.validFrom AS _prov_valid_from, holding.validTo AS _prov_valid_to, holding.knownAt AS _prov_known_at\nORDER BY holding\nLIMIT 101",
  "cypher_parameters": [
    { "name": "fund", "encoder": "entity", "scale": null },
    { "name": "instrument", "encoder": "entity", "scale": null }
  ],
  "node_cap": null,
  "size_rule": null,
  "traversal": null,
  "algorithm": null,
  "result": {
    "subject": { "var": "holding", "class": "ifp:Holding", "label": "{fund_name} / {instrument_name}" },
    "columns": [
      { "name": "fund", "var": "fund", "type": "entity" },
      { "name": "instrument", "var": "instrument", "type": "entity" },
      { "name": "weight_pct", "var": "weight_pct", "type": "decimal", "scale": 1 }
    ],
    "statement": "{fund_name} holds {instrument_name} at a weight of {weight_pct}%.",
    "limit": 100
  },
  "source_sha256": "sha256:0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0",
  "cypher_source_sha256": "sha256:1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f00f"
}
```

The members added for the Neo4j engine:

| Member | Type | Meaning |
|---|---|---|
| `engines` | array of strings | `["ontop"]` (a `.rq` only, until its switch), `["neo4j", "ontop"]` (both forms, during and after the switch, until branch 54) or `["neo4j"]` (a traversal, an algorithm, and every template from branch 54). Sorted |
| `kind` | string | `graph`, `traversal` or `algorithm` (4.4). It is also the policy's `request.kind` for a template call: `template` for `graph` (unchanged), `traversal`, `algorithm` (`api/opa-policy.md`) |
| `cypher` | string or null | the compiled Cypher text; null when `engines` has no `neo4j`. For an algorithm it is null and the texts are in `algorithm` |
| `cypher_parameters` | array | per declared parameter: `name`, `encoder` (4.4), `scale` (the scale a decimal is bound at; null otherwise) |
| `deny` | boolean | true for `traversal` and `algorithm`: the query API sends the expanded deny list in `deny` of `POST /v1/run`, and the supervisor binds it as `$deny`; false: a `deny` in the request is refused |
| `node_cap` | integer or null | the template's node cap (4.4), at most `caps.projection_max_nodes`; null for a look-up |
| `size_rule` | object or null | algorithm only: `{ "max_nodes", "max_relationships" }` of the subgraph type (4.2), at most the caps |
| `traversal` | object or null | traversal only: `{ "form": "stepwise" or "bounded", "seed", "frontier_column", "step": <the compiled step text> }`; the supervisor binds `$_frontier` and `$_visited` |
| `algorithm` | object or null | algorithm only: `{ "name", "subgraph", "parameters", "max_iterations", "max_levels", "random_seed": 42, "concurrency": 1, "count": <text>, "project": <text>, "estimate": <text>, "stream": <text> }`; `stream` includes the mapping back. The supervisor runs them in this order and drops `$_graph` in `finally`. For `jaccard` and `cosine` (stream-only, 4.4): `count` and `stream` are texts, `project` and `estimate` are null, and no text names `$_graph`; the supervisor runs the count, then the stream, and projects, tracks and drops nothing. A null `project` or `estimate` on any other algorithm is malformed (the supervisor drops the template, `template_malformed`) |
| `cypher_source_sha256` | string or null | the SHA-256 of the `.cypher` file (of the `.yaml` for an algorithm) |

Rules: every `cypher`, `traversal.step` and `algorithm` text holds the `:Build` match; a `deny:
true` template holds `$deny` on every node; no text holds a literal value of a parameter. The
supervisor binds only `$_build_id`, `$_projection`, `$_wall_scope`, `$_region`, `$deny`,
`$_graph`, `$_frontier`, `$_visited` and the declared parameters, and refuses a template id that
is not in its baked `templates/` or whose `engines` lacks `neo4j` (404 `template_not_found`).

**The platform's Neo4j templates** (`generated/templates/_platform/<name>.json`, from branch 44).
Written by the compiler for every build, outside the team checker (they read the properties
`walls` and `residency`, which team text may not name). Each has the `:Build` match. They run
through `POST /v1/run` like any template; all but `build_node` are admitted only for a
`build_test` session (`api/neo4j-supervisor.md`).

| Template id | What it returns | Used by |
|---|---|---|
| `_platform/build_node` | the `:Build` node's `buildId`, `projection`, `wallScope`, `region`, `asOf`, `knownAt` | the supervisor (load step 6, and every 30 s while ready); the builder's publish test ":Build equals `build_identity`" |
| `_platform/publish_counts` | the number of nodes per label and of relationships per type | the builder: equal to the staging row counts |
| `_platform/publish_walls` | the number of nodes and relationships with a `walls` element outside the parameter `walls` (the build's walls) | the builder: must be 0 (the wall recount of the Neo4j copy) |
| `_platform/publish_residency` | the number of nodes and relationships whose `residency` is not `GLOBAL` and not the parameter `region` | the builder: must be 0 |
| `_platform/write_probe` | a `CREATE` of one node; the only compiled text with a write clause | the builder: must be refused by the read-only database (`write_refused`) |

Their form: the member set of the other templates (`contract` `_platform`, `operation`, `version`,
`kind` `graph`, `engines` `["neo4j"]`, `cypher`, `cypher_parameters`, `platform_slots`, `deny` false,
`node_cap`, `size_rule`, `traversal` and `algorithm` null). Parameters: `publish_walls` takes `walls`
(a list of strings), `publish_residency` takes `region` (a string), the others none. Columns:
`build_node` returns the six values in the order above (the supervisor reads them by position);
`publish_counts` returns one row per node label and per relationship type, `kind` (`label` or
`type`), `name`, `n`, the `:Build` node counted (S3n wants exactly one); `publish_walls` and
`publish_residency` return one row with one column `outside` (0 on a sound copy; a node or a
relationship without `residency` counts as outside, since staging holds it `NOT NULL`).

#### The identity probe (its SPARQL form until branch 54)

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

The SPARQL form (until branch 54) goes through the Ontop slot; the SQL form is used on the
query API's own connection as the build's reader (whose `search_path` is the build schema). A
mismatch is a refusal, 409 `build_identity_mismatch`, with an alarm - never an empty answer.

For a contract on the Neo4j engine the query API runs the SQL form only, on the staging schema
(step 12 of `api/query-api.md`): the `:Build` match inside every compiled Cypher text and the
supervisor's own check of `:Build` every 30 s (`_platform/build_node`) take the place of the
`ASK`. The member `sparql` is kept until branch 54.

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
      "columns": [ { "name": "quantity", "type": "numeric", "scale": 0 }, { "name": "weight_pct", "type": "numeric", "scale": 1 } ] }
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
                "text": "{heldIn.name} holds {holdsInstrument.name}: weight {weightPct} percent, quantity {quantity}.",
                "refs": [ [ { "edge": "e_held_in", "reverse": false } ],
                          [ { "edge": "e_holds_instrument", "reverse": false } ],
                          [ { "edge": "e_holds_instrument", "reverse": false }, { "edge": "e_issued_by", "reverse": false } ] ] } ],
  "series": [ { "kind": "factor_return", "subject_table": "n_risk_factor", "window_days": 30 },
              { "kind": "macro_value", "subject_table": "n_macro_indicator", "window_days": 365 } ],
  "extraction": { "enabled": false }
}
```

The example is cut short: it shows one node, one edge and four of the plan's sources.

More rules for the plan:

- A node's `columns` are the properties the contract has for the class (4.2), no others. A
  decimal column carries its `scale` (2.4); the builder needs it for chunk texts.
- An edge whose relation has attributes lists them:
  `"attributes": [ { "name": "revenue_share_pct", "type": "numeric", "scale": 1 } ]` (left out
  when there are none). A weight read from an attribute is
  `{ "kind": "attribute", "table": "e_supplies_to", "column": "revenue_share_pct", "scale": "0.01" }`.
- A chunk's `refs` holds the paths along which the chunk references entities: one path per
  `{relation.property}` placeholder of the text and one per path of the spec's `refs`. Every
  entity on a path is referenced, at each step. The subject itself is always referenced and
  is not listed.

Rules for `sources`:

- It lists every data product one of the plan's record tables is fed by, sorted.
- A product with `ingest: { mode: stream }` (in the demo: `market.ticks`) is never listed and no
  plan copies `ts.tick`. Ticks reach an answer only through `live.latest_value`
  (`latest_value`), which is not part of a build. The compiler refuses a projection that names a
  stream product (`stream_source_in_plan`).
- For each series step, `window_days` is the length of the window defined in `data-model.md`,
  section 2.8.

`generated/builder/<projection>.export.json` (from branch 43; used from branch 44) - the export
plan: how the builder turns a locked build into the CSV files a Neo4j slot imports, and how the
slot loads them (drawing 07, "Publish"; `api/projection-builder.md`; `api/neo4j-supervisor.md`,
the load sequence). The builder reads the staging tables as the build's reader `r_<hex>`, after
the lock (it has no right left on the schema then: `data-model.md`, 3.2), writes the files sorted
by id into the slot's `export/` folder on `<cell>-slots`, and deletes them after load step 7 or
on failure.

```json
{
  "projection": "risk",
  "version": "1.0.0",
  "label_map": "sha256:...",
  "nodes": [
    { "build_table": "n_holding", "label": "Holding", "file": "nodes_Holding.csv", "order_by": ["id"],
      "columns": [ { "column": "id", "header": "id:ID" },
                   { "column": "quantity", "header": "quantity:long", "scale": 0 },
                   { "column": "weight_pct", "header": "weightPct:long", "scale": 1 },
                   { "column": "walls", "header": "walls:string[]" },
                   { "column": "residency", "header": "residency" },
                   { "column": "valid_from", "header": "validFrom:date" },
                   { "column": "valid_to", "header": "validTo:date" },
                   { "column": "known_at", "header": "knownAt:datetime" },
                   { "column": "source", "header": "source" } ] }
  ],
  "relationships": [
    { "build_table": "e_holds_instrument", "type": "HOLDS_INSTRUMENT", "file": "rels_HOLDS_INSTRUMENT.csv",
      "order_by": ["src_id", "dst_id"],
      "columns": [ { "column": "src_id", "header": ":START_ID" }, { "column": "dst_id", "header": ":END_ID" },
                   { "column": "weight", "header": "weight:double" },
                   { "column": "walls", "header": "walls:string[]" }, { "column": "residency", "header": "residency" },
                   { "column": "valid_from", "header": "validFrom:date" }, { "column": "valid_to", "header": "validTo:date" },
                   { "column": "known_at", "header": "knownAt:datetime" }, { "column": "source", "header": "source" } ] }
  ],
  "build_node": { "build_table": "build_identity", "label": "Build", "file": "nodes_Build.csv",
                  "columns": [ { "column": "build_id", "header": "buildId" }, { "column": "projection", "header": "projection" },
                               { "column": "wall_scope", "header": "wallScope" }, { "column": "region", "header": "region" },
                               { "column": "as_of", "header": "asOf:date" }, { "column": "known_at", "header": "knownAt:datetime" } ] },
  "not_exported": ["chunk", "d_similar_portfolio", "manifest", "reach_portfolio_issuer", "score", "source_stamp",
                   "tick_slice", "withheld_count"],
  "import": { "id_type": "string", "array_delimiter": ";", "ignore_empty_strings": true, "threads": 1,
              "max_off_heap_memory": "256m" },
  "constraints": [ { "label": "Holding", "property": "id", "kind": "unique" } ],
  "fastrp": { "property": "_fastrp", "embedding_dimension": 256, "random_seed": 42, "concurrency": 1,
              "node_labels": "all", "relationship_types": "all" }
}
```

Rules for the export plan:

- **Only `n_`, `e_` and `build_identity` are exported.** `d_<name>`, `score`, `reach_<chain>`,
  `chunk`, `tick_slice`, `source_stamp`, `manifest` and `withheld_count` stay in staging and are
  listed in `not_exported` (4.3; drawing 07, the mapping table). The query API reads vectors,
  series slices, stamps and the deny expansion on staging as `r_<hex>`.
- **Sorted.** Every file is sorted by `order_by` (the build table's primary key), and the import
  runs with one thread (`threads: 1`): only so do two loads of one build give the same internal
  node ids, so the same FastRP vectors and community partitions (measured, branch 40, fact 5; the
  owner's decision, left-out item 24 (a)).
- **Headers** follow the import syntax measured in branch 40 (NSF-09): `id:ID`, `:START_ID`,
  `:END_ID`, typed columns (`:long`, `:double`, `:date`, `:datetime`, `:string[]`). Ids are one
  id space: business ids are unique across classes. An empty `valid_to` stays absent.
- **Decimals** are written as scaled integers (2.4, the column's `scale`): the builder fails the
  build with `decimal_out_of_range` when a value's scaled form is outside the signed 64-bit
  range, before anything is written to the slot.
- **The `:Build` node** carries the build's identity and time pair; the publish test compares it
  with `build_identity` (`_platform/build_node`, 7.5). It has no relationship.
- **`constraints`**: one uniqueness constraint on `id` per label (and so an index), created at
  load step 3 and online before step 4.
- **`fastrp`**: the settings of load step 4, `gds.fastRP.write` on a native projection of every
  label and relationship type (measured, branch 40: 3.1 s at the cap). The seed is the same for
  every build and is written in every receipt (`api/audit-service.md`).
- The plan holds only the columns of the build tables (4.2): a column the contract does not have
  for a class is in neither file.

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

In a relation write, `resolve` is the rule of the `to` end and `src_resolve` (the same shape)
the rule of the `from` end. Each of the two is written only when the mapping says `must_exist`;
it is left out when the mapping says `none` or nothing. A relation write may also hold
`columns` (attribute column to source column, as in an entity write). A series write holds
`table` (`ts.series_value` or `ts.tick`), `series_id`, `subject` (`table`, `id`, `resolve`),
`kind`, `ts`, `value`, `unit` and, when the mapping has one, `when`.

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
    { "id": "holdings.weight_pct.scale", "object": "holdings", "kind": "scale", "column": "weight_pct", "scale": 1, "severity": "reject" },
    { "id": "holdings.reported_at.not_future", "object": "holdings", "kind": "not_future", "column": "reported_at", "severity": "score" }
  ]
}
```

Check kinds:

| Kind | A row passes when | Comes from |
|---|---|---|
| `required` | the column is present and not null | `required: true` in the data contract; `sh:minCount 1` in the shape |
| `datatype` | the value has the type | `sh:datatype` of the property; `ifp:datatype` of an attribute |
| `scale` | a decimal value has at most `scale` decimals | `ifp:scale` of the property or attribute (2.4) |
| `pattern` | the text matches | `sh:pattern` |
| `range` | the value is between `min` and `max` (either may be missing) | `sh:minInclusive`, `sh:maxInclusive` of the property or attribute |
| `in` | the value is one of the list | `sh:in` of the property or attribute |
| `unique` | no other row of the file has the same primary key | the primary key of the data contract |
| `not_future` | a date is not later than the UTC day on which the batch started; a timestamp is not later than the batch's start | a custom quality rule of the data contract (3.2) |

`severity` is `reject` for every check that comes from a shape, an attribute or the primary
key; a custom quality rule states its own. There is no check kind for "at least one link": a
link that must exist is enforced by `required` on the column that holds the other end's id,
together with `resolve: must_exist` in the mapping (3.3).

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
    "caps": { "build_row_cap": 50000, "chain_depth_cap": 4, "requested_build_ttl_hours": 24, "requested_builds_per_person_per_day": 3,
              "session_ttl_seconds": 600, "slots_per_cell": 10, "xregion_min_group_size": 5,
              "xregion_queries_per_session": 3, "xregion_sessions_per_person_per_day": 20 },
    "contracts": {
      "risk": { "caller": { "agent": "risk", "kind": "agent" }, "operations": ["factor_exposure_changes", "fund_holding_weight", "holding_totals", "portfolio_factor_exposures", "portfolio_overview"],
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
role, wall scope and wall, the complete `caps` (all nine numbers, as shown), every rule of
`model_routing` with its `routes`, and the full `standing_builds` list. Keys under `ifp`:

| Key | From | Shape |
|---|---|---|
| `caps` | `policy/caps.yaml` | the nine numbers; twenty from branch 45 (section 5) |
| `contracts` | every `contract.yaml` | per contract: `caller`, `operations` (names), `platform_operations`, `projection`, `purpose`, `surface`; from branch 45 also `operation_kinds` (operation name to `graph`, `traversal` or `algorithm`), so the policy can decide on `request.kind` (`api/opa-policy.md`). Everything else about a contract is in `contracts/<contract>.json` (7.10) |
| `model_routing` | `policy/model_routing.yaml` | `routes`, `rules`, `prefer`, `on_none`, unchanged |
| `purposes` | `policy/purposes.yaml` | per purpose: `agent` or `session_kind` |
| `role_agents` | `policy/role_agents.yaml` | per role: `agents` (the default first) |
| `standing_builds` | `policy/wall_scopes.yaml` | array of `{ agent, scope }` |
| `wall_scopes` | `policy/wall_scopes.yaml` | per scope id: `cell`, `label`, `region`, `slug`, `walls` |
| `walls` | `policy/walls.yaml` | per wall id: `cell`, `kind`, `label` |

`plan_mode` appears in `model_routing.routes` and as gateway settings
(`LOCAL_PLAN_MODE`, `HOSTED_PLAN_MODE`). The policy file is the default; a gateway setting that is
not empty wins, and the gateway logs the value it uses at start.

OPA decision paths (input and result are fixed by the policy contract of the access zone):
`ifp/session/allow`, `ifp/query/allow`, `ifp/model/routes`, `ifp/build/allow`.

### 7.9 Release fingerprint (`generated/release.json`; its `ontop/` files until branch 54)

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
    "graph": "sha256:...",
    "templates": "sha256:...",
    "policy": "sha256:bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aa",
    "checks": "sha256:...",
    "record_migrations": "sha256:..."
  },
  "contract_versions": { "risk": "1.0.0", "sys-sample-dashboard": "1.0.0" },
  "instructions": { "risk": "sha256:..." },
  "files": { "ontop/risk/mapping.obda": "sha256:...", "graph/label_map.json": "sha256:..." }
}
```

`mappings` is the part of the files under `ontop/` (until branch 54; it goes with them). `graph`
(from branch 43) is the part of the files under `graph/` and of the export plans
`builder/*.export.json`: the label map, the deny expansions and the steward export. An envelope's
`versions.mapping` quotes `mappings` while its contract runs on Ontop (until branch 54) and `graph`
once it runs on Neo4j (`tokens.md`, 4.3).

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
    { "aggregate": false, "name": "factor_exposure_changes",
      "summary": "Factor exposures of one portfolio with their change over the last week." },
    { "aggregate": false, "name": "fund_holding_weight",
      "summary": "Weight of one instrument in one fund's portfolio." },
    { "aggregate": true, "name": "holding_totals",
      "summary": "Number of holdings of the mandate portfolio, by weight band." },
    { "aggregate": false, "name": "portfolio_factor_exposures",
      "summary": "Factor exposures of one portfolio." },
    { "aggregate": false, "name": "portfolio_overview",
      "summary": "Value, currency and benchmark of one portfolio." }
  ],
  "owner": "risk-team",
  "platform_operations": ["catalog_lookup", "request_build", "semantic_search", "series_at"],
  "projection": "risk",
  "purpose": "risk_oversight",
  "surface": "rest",
  "terms": {
    "classes": ["ifp:Benchmark", "ifp:FactorExposure", "ifp:Fund", "ifp:Holding", "ifp:Instrument",
                "ifp:Issuer", "ifp:MacroIndicator", "ifp:Mandate", "ifp:Portfolio", "ifp:RiskFactor"],
    "properties": { "ifp:Mandate": ["ifp:name"] },
    "relations": ["ifp:benchmarkedAgainst", "ifp:exposureOf", "ifp:hasMandatePortfolio", "ifp:hasPortfolio",
                  "ifp:heldIn", "ifp:holdsInstrument", "ifp:issuedBy", "ifp:sensitiveTo", "ifp:toFactor"]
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
| `operations` | array of objects | the templates | sorted by `name`. `name`; `summary` (the template's `summary`, the line `ask-service` shows as progress); `aggregate` (boolean); from branch 43 also `kind` (`graph`, `traversal`, `algorithm`) and `engines` (as in 7.5) |
| `subgraphs`, `defining_relations` | object, array | `contract.yaml` (4.2) | from branch 43; `{}` and `[]` when the contract has none. For a system contract: those of the projection's own contract |
| `platform_operations` | array of strings | `contract.yaml` | sorted |
| `guarantees.max_build_age_hours` | integer | `contract.yaml` | the value services call `max_age_hours` when they show it |
| `guarantees.min_quality_score` | string | `contract.yaml` | |
| `max_steps` | integer or null | `agent.yaml` | model steps per run; null for a system contract |
| `terms` | object | `contract.yaml` | `classes`, `relations` (sorted), `properties` (class to sorted list; `{}` when no class is narrowed). For a system contract: the `terms` of the projection's own contract |

The cross-region form of an aggregate operation (7.4) is not a separate entry: it exists for
exactly the operations with `aggregate: true`. In the demo that is `holding_totals`
(`demo-world.md`, sections 3 and 8).

**Quality below the contract's floor.** `guarantees.min_quality_score` has no field of its own in
a fact. A reader compares `provenance.quality_score` of the fact (`tokens.md`, 4.4) with the
contract's `min_quality_score`; a lower or null score is shown as "below the quality target". A
fact of a total is exempt: its score is null by rule (4.4) and says nothing about quality. The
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
      "contract": { "apiVersion": "v3.2.0", "kind": "DataContract", "id": "internal.holdings" },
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
relation, value property, relation attribute and taxonomy concept, with the fields `term`,
`kind` (`class`, `relation`, `property`, `attribute`, `concept`), `label`, `other_names` (array
of strings: the `skos:altLabel` values, sorted; may be empty), `definition`, `domain`,
`fibo_iri` (string or null) and `describes_person` (boolean), sorted by `term`.

| Kind | `term` | `domain` | `fibo_iri`, `describes_person` |
|---|---|---|---|
| `class` | `ifp:Issuer` | its `ifp:domain` | its FIBO link or null; its person mark |
| `relation`, `property` | `ifp:issuedBy`, `ifp:weightPct` | its `ifp:domain` | null; false |
| `attribute` | `ifp:revenueSharePct` (label and definition from the attribute's declaration) | the domain of its relation | null; false |
| `concept` | the concept's address with the prefix: `tax:sector-standin/A1`; label = its `skos:prefLabel` | the domain of the scheme's concept class | null; false |

Platform terms of `ifp.ttl` (2.2), the marks, the domains, the core graphs and the schemes
themselves are not glossary entries.

### 7.12 Taxonomy lists (`generated/taxonomies/<scheme>.json`)

One file per scheme of `ontology/taxonomies/`, read by the generators (`ifp/seed-data`).
`<scheme>` is the scheme's local name.

```json
{
  "concept_class": "ifp:SectorNode",
  "concepts": [
    { "broader": null, "code": "A", "id": "SEC-A", "label": "Stand-in Sector A", "level": 1 },
    { "broader": "A", "code": "A1", "id": "SEC-A1", "label": "Stand-in Group A1", "level": 2 },
    { "broader": "A1", "code": "A1a", "id": "SEC-A1a", "label": "Stand-in Industry A1a", "level": 3 }
  ],
  "id_prefix": "SEC-",
  "label": "Stand-in sector hierarchy",
  "levels": 3,
  "scheme": "sector-standin",
  "stand_in_for": "GICS / ICB",
  "synthetic": true
}
```

`concepts` holds every concept of the scheme, sorted by `code` (the example is cut short: the
real file has 40). `code` is the `skos:notation`; `id` is `id_prefix` + `code`; `label` is the
`skos:prefLabel`; `broader` is the code of the `skos:broader` concept, or null; `level` is
`ifp:level` (1 for every concept of a scheme with one level).

### 7.13 The label map and the deny expansion (Neo4j, from branch 43)

**`generated/graph/label_map.json`** - the ontology-to-label map: the one place where an ontology
term becomes a Neo4j name (drawing 07, "Ontology mapping"). One file for the whole ontology; a
contract's `terms` limit which part of it a template may use (4.2). Read by the compiler's
checker, the builder (the export plan), the slot (constraints at load step 3) and the steward
loaders.

```json
{
  "version": 1,
  "ontology_version": "1.0.0",
  "classes": {
    "ifp:Holding": { "label": "Holding", "build_table": "n_holding", "key": "id",
                     "properties": { "ifp:quantity": { "property": "quantity", "column": "quantity", "type": "decimal", "scale": 0 },
                                     "ifp:weightPct": { "property": "weightPct", "column": "weight_pct", "type": "decimal", "scale": 1 } } }
  },
  "relations": {
    "ifp:holdsInstrument": { "type": "HOLDS_INSTRUMENT", "build_table": "e_holds_instrument",
                             "from": "ifp:Holding", "to": "ifp:Instrument", "attributes": {} },
    "ifp:suppliesTo": { "type": "SUPPLIES_TO", "build_table": "e_supplies_to", "from": "ifp:Issuer", "to": "ifp:Issuer",
                        "attributes": { "ifp:revenueSharePct": { "property": "revenueSharePct", "column": "revenue_share_pct",
                                                                 "type": "decimal", "scale": 1 } } }
  },
  "tags": { "walls": "walls", "residency": "residency", "valid_from": "validFrom", "valid_to": "validTo",
            "known_at": "knownAt", "source": "source", "weight": "weight" },
  "build": { "label": "Build", "properties": { "buildId": "build_id", "projection": "projection", "wallScope": "wall_scope",
                                               "region": "region", "asOf": "as_of", "knownAt": "known_at" } },
  "platform_properties": { "_fastrp": { "type": "float[]", "dimension": 256 } },
  "not_imported": ["chunk", "d_*", "manifest", "reach_*", "score", "source_stamp", "tick_slice", "withheld_count"]
}
```

| Ontology (OWL) | Property graph in a slot | Rule |
|---|---|---|
| class | node label | the class's local name: `ifp:Holding` -> `:Holding`; one label per node, exactly the class |
| object property | relationship type | the local name in upper snake case: `ifp:holdsInstrument` -> `:HOLDS_INSTRUMENT`, `ifp:suppliesTo` -> `:SUPPLIES_TO`; direction from subject to object |
| `ifp:Link` (an `e_<relation>` row with attributes) | the relationship itself | its attributes, `weight` and provenance are relationship properties; never a node of its own (shared-neighbour similarity and hop counts stay right); `provenance_of` a link -> that relationship |
| datatype property, relation attribute | property | the local name (`weightPct`, `revenueSharePct`); decimals as scaled integers with the scale here (2.4); `dateTime` in UTC |
| the tag columns `walls`, `residency`, `valid_from`, `valid_to`, `known_at`, `source` | properties on every node and relationship | `walls`, `residency`, `validFrom`, `validTo`, `knownAt`, `source`. `walls` feeds the union rule of derived values and the publish wall test; the provenance columns are inserted by the compiler (7.5) |
| entity id | the node property `id` | unique across labels; a uniqueness constraint per label |
| `d_<name>`, `score`, `reach_<chain>`, `chunk`, `tick_slice` and the bookkeeping tables | not imported | they stay in staging (4.3; restriction rule; no centrality) |
| a build = one time pair (`ifp:Build`) | one `:Build` node | `buildId`, `projection`, `wallScope`, `region`, `asOf`, `knownAt`; the compiler matches it in every query (7.5) |
| FastRP, written at load step 4 | the node property `_fastrp` | a list of 256 floats; read only by the compiler's `cosine` text; never returned in a column |

**`generated/graph/deny/<contract>.json`** - the deny expansion of one contract (drawing 07, "the
compiled contract's defining relations"; review 4, finding 15). The query API runs it on the
staging schema of the build, as `r_<hex>`, before every traversal and algorithm, and sends the
result as `deny` in `POST /v1/run` (`api/query-api.md`). It is never logged and never stored.

```json
{
  "contract": "risk",
  "rounds": 2,
  "steps": [
    { "relation": "ifp:holdsInstrument", "deny": "subject",
      "sql": "SELECT src_id FROM e_holds_instrument WHERE dst_id = ANY($1::text[])" },
    { "relation": "ifp:issuedBy", "deny": "subject",
      "sql": "SELECT src_id FROM e_issued_by WHERE dst_id = ANY($1::text[])" }
  ]
}
```

| Item | Rule |
|---|---|
| Input | every id of every restriction in force (the registry's `restricted_entities`, `api/registry-api.md`, 5.2) |
| `steps` | one per entry of the contract's `defining_relations` (4.2), in that order: `deny: subject` selects the `src_id` of a row whose `dst_id` is denied; `deny: object` the other way round. Table names are unqualified: the reader's `search_path` is the build schema |
| `rounds` | the number of steps. The query API runs the steps in order, `rounds` times, each time with every id found so far, and stops early when a round finds nothing new. The expanded list is the input plus every id found |
| A contract without `defining_relations` | `steps` is `[]`: the expanded list is the input |
| Where it applies | only to `kind: traversal` and `kind: algorithm`. Look-ups keep the output filter of `api/query-api.md`, 4.2 |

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
| `missing_annotation` | every class has a domain equal to its folder, at least one core graph, a label and a definition; every relation and property a domain, a core graph, a label and a definition. Terms of `ifp.ttl` are exempt (2.2) |
| `unknown_term` | a contract, mapping, projection or template uses only terms the ontology has |
| `term_outside_contract` | a template and a projection use only terms of the contract, and of a class narrowed by `terms.properties` only the listed properties (4.2) |
| `forbidden_sparql` (until branch 54) | no path of unknown length, no update, no `SERVICE`, `SELECT` or `ASK` only; no `SELECT *`, `LIMIT`, `OFFSET`, `FROM` or `GRAPH`; a `SELECT` template ends with an `ORDER BY`; at most one sub-query, not nested; no `GROUP BY` and no aggregate function outside the sub-query of a template with `aggregate: false` (4.4) |
| `parameter_mismatch` | declared parameters and `?_p_` variables are the same set; every parameter of type `entity` is returned in every row, as an `entity` column or as the subject (4.4) |
| `subject_class` | the query types the subject variable with the class of `result.subject.class`, or binds it from an entity parameter of that class (4.4) |
| `column_type` | the type of a column fits what its variable is bound to: an entity, a property or attribute of that type, a typed blank, a `COUNT` (4.4) |
| `weaker_wall_rule` | section 3.4, rule 1 |
| `missing_public_approval` | section 3.4, rule 2 |
| `missing_wall_rule` | every product has a `walls` rule and a `residency` rule |
| `surface_parity` | OpenAPI operations and MCP tools of a contract are the same set |
| `row_cap_too_high` | a projection's `row_cap` is at most `caps.build_row_cap` |
| `unknown_operation` | a test question or a system contract names only existing operations; a system contract only operations of the projection's own contract |
| `unknown_scope` | standing builds, test questions and registrations name only existing scopes and agents |
| `breaking_ontology_change` | section 7.2 |
| `taxonomy_not_stand_in` | every taxonomy scheme has `ifp:standInFor`, `ifp:synthetic true`, `ifp:conceptClass`, `ifp:idPrefix` and `ifp:levels` (2.5) |
| `aggregate_rule` | a template with `aggregate: true` has a `group_size` integer column, only `enum` or `boolean` parameters, a subject with a label only and no `provenance_of`; every column is `integer`, `decimal`, `boolean` or `enum`, and an `enum` column states `values`; the `SELECT` returns exactly the variables of the columns; `label` names `enum` columns only and `statement` names columns only; no operation name ends in `__other_region` (4.4, 7.4) |
| `stream_source_in_plan` | no projection names a data product whose `ingest.mode` is `stream` (7.6); a `series` entry of a projection has one of the kinds `eod_close`, `factor_return`, `macro_value` (4.3) |
| `missing_scale` | every `xsd:decimal` property and attribute has `ifp:scale` 0 to 8; every decimal column of a template has a scale (2.4, 4.4) |
| `attribute_name_clash` | attribute names are unique and differ from every property name (2.2) |
| `chain_rule` | a chain's path connects; its depth is 1 to the number of its steps and at most `caps.chain_depth_cap`; `combine` is `product`, `min`, `max` or `sum` (4.3) |
| `chunk_rule` | a chunk text reads only its subject and entities one relation away; a `refs` path uses only edges of the projection and starts at the subject (4.3) |
| `question_rule` | `questions.yaml`: an id used twice in one cell; an unknown cell; `publish_test` on a platform operation or with nothing expected; an expected column the template does not return; `contains` on a column that is not `string`; `provenance` on an entry whose operation is a total (4.5) |
| `instructions_rule` | `instructions.md` is not empty and at most 2,500 characters (4.6) |

The checker of the Cypher form (from branch 43, 4.4) adds these codes. Every code of the table
above that is not SPARQL-only (until branch 54) (`term_outside_contract`, `parameter_mismatch`, `subject_class`,
`column_type`, `missing_scale`, `aggregate_rule`, ...) applies to the Cypher form under the same
name.

| Code | Rule |
|---|---|
| `cypher_syntax` | the `.cypher` file parses with `ifp_common.cypher` into one statement |
| `clause_not_allowed` | every clause and expression form is in the closed allow-list of 4.4; `MATCH (n)` alone, map projections, path selectors, `RETURN *` and `WITH *` are refused |
| `function_not_allowed` | every function is named in the function table of 4.4 as allowed in team text |
| `procedure_not_allowed` | no procedure call in team text at all (`CALL`, any `gds.*`, `db.*`, `dbms.*`, `tx.*` procedure) |
| `compiler_only_function` | no function or parameter only the compiler writes (`gds.graph.project`, `gds.util.asNode`, `gds.similarity.jaccard`, `gds.similarity.cosine`, `$deny`, `$_<name>` other than `$_frontier` and `$_visited` in a stepwise traversal) |
| `unbounded_pattern` | a variable-length, quantified or shortest-path pattern has an integer literal upper bound of at most `caps.chain_depth_cap` |
| `pattern_kind` | such patterns, and `$_frontier` and `$_visited`, appear only in `kind: traversal` |
| `limit_in_template` | no `LIMIT` in team text (the compiler adds `limit + 1`) |
| `deny_unfilterable` | in `kind: traversal` and `kind: algorithm`, every node the query touches is in a form the deny filter reaches (4.4) |
| `label_not_in_contract` | labels and relationship types are in the label map and in the contract's `terms`; no label expression; no `:Build`; no property `walls`, `residency` or `_`-prefixed in team text |
| `decimal_expression` | a decimal is only compared, added, subtracted or summed with decimals of one scale, decimal parameters or decimal literals (2.4, 4.4) |
| `algorithm_rule` | an algorithm template names a known algorithm and an approved subgraph type of the contract (4.2), parameters in the ranges of 4.4, `k` at most 3 for `yens` and at most 10 for `jaccard` and `cosine`, `node_cap` at most `caps.projection_max_nodes`; a subgraph type's `size_rule` at most the caps; `dijkstra` and `yens` on a weighted subgraph |
| `traversal_rule` | a traversal states `form`, `seed` (an entity parameter) and, when stepwise, `frontier_column` (an entity column); `node_cap` is set; no `limit` |
| `deny_expansion_rule` | every `defining_relations` entry names a relation of the contract and `subject` or `object` |

**The conformance suite of the checker** (branch 43; `docs/test-plans/schema-compiler.md`). The
walls now also depend on the checker (drawing 07, risks). It has one hostile case per hole the
reviews found, each refused with its code or filtered, and a reviewer who did not write the
checker reads it with the suite (the merge gate of branch 43):

| Hole (review 07, revision 5, B1, and the plan's branch 43) | Expected |
|---|---|
| `gds.util.asNode(id)`, `gds.util.asNodes(range(...))` in team text | `compiler_only_function` |
| the native projection `CALL gds.graph.project('g', 'Issuer', 'SUPPLIES_TO')` | `procedure_not_allowed` |
| `gds.graph.project.cypher(...)` | `procedure_not_allowed` |
| a graph-name argument (`gds.louvain.stream('other')`), `gds.graph.list` | `procedure_not_allowed` |
| patterns inside expressions: a pattern comprehension and `COUNT {}`, `EXISTS {}`, `COLLECT {}` reaching a restricted node | filtered: `$deny` in each (traversal, algorithm); a bare pattern predicate `deny_unfilterable` |
| inner path nodes of a bounded variable-length, a quantified and a shortest path | filtered: `all(... IN nodes(p) ...)` |
| `startNode(r)`, `endNode(r)` | `function_not_allowed` |
| `properties(r)`, `properties(n)`, `keys(n)`, `n {.*}` | `function_not_allowed` / `clause_not_allowed` |
| `UNION`, `CALL { }`, `USE system`, `CALL () { }`, every write clause (`CREATE`, `INSERT`, `MERGE`, `SET`, `DELETE`, `DETACH DELETE`, `NODETACH DELETE`, `REMOVE`, `FOREACH`), `LOAD CSV`, `SHOW TRANSACTIONS`, `TERMINATE TRANSACTIONS`, `CREATE USER`, the prefixes `EXPLAIN`, `PROFILE`, `CYPHER` | `clause_not_allowed` |
| an unbounded variable-length pattern `*`, `*1..`; a bound above `chain_depth_cap` | `unbounded_pattern` |
| a variable-length pattern in a look-up | `pattern_kind` |
| `LIMIT` in team text | `limit_in_template` |
| `$deny`, `$_graph`, `$_build_id` in team text | `compiler_only_function` |
| an aggregate template with an entity parameter; with an entity or string column | `aggregate_rule` |
| `avg` on a decimal; `/` and `*` on a decimal; two scales added | `function_not_allowed` / `decimal_expression` |
| `id(n)`, `elementId(n)`, `range(...)`, `rand()`, `date()` | `function_not_allowed` |
| the label `:Build`, the property `walls` or `_fastrp` in team text; a label outside the contract | `label_not_in_contract` |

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
- Until branch 54, a template is a `.rq` file plus a `.yaml` file; a typed blank is a variable
  `?_p_<name>`; compiled slots are `{{name}}`.
- The compiler inserts both the build-identity check and the provenance pattern.
- Mapping format (until branch 54): Ontop native `.obda`, with the token `__BUILD_SCHEMA__`
  replaced by the slot's supervisor. Lenses only for the steward views.
- A system contract reuses an agent's projection and a subset of its operations.
- The standing builds list lives in `policy/wall_scopes.yaml`.
- Each agent has exactly one purpose; the role table lists a default agent first.
- Model routing prefers the hosted route when it is permitted and a key is set, else local.
- Generated JSON: sorted keys, two-space indentation, no timestamps.
- After the review: the compiled contract (7.10) and the catalog lists (7.11) have a fixed shape;
  the cross-region form of an aggregate operation is named `<operation>__other_region` as a tool
  and `<operation>/other-region` in the envelope; aggregate templates carry `group_size` and take
  only `enum` or `boolean` parameters; no plan lists a stream product; the eight caps (nine
  since the semantics alignment) live only in `policy/caps.yaml`; a compiled template may carry
  `translated_sql` (until branch 54), the reserved fall-back to Ontop at run time.
- After the semantics alignment (`CHANGES-AFTER-SEMANTICS.md`):
  - stand-in schemes copy nothing of a real scheme, also not the form of its codes and not
    its list of labels; the kind of structure may be alike; a scheme states its entity id
    prefix; the compiler writes each scheme as a flat list (7.12);
  - a decimal has a fixed scale, stated in the ontology (`ifp:scale`) and written in one form
    everywhere (2.4);
  - a link node carries the relation's attributes (`ifp:<attributeName>`) and its provenance;
    `provenance_of` may name a link node; a total (aggregate) names no entity and has no
    record provenance;
  - `terms.properties` limits what a template reads and what a build copies;
  - a chunk records the entities it references, so the restriction rule can remove it;
  - a mapping may state `attributes`, `resolve` on both ends and `when` on a series entry; a
    product states its `row_budget`; `not_future` is a custom quality rule of the data
    contract; `scale` is a new check kind;
  - `questions.yaml` has the keys `cells`, `contains` and `provenance`, one operation per
    entry, and fixed comparison rules;
  - there are nine caps: `chain_depth_cap` (4) is new; `combine` is one of `product`, `min`,
    `max`, `sum`;
  - the Risk contract has five operations; `factor_exposure_changes` answers the slice
    question;
  - the glossary has the kind `attribute` and the field `other_names`; platform terms of
    `ifp.ttl` get no table and no glossary entry;
  - after the second review: a total has only number, boolean and closed-list columns; a chunk
    references every entity on a `refs` path and every entity of the build whose name stands
    in its text; the compiled questions have a routing form and a test form, and expected
    values stay with the builder; a `SELECT` template ends with an `ORDER BY`; the subject of
    a template is typed; ESG stand-in codes are `XA`, `XB`, `XC`; two risk factors are
    `CARRY` and `TERM`.
- Branch 41 (drawing 07, Neo4j replaces the virtual graph; written before any code):
  - teams write look-ups and traversals in Cypher (`.cypher`) and algorithm templates as a
    `.yaml` only; the `.rq` files stay until branch 54 and a compiled template states its
    `engines`;
  - the checker works on a syntax tree against a closed allow-list written out by name in 4.4,
    with no wildcard; no procedure in team text; the functions and procedures only the compiler
    or the supervisor writes are exactly the slot's procedure allow-list;
  - `$deny` only for `traversal` and `algorithm`; look-ups keep today's output filter;
  - a bounded variable-length pattern is at most `caps.chain_depth_cap` steps; reach of unknown
    depth is a stepwise traversal run by the supervisor level by level;
  - algorithm projections have their own size rule (a count before the projection) per approved
    subgraph type, declared in `contract.yaml` (`subgraphs`), at most the caps measured in
    branch 40; the deny expansion follows the contract's `defining_relations`;
  - decimals are scaled integers in Neo4j; a decimal literal is scaled by the compiler; the
    export fails a build beyond the 64-bit range;
  - the label map, the deny expansions, the export plans and the steward export are generated
    files (`generated/graph/`, `generated/builder/*.export.json`); `d_`, `score`, `reach_`,
    `chunk` and `tick_slice` are never exported;
  - the platform's Neo4j templates (`_platform/build_node`, `publish_counts`, `publish_walls`,
    `publish_residency`, `write_probe`) are compiled outside the team checker;
  - eleven caps added to `caps.yaml` (in branch 45); two of them are proposals for the owner.
