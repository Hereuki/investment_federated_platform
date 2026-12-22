# Changes after the semantics alignment

The ontology, the data products and the agent folders were written from the contracts. Their
writers, reviewers and fixers left open points: places where the contracts were silent, wrong or
did not fit each other. This file records every open point with its decision. The decisions are
written into the contracts; this file says where, and which folders must follow.

How to read it:

- **Id**: `S-<nn>`. Other files refer to these ids.
- **Source**: the list the point came from (`ontology`, `data products`, `agents`: the reports
  of the three branches and their README files) and the direction of the lead (`D-1` to `D-13`).
- **Written in**: the contract text that now holds the rule. `layout` = `generated-layout.md`,
  `demo` = `demo-world.md`.
- **Must follow**: `ONT` = `ontology/`, `DP` = `data-products/`, `AG` = `agents/`, `CHK` = the
  semantics checker `tests/semantics/`, `C08` = the schema compiler (branch 08), `B16` = the
  projection builder (branch 16), `Q18` = the query API (branch 18), `other` = named in the row.
  `-` = nothing to do.

Sections 2 to 4 hold the exact texts and steps for the folders that exist today. Section 5 lists
what later branches build from. Section 6 lists changes needed in files this branch may not
edit. Section 7 lists what was decided on judgement and can be turned back.

Nothing is released yet. So the ontology, every data product, every contract and every template
keep version `1.0.0`.

---

## 1. The decisions

### 1.1 Stand-in taxonomies

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-01 | D-1; ontology, data products, agents | Sector codes are letters in three levels: `A`, `A1`, `A1a`. Ids are `SEC-<code>`. The digit codes (2, 4, 6 digits) had the form of a licensed scheme and are gone. The labels do not change: the code is the key at the end of the label. Full list in section 2.1 | layout 2.5, 7.12; demo 6, 7.1 | ONT, DP, AG, CHK |
| S-02 | D-1 | The same test for the other schemes. ESG codes `E`, `S`, `G`, `E1` ... had the form of the codes of a public sustainability reporting standard; they become `EN`, `SO`, `GV`, `EN1` ... `GV3` (section 2.2). Risk factors (`VALUE` ...), regulations (`GL-01` ...) and macro indicators (`0001` ...) stay: no real scheme uses these forms. The checker gets one code-form rule per scheme (section 4.4) | layout 2.5; demo 7.8 | ONT, DP, AG, CHK |
| S-03 | ontology | Every scheme states `ifp:idPrefix`. The entity id of a concept is the prefix plus the notation: `SEC-`, `EST-`, `FAC-`, `REG-`, `MAC-`. ESG topics get ids `EST-<code>` (before: the bare code) | layout 2.5 | ONT, DP, C08 |
| S-04 | ontology | The address of a concept is `tax:<scheme>/<notation>`. In a Turtle short name the `/` is escaped (`tax:sector-standin\/A1`). Kept as it is | layout 2.5 | - |
| S-05 | D-7; data products | `generated/taxonomies/<scheme>.json` has a fixed format: scheme, label, stand_in_for, synthetic, concept_class, id_prefix, levels, and `concepts` with code, id, label, level, broader. Until the compiler exists, `seedlib/standin.py` holds the same lists and a test compares them with the ontology | layout 7.12, 3.5 | DP, CHK, C08 |
| S-06 | D-13; ontology | The deny list of licensed category names, kept as hashes, stays. It is a guard, not a copy of a scheme | this file | CHK (wording, section 4.4) |

### 1.2 The slice and the questions

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-07 | D-2; agents | The slice question is answered by the Risk operation `factor_exposure_changes` (REST `/v1/risk/factor_exposure_changes`), with one parameter, the portfolio. The change is supplied by the data product as its own values (`previousExposureValue`, `weeklyChange`), not computed in the template. Reason: a build holds only the newest version of a record (data-model 2.8), so the version of a week before is not in a standing build and a self-join cannot read it; and a plain property read is the surest thing for Ontop. Each exposure has two record versions, `2026-12-11` and `2026-12-18`. `portfolio_factor_exposures` stays. Template in section 2.3 | layout 4.2, 7.8, 7.10; demo 3, 7.3, 8 | ONT, DP, AG, CHK, C08 |
| S-08 | data products | A factor exposure is a unit-free number of the stand-in factor model, written with two decimals | demo 7.3 | - |
| S-09 | D-3; agents | `questions.yaml` has the key `cells: [eu]` or `[us]`; left out means both. An entry of the other cell is skipped by the builder (publish tests), by `ask-service` (suggestions, routing examples) and by the agent runtime (guided mode). The id of a question is the same in both cells: there are no ids with a cell suffix. Renames in section 2.5 | layout 4.5; api/projection-builder 7; api/ask-service 5.2; api/agent-runtime | AG, CHK, C08, B16, other: ask-service, agent runtime |
| S-10 | agents | One operation per entry. A question with two operations is two entries with the same question text and the ids `<id>` and `<id>b`. In guided mode entries with the same question text are one match | layout 4.5; api/agent-runtime | AG (already so), other: agent runtime |
| S-11 | D-8; agents | An entry can also say `contains` (a text inside a string column) and `provenance` (data product and dates of the fact). It cannot say: the range of a value, `live`, the number of items outside the view, a fixed time pair, totals from the other cell. Those are tested at level L3 by the stack tests | layout 4.5 | AG, CHK, C08, B16 |
| S-12 | D-8; agents | Expected values are compared: an entity by its id, a decimal as a number, integer and boolean by value, every other value as exact text. One routine, `ifp_common.questions.matches` | layout 4.5; api/projection-builder 7 | CHK, B16 |
| S-13 | D-8; ontology, data products, agents | The written form of a decimal is fixed in one place: a fixed scale per property (`ifp:scale`). Scale 0: `quantity`, `totalScore`, `environmentScore`, `socialScore`, `governanceScore`, `limitPct`. Scale 1: `weightPct`, attribute `revenueSharePct`. Scale 2: `navAmount`, `indicativeValue`, `exposureValue`, `previousExposureValue`, `weeklyChange`, attribute `sensitivityBeta`. Reason: the planted values already have these forms (`4.5`, `4.0`, `0.00`), and "no trailing zeros" would change them. The query API writes every graph decimal with its scale; ingestion rejects more decimals (check kind `scale`) | layout 2.4, 7.5, 7.7; api/query-api 6.2; api/ingest A9 | ONT, CHK, C08, Q18, other: ingest |
| S-14 | agents | Two questions had no fact to expect. Now planted: `ISS-GL-0001` has exactly one macro sensitivity (`MAC-0001` Stand-in Policy Rate, `0.75`) for `research-q7`; the engagement `ENG-<R>-0001` for `client-q5` | demo 7.1, 7.8, 8 | DP, AG, CHK |

### 1.3 Barriers

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-15 | D-4; agents | Every chunk row records the entities it references in the column `refs`: the subject, every entity a placeholder of the text reads, and every entity at the end of a path of the spec key `refs`. Each entry is `<class in snake_case>/<id>`. The query API removes a chunk when any of them is restricted; a search fact lists them in `values.refs`. A text that names an entity in words without a link is a known limit; the demo generators never write one, and a test checks it. Chunks about holdings and engagements are allowed again when they carry `refs` | data-model 3.3; layout 4.3, 7.6; api/projection-builder step 4; api/query-api 4.2, 6.1; demo 7.7 | DP (test), AG, CHK, C08, B16, Q18 |
| S-16 | D-5; agents | `terms.properties` limits both: what a template may read and what a build copies. A build table has only the listed property columns | layout 4.2, 4.3; data-model 3.3; api/projection-builder step 1 | C08, B16 |
| S-17 | D-6; agents | A total names no entity and no record. `holding_totals` returns one fact per weight band with `weight_band`, `holding_count`, `group_size`. The subject has only a label (`Weight band large`); class and id are null; no column is an entity; there is no `provenance_of`. In the fact's provenance `data_product`, `owner`, `valid_from`, `valid_to`, `known_at` and `quality_score` are null; `freshness_ok` and `synthetic` describe the whole build. The same shape in an ordinary session and across cells. Template in layout 4.4 | layout 4.4; tokens 4.4; api/query-api 9; api/web (Evidence tabs); demo 8 | AG, CHK, C08, Q18, other: web app |
| S-18 | D-1, D-6; ontology | The example of `api/xregion-broker.md` used an invented operation, `ifp:Sector` and a fact with an entity. It now shows `holding_totals` with the shape of S-17 | api/xregion-broker | - |

### 1.4 Ontology rules

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-19 | D-7; ontology | A relation attribute is declared inside the relation: `ifp:attribute [ ifp:name "revenueSharePct" ; ifp:datatype xsd:decimal ; ifp:scale 1 ]`. It becomes a column of the relation's table and is read as `ifp:<name>` on the link node. An attribute name is unique among all attributes and differs from every property name (`attribute_name_clash`) | layout 2.2, 7.3 | ONT (scale), CHK, C08 |
| S-20 | ontology | `ifp:name` has two uses and keeps them: a value property of entities, and, inside an attribute declaration, the attribute's name | layout 2.2 | - |
| S-21 | D-7; ontology | An attribute may carry rules inside its declaration: `sh:minInclusive`, `sh:maxInclusive`, `sh:in`. They become checks of kind `range` and `in`. None is required today | layout 2.2, 7.7 | C08 |
| S-22 | D-7; agents | `provenance_of` of a template may name a link node. A link node has the record terms (`ifp:recSource`, `ifp:recValidFrom`, `ifp:recValidTo`, `ifp:recKnownAt`) | layout 4.4, 7.3 | C08 |
| S-23 | D-7; agents | The compiler puts the provenance pattern and the identity check into the outermost group of the query. A template may hold one sub-query. An aggregate gets the identity check and no provenance pattern | layout 4.4, 7.5 | C08 |
| S-24 | D-7; agents | A template may use the prefixes `ifp:` and `xsd:` and no other. The compiled query declares both | layout 4.4, 7.5 | C08, other: Ontop supervisor (section 6) |
| S-25 | D-7; agents | An edge weight may come from a property of the class at one end (`"Holding.weightPct"`) or from an attribute of the edge's own relation (`"suppliesTo.revenueSharePct"`), times `scale` | layout 4.3; api/projection-builder step 2 | C08, B16 |
| S-26 | D-7; agents | `combine` of a chain is one of `product`, `min`, `max`, `sum`. One list in both files | layout 4.3; api/projection-builder step 3 | C08, B16 |
| S-27 | D-7; agents | The largest chain depth is a cap: `chain_depth_cap: 4`, the ninth number of `policy/caps.yaml`. A chain's `depth` is at least 1, at most the number of steps of its path and at most the cap (`chain_rule`) | layout 4.3, 5, 7.8 | C08, B16, other: policy (section 6) |
| S-28 | agents | The tables `reach_<chain>`, `d_<name>` and `score` have no ontology terms in the first build and are not in the Ontop mapping. No template reads them. A template that needs a chain walks its relations a fixed number of steps | layout 4.3; data-model 3.3; api/projection-builder step 3 | C08, B16 |
| S-36 | D-11; ontology | `ifp:DataProduct`, `ifp:OntologyDomain`, `ifp:CoreGraph`, their sixteen named individuals, `ifp:graphKind` and the marks are platform terms. The compiler makes no table, no glossary entry and no domain for them | layout 2.2 | C08 |
| S-37 | D-11; ontology | Example addresses of FIBO that do not exist are replaced by the verified ones of the ontology. Issuer: `https://spec.edmcouncil.org/fibo/ontology/FBC/FinancialInstruments/FinancialInstruments/Issuer`. Venue is linked to `https://spec.edmcouncil.org/fibo/ontology/FBC/FunctionalEntities/Markets/Exchange`; the example of a class without an equivalent is `ifp:Mandate` | layout 2.3; api/catalog-api 5.1; api/oversight-service | - |
| S-38 | ontology | A class has a FIBO link or the mark `ifp:noFiboEquivalent true`. There is no third state "not verified" | layout 2.3 | - |
| S-39 | ontology | The glossary is made from `rdfs:label`, `skos:altLabel` and `skos:definition`; there is no glossary file. Kinds: `class`, `relation`, `property`, `attribute`, `concept`. An entry has `other_names` (the alternative labels). Platform terms are not in the glossary. A concept takes the domain of its scheme's concept class | layout 2.2, 7.11; data-model (`cat.glossary_term`); api/catalog-api 5.1, 5.9 | C08, other: catalog-api |
| S-40 | ontology | A value property is declared once, with `ifp:domain` and `ifp:coreGraph`, even when several classes use it. There is no "reference only" mark | layout 2.2 | - |
| S-41 | ontology | A relation belongs to one domain. Where two domains need the same link, there are two relations | layout 2.2 | - |
| S-35 | ontology | There is no check kind for "at least one link". A link that must exist is enforced by `required` on the column that holds the other end's id, together with `resolve: must_exist` | layout 7.7 | - |

### 1.5 Data products and ingestion

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-29 | D-7; data products | A relation of a mapping may state `attributes:` (attribute name to source column) | layout 3.3, 7.6 | C08, other: ingest |
| S-30 | D-7; data products | `resolve` may stand on the `from` end, the `to` end and a series `subject`. `must_exist` is met by an id in the class table, by an earlier line of the same file, or by an entity the same line writes. The default is `none`. The plan holds `src_resolve` for the `from` end, and the load order counts both ends | layout 3.3, 7.6; api/ingest A7, A9 | DP, CHK, C08, other: ingest |
| S-31 | data products | A relation whose `from` or `to` id is built from a null or empty column writes no link row and no error | layout 3.3; api/ingest A9 | C08, other: ingest |
| S-32 | D-7; data products | `not_future` is a custom quality rule of the data contract: `{ type: custom, engine: ifp, implementation: not_future, severity: score, dimension: timeliness }`. It is also a check kind: a date is not later than the UTC day the batch started | layout 3.2, 7.7 | DP (already so), C08 |
| S-33 | data products | A series entry of a mapping may state `when: { column: kind, equals: trade_price }`. The time of a point is the column `ts` | layout 3.3 | C08 |
| S-34 | D-7; data products | `product.yaml` has `row_budget`: the record rows per cell after the first load, the number of demo 6; `null` for a stream. The generators and the tests read it | layout 3.4; demo 6 | DP, CHK |
| S-44 | data products | The data contract is ODCS `apiVersion: v3.2.0`. The key `dataProduct` is kept | layout 3.2, 7.11 | - |
| S-45 | data products (G-d) | `required: true` in a data contract means "never null". A field that is always present but may be null is `required: false` | layout 3.2 | - |
| S-46 | data products (G-e) | `freshness_target_seconds` is the contract's `frequency` (batch) or `latency` (stream) in seconds | layout 3.4 | - |
| S-47 | data products | The generators are at `data-products/<family>/<product>/generator.py` | api/ingest B1 | - |
| S-48 | data products | The five rows ingestion must reject sit in the normal landing files, after the good rows | demo 7.5; test plan data-products | - |
| S-60 | data products | Reject row 2 names a portfolio that does not exist either. The wall stage runs first, so its reason is `unknown_wall` | demo 7.5 | - |
| S-61 | data products | The planted bad tick (the 50th message, value -1) is already fixed in `api/stream.md`. Closed | - | - |
| S-56 | D-10; data products | Ingestion rejects a `known_at` later than now. The demo data is known up to `2026-12-18T18:00:00Z`, and three planted ESG rows are dated `2027-06-30`. So the demo is valid only when the clock is at or after `2026-12-18T18:00:00Z` and before `2027-06-30`. `preflight` should warn outside this range | demo 1; api/ingest A9 | other: preflight (section 6) |

### 1.6 Planted values

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-49 | D-9; ontology, data products | The stand-in ESG topics are loaded: `internal.engagements` writes the 12 topics, the 9 hierarchy links and, for each of the 6 engagements, one issuer link and one topic link (39 rows). The Client contract reads them. `Employee` and `ledBy` stay in the ontology and are "not loaded in the demo": no question needs them | demo 3, 6, 7.8; layout 2.5 | ONT (README), DP, AG, CHK |
| S-50 | D-10; data products | Quantity, price, portfolio value and weight of a mandate holding fit each other: quantity = weight / 100 x NAV / value of one unit, rounded half up, at least 1. The conversion rates are fixed in demo 7.3. Planted quantities: `457` (`INS-GL-0001`, before `12500`) and `182` (`INS-GL-0042`, before `8000`) | demo 7.3, 8; layout 3.6 | DP, AG, CHK |
| S-51 | D-10; data products | The 20 holdings of a mandate portfolio are its listed part; the rest is cash. Their weights add up to between `30.0` and `65.0`, not to 100 | demo 7.3 | - |
| S-52 | D-10; data products | `reference.fund_holdings` has 60 holdings in 62 versions: 186 rows (before: 190). The latest weights of each global fund add up to `100.0`; fund quantities are free | demo 6, 7.2 | DP, CHK |
| S-53 | D-10; data products | 60 persons, 90 roles: every issuer has one chief executive. `PER-GL-0002` is the chair of `ISS-GL-0001` and also the chief executive of `ISS-GL-0060`; `PER-GL-0003` to `PER-GL-0060` lead `ISS-GL-0002` to `ISS-GL-0059`; 29 generated persons hold a second role, a board seat | demo 6, 7.1 | DP, CHK |
| S-54 | D-10; data products | Prices and factor returns cover 30 trading days (`2026-11-09` to `2026-12-18`). A window of 30 days is 31 calendar days and holds 23 points per series | demo 3, 6 | - |
| S-55 | D-10; data products | A research build stays under 6,000 rows and 300 chunks. This is a bound, not a planted number. Per cell: 1,567 graph rows and 3,036 series points | demo 6 | - |
| S-57 | data products | Values the generators choose are named: the four venues, the coined names, "no global fund is domiciled in `JUR-LU` or `JUR-US`" | demo 7.1 | - |
| S-58 | data products | A peer pair is two links, one in each direction (50 pairs, 100 rows). A supplier link runs from the supplier to the customer | demo 6, 7.1 | - |
| S-59 | data products | The restriction texts of the US mandates are written out, with the new sector ids | demo 7.3 | - |

### 1.7 Test plans, layout, housekeeping

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-42 | agents | The example Risk contract and projection of the layout follow the real folder: Mandate, MacroIndicator, `terms.properties`, five operations, a holding chunk with `refs` | layout 4.2, 4.3 | - |
| S-43 | agents | The catalog entry of an operation takes its `summary` from the template | layout 7.10 | C08 |
| S-62 | D-12; data products | Test plans and traceability name the 21 products of `data-products/` | test plans data-products, agent-*; traceability | - |
| S-63 | D-12; data products | DPR-10: a row derived from two mandates is not planted; ING-07 proves it with a fixture. The "restricted issuer and its note" is the deal event `DEAL-<R>-0001` with its marker headline; the "private quote" is the walled series `MARK-PRT-<R>-M001`; the "awkward ticks" are the planted bad tick. Reason for not planting: a two-mandate row needs a product no agent reads | test plans data-products, ingest, agent-risk (ARK-07) | CHK (case text) |
| S-64 | D-12; data products | DPR-18 and ING-13: this build has no dated identifier crosswalk and no reused identifier. Entities are resolved by platform id; the invented ISIN and LEI values are properties. The cases are changed to that. Reason for not planting: a crosswalk needs a new table, a new resolution mode and a second key in every reference | test plans data-products, ingest; traceability | other: design (section 6) |
| S-65 | D-12; ontology | OLG-06: no "reference only" mark. OLG-10: Employee is marked as describing a person and is not loaded | test plan ontology | - |
| S-66 | D-12; all | "How to run": today the L1 checks of the ontology, the data products and the agent folders run with `docker build -f tests/semantics/Dockerfile --target test .`. The other lines work when their branches exist | test plans ontology, data-products, agent-* | - |
| S-67 | agents | `agents/_runtime/` comes with the agent runtime branch. Nothing to do now | - | - |
| S-68 | data products | The checker modules keep their names (`test_dataproducts_*`) | - | - |
| S-69 | ontology | A root `.gitattributes` exists and enforces LF. Closed | - | - |
| S-70 | ontology | data-model 2.3 against the shape of a holding: the ontology already follows the contract's table. Closed | - | - |
| S-71 | agents | ART-02: `factor_exposure_changes` has one parameter, the portfolio of the matched test question. There is no week parameter | test plan agent-runtime | - |

---

## 2. Exact values

### 2.1 Sector codes (S-01)

The old code had two digits per level. The new code is the key at the end of the node's label.

| Level | Old code | New code | Rule |
|---|---|---|---|
| 1 | `10`, `20`, `30`, `40` | `A`, `B`, `C`, `D` | first pair of digits: 10 = A, 20 = B, 30 = C, 40 = D |
| 2 | `1010`, `1020`, `1030`, `2010` ... `4030` | `A1`, `A2`, `A3`, `B1` ... `D3` | second pair: 10 = 1, 20 = 2, 30 = 3 |
| 3 | `101010`, `101020`, `102010` ... `403020` | `A1a`, `A1b`, `A2a` ... `D3b` | third pair: 10 = a, 20 = b |

All 40 codes: `A`, `A1`, `A1a`, `A1b`, `A2`, `A2a`, `A2b`, `A3`, `A3a`, `A3b`, `B`, `B1`,
`B1a`, `B1b`, `B2`, `B2a`, `B2b`, `B3`, `B3a`, `B3b`, `C`, `C1`, `C1a`, `C1b`, `C2`, `C2a`,
`C2b`, `C3`, `C3a`, `C3b`, `D`, `D1`, `D1a`, `D1b`, `D2`, `D2a`, `D2b`, `D3`, `D3a`, `D3b`.

The four ids that planted values use: `SEC-101010` becomes `SEC-A1a`, `SEC-201010` becomes
`SEC-B1a`, `SEC-201020` becomes `SEC-B1b`, `SEC-302020` becomes `SEC-C2b`. Every other planted
value keeps its node: only the code is written differently.

Shape pattern of `SectorNode.code`: `^[A-Z]([1-9][a-z]?)?$`.

### 2.2 ESG topic codes (S-02, S-03)

| Level | Old code | New code | New id | New label |
|---|---|---|---|---|
| 1 | `E`, `S`, `G` | `EN`, `SO`, `GV` | `EST-EN`, `EST-SO`, `EST-GV` | `Stand-in Pillar EN`, `Stand-in Pillar SO`, `Stand-in Pillar GV` |
| 2 | `E1`, `E2`, `E3` | `EN1`, `EN2`, `EN3` | `EST-EN1`, `EST-EN2`, `EST-EN3` | `Stand-in Topic EN1` ... |
| 2 | `S1`, `S2`, `S3` | `SO1`, `SO2`, `SO3` | `EST-SO1`, `EST-SO2`, `EST-SO3` | `Stand-in Topic SO1` ... |
| 2 | `G1`, `G2`, `G3` | `GV1`, `GV2`, `GV3` | `EST-GV1`, `EST-GV2`, `EST-GV3` | `Stand-in Topic GV1` ... |

Shape pattern of `EsgTopic.code`: the letters `EN`, `SO` or `GV`, then at most one digit from 1
to 9. It is written out in `generated-layout.md`, 2.5.

### 2.3 The template `factor_exposure_changes` (S-07)

`agents/risk/templates/factor_exposure_changes.rq`:

```sparql
# The slice template. Factor exposures of one portfolio with their change
# over the last week, largest change first.
PREFIX ifp: <https://ifp.example/ontology#>
SELECT ?exposure ?portfolio ?portfolio_name ?factor ?factor_name ?exposure_value ?previous_value ?weekly_change
WHERE {
  ?_p_portfolio a ifp:Portfolio ; ifp:name ?portfolio_name .
  ?exposure     a ifp:FactorExposure ; ifp:exposureOf ?_p_portfolio ;
                ifp:toFactor ?factor ; ifp:exposureValue ?exposure_value ;
                ifp:previousExposureValue ?previous_value ; ifp:weeklyChange ?weekly_change .
  ?factor       a ifp:RiskFactor ; ifp:name ?factor_name .
  BIND (?_p_portfolio AS ?portfolio)
}
ORDER BY DESC(ABS(?weekly_change)) ?factor
```

`agents/risk/templates/factor_exposure_changes.yaml`:

```yaml
operation: factor_exposure_changes
version: 1.0.0
summary: Factor exposures of one portfolio with their change over the last week.
description: >-
  Returns every factor exposure of the given portfolio, as of the view's time pair, with its
  value one week earlier and the change between the two, the largest change first (a negative
  change counts by its size). The data product supplies the change. An exposure without an
  earlier value is not returned.
parameters:
  - { name: portfolio, type: entity, class: ifp:Portfolio, required: true,
      description: "Id of a mandate portfolio: PRT-<EU or US>-M<mandate number>, for example PRT-EU-M001 for mandate M-EU-001" }
result:
  subject: { var: exposure, class: ifp:FactorExposure, label: "{portfolio_name} / {factor_name}" }
  columns:
    - { name: portfolio,      var: portfolio,      type: entity }
    - { name: factor,         var: factor,         type: entity }
    - { name: factor_name,    var: factor_name,    type: string }
    - { name: exposure_value, var: exposure_value, type: decimal }
    - { name: previous_value, var: previous_value, type: decimal }
    - { name: weekly_change,  var: weekly_change,  type: decimal }
  statement: "The exposure of {portfolio_name} to the factor {factor_name} changed by {weekly_change} over the week, from {previous_value} to {exposure_value}."
  provenance_of: exposure
  limit: 100
aggregate: false
```

The two properties are not optional in the query. So a build for an as-of date from
`2026-12-11` to `2026-12-17` returns 0 facts: the version of 11 December carries no change.

Expected facts (`demo-world.md`, 7.3), in the order the template returns them:

| Portfolio | Factor | `exposure_value` | `previous_value` | `weekly_change` |
|---|---|---|---|---|
| `PRT-<R>-M001` | `FAC-MOMENTUM` | `-0.31` | `-0.19` | `-0.12` |
| | `FAC-SIZE` | `0.18` | `0.10` | `0.08` |
| | `FAC-VALUE` | `0.42` | `0.37` | `0.05` |
| | `FAC-GROWTH` | `0.09` | `0.13` | `-0.04` |
| | `FAC-QUALITY` | `0.07` | `0.04` | `0.03` |
| | `FAC-LOWVOL` | `-0.05` | `-0.03` | `-0.02` |
| | `FAC-YIELD` | `0.03` | `0.02` | `0.01` |
| | `FAC-LIQUIDITY` | `-0.02` | `-0.02` | `0.00` |
| `PRT-<R>-M002` | `FAC-LOWVOL` | `0.21` | `0.11` | `0.10` |
| | `FAC-VALUE` | `-0.12` | `-0.05` | `-0.07` |
| | `FAC-MOMENTUM` | `0.27` | `0.33` | `-0.06` |
| | `FAC-QUALITY` | `0.33` | `0.28` | `0.05` |
| | `FAC-YIELD` | `0.15` | `0.19` | `-0.04` |
| | `FAC-GROWTH` | `-0.08` | `-0.11` | `0.03` |
| | `FAC-SIZE` | `0.05` | `0.07` | `-0.02` |
| | `FAC-LIQUIDITY` | `0.01` | `0.00` | `0.01` |

### 2.4 The template `stewardship_engagements` (S-49)

`agents/client/templates/stewardship_engagements.rq`:

```sparql
# Stewardship engagements with issuers, by status.
PREFIX ifp: <https://ifp.example/ontology#>
SELECT ?engagement ?issuer ?issuer_name ?topic ?topic_name ?engagement_status ?summary ?engagement_date
WHERE {
  ?engagement a ifp:Engagement ; ifp:engagesWith ?issuer ; ifp:concernsTopic ?topic ;
              ifp:engagementStatus ?_p_status ; ifp:summary ?summary .
  ?issuer     a ifp:Issuer ; ifp:name ?issuer_name .
  ?topic      a ifp:EsgTopic ; ifp:name ?topic_name .
  OPTIONAL { ?engagement ifp:engagementDate ?engagement_date }
  BIND (?_p_status AS ?engagement_status)
}
ORDER BY ?engagement
```

In `stewardship_engagements.yaml` two columns are added after `issuer_name`:
`{ name: topic, var: topic, type: entity }` and `{ name: topic_name, var: topic_name, type: string }`.
Nothing else changes.

### 2.5 Question ids (S-09)

An id with the suffix `-us` is renamed to the id without it and gets `cells: [us]`; its EU twin
keeps the id and has `cells: [eu]`.

| Agent | Old id | New id |
|---|---|---|
| research | `research-q4-us` | `research-q4` |
| research | `research-q4-public-us` | `research-q4-public` |
| risk | `risk-q3-us` | `risk-q3` |
| risk | `risk-q3-m002-us` | `risk-q3-m002` |
| client | `client-q2-us` | `client-q2` |
| client | `client-q2-m002-us` | `client-q2-m002` |
| client | `client-q3-us` | `client-q3` |
| client | `client-q3-m002-us` | `client-q3-m002` |
| client | `client-q4-us` | `client-q4` |
| ops | `ops-q1-us` | `ops-q1` |
| ops | `ops-q2-us` | `ops-q2` |
| ops | `ops-q4-regional-us` | `ops-q4-regional` |

Ids with a scope part (`risk-q1-m002`, `research-q4-public`, `trading-q1-other`) stay.

### 2.6 The product `internal.engagements` (S-49)

Three landing files per cell. `known_at` stays as the product has it today (no column).

| Object | File | Columns | Lines | Writes |
|---|---|---|---|---|
| `esg_topics` | `esg_topics.jsonl` | `topic_id`, `code`, `name`, `hierarchy_level`, `valid_from` | 12 | entity `ifp:EsgTopic` with `code`, `name`, `hierarchyLevel` |
| `esg_topic_hierarchy` | `esg_topic_hierarchy.jsonl` | `topic_id`, `parent_topic_id`, `valid_from` | 9 | relation `ifp:partOfTopic` from `ifp:EsgTopic {topic_id}` to `ifp:EsgTopic {parent_topic_id}`, `resolve: must_exist` on both ends |
| `engagements` | `engagements.jsonl` | as today, plus `topic_id` (required) | 6 | as today, plus relation `ifp:concernsTopic` from `ifp:Engagement {engagement_id}` to `ifp:EsgTopic {topic_id}`, `resolve: must_exist` on the `to` end |

Values: `demo-world.md`, 7.8. Example lines:

```json
{"topic_id":"EST-GV","code":"GV","name":"Stand-in Pillar GV","hierarchy_level":1,"valid_from":"2025-01-01"}
{"topic_id":"EST-GV2","code":"GV2","name":"Stand-in Topic GV2","hierarchy_level":2,"valid_from":"2025-01-01"}
{"topic_id":"EST-GV2","parent_topic_id":"EST-GV","valid_from":"2025-01-01"}
{"engagement_id":"ENG-EU-0001","issuer_id":"ISS-GL-0042","topic_id":"EST-GV2","summary":"Dialogue with Halcyon Robotics AG on executive pay.","engagement_status":"open","engagement_date":"2026-03-30","valid_from":"2026-03-30"}
```

The files are written in this order: `esg_topics`, `esg_topic_hierarchy`, `engagements`.

### 2.7 The product `derived.factor_exposures` (S-07)

One landing file, `exposures.jsonl`, 32 lines per cell. The primary key is (`exposure_id`,
`valid_from`). Two new columns, both `logicalType: number`, `required: false`:
`previous_exposure_value` and `weekly_change`. Example lines:

```json
{"exposure_id":"FEX-PRT-EU-M001-FAC-VALUE","mandate_id":"M-EU-001","portfolio_id":"PRT-EU-M001","factor_id":"FAC-VALUE","exposure_value":"0.37","previous_exposure_value":null,"weekly_change":null,"valid_from":"2026-12-11","computed_at":"2026-12-11T06:00:00Z"}
{"exposure_id":"FEX-PRT-EU-M001-FAC-VALUE","mandate_id":"M-EU-001","portfolio_id":"PRT-EU-M001","factor_id":"FAC-VALUE","exposure_value":"0.42","previous_exposure_value":"0.37","weekly_change":"0.05","valid_from":"2026-12-18","computed_at":"2026-12-18T06:00:00Z"}
```

The 16 lines of 11 December come first, then the 16 lines of 18 December.

---

## 3. Work list: the ontology must change

Folder `ontology/`. The checker steps that belong to it are in section 4.4.

1. `ontology/ifp.ttl`: declare two marks as `owl:AnnotationProperty`, in the form of the marks
   beside them: `ifp:scale` (label "scale"; definition "The fixed number of decimals of a
   decimal property or attribute.") and `ifp:idPrefix` (label "id prefix"; definition "The text
   put before a concept's notation to make the id of its entity.").
2. `ifp:scale` on every decimal property (a whole number after the mark):
   `ifp:quantity` 0, `ifp:limitPct` 0, `ifp:totalScore` 0, `ifp:environmentScore` 0,
   `ifp:socialScore` 0, `ifp:governanceScore` 0, `ifp:weightPct` 1, `ifp:navAmount` 2,
   `ifp:indicativeValue` 2, `ifp:exposureValue` 2. Inside the two attribute declarations:
   `revenueSharePct` gets `ifp:scale 1`, `sensitivityBeta` gets `ifp:scale 2`.
3. `ontology/risk/classes.ttl`: two new value properties, in the form of `ifp:exposureValue`
   (range `xsd:decimal`, `ifp:scale 2`, `ifp:domain "risk"`,
   `ifp:coreGraph "risk_factor_exposure"`):
   - `ifp:previousExposureValue`, label "previous exposure value", definition "The size of the
     same factor exposure one week earlier. Empty when no earlier value exists."
   - `ifp:weeklyChange`, label "weekly change", alternative label "change over the week",
     definition "The exposure value minus the exposure value one week earlier. Empty when no
     earlier value exists."
4. `ontology/risk/shapes.ttl`, `ifp:FactorExposureShape`: two more properties, both
   `sh:datatype xsd:decimal ; sh:maxCount 1` and no `sh:minCount`:
   `ifp:previousExposureValue` with `sh:minInclusive -10 ; sh:maxInclusive 10`, and
   `ifp:weeklyChange` with `sh:minInclusive -20 ; sh:maxInclusive 20`.
5. `ontology/taxonomies/sector-standin.ttl`: for all 40 concepts change the short name and the
   `skos:notation` to the new code of section 2.1 (`tax:sector-standin\/A1a`,
   `skos:notation "A1a"`), and every `skos:broader` to the new name. Labels, definitions and
   levels stay. Add `ifp:idPrefix "SEC-"` to the scheme. Rewrite the comment at the top: the
   codes are letters of our own; a code is the key in the label; nothing says "the same form as
   a licensed scheme" any more.
6. `ontology/sectors/shapes.ttl`: the pattern of `ifp:code` becomes `^[A-Z]([1-9][a-z]?)?$`.
7. `ontology/taxonomies/esg-standin.ttl`: for all 12 concepts change the short name, the
   notation and the label as in section 2.2; in every definition "Stand-in Pillar E / S / G"
   becomes "Stand-in Pillar EN / SO / GV"; every `skos:broader` follows. Add
   `ifp:idPrefix "EST-"`. Rewrite the comment at the top: the entity of a node is
   `id:esg_topic/EST-<code>`; the product `internal.engagements` loads the nodes.
8. `ontology/esg/shapes.ttl`, `ifp:EsgTopicShape`: the pattern of `ifp:code` becomes the one of
   `generated-layout.md`, 2.5.
9. `ontology/taxonomies/riskfactor-standin.ttl`: add `ifp:idPrefix "FAC-"`.
   `regulation-standin.ttl`: add `ifp:idPrefix "REG-"`. `macro-standin.ttl`: add
   `ifp:idPrefix "MAC-"`. Codes and labels of these three stay.
10. `ontology/README.md`: the sector and ESG code forms and ids; the new marks; the two new
    properties; "Employee and `ledBy` are not loaded in the demo"; the ESG topics are loaded by
    `internal.engagements`; the open points of section 10 that this file closes point here.
    The two example ids on lines with `SEC-101010` and `SEC-302020` become `SEC-A1a` and
    `SEC-C2b`.
11. `ontology/TESTPLAN.md`: follow `docs/test-plans/ontology.md` (OLG-06, OLG-10, OLG-11, how
    to run).

No class, relation or attribute is added or removed. The version stays `1.0.0`.

---

## 4. Work list: the data products, the agents and the checker

### 4.1 The data products must change

Folder `data-products/`.

1. `_lib/seedlib/standin.py`: the sector nodes get the codes of section 2.1; `sector_id` gives
   `SEC-<code>`. Add the 12 ESG topics of section 2.2 (code, label, level, parent) and a
   function `topic_id(code)` that gives `EST-<code>`.
2. `_lib/seedlib/planted.py`: the four sector ids of section 2.1 (the excluded sectors of the
   mandate restrictions: `SEC-C2b` for mandate 1, `SEC-B1a` for mandate 2, in both cells; the
   sectors of the planted issuers). The restriction texts are "No investments in Stand-in
   Industry C2b" and "No investments in Stand-in Industry B1a".
3. `reference.sector_classification`: `sector_nodes.jsonl` has `sector_id` `SEC-A` ... and
   `code` `A` ...; the other two files use the new ids. Row counts stay 40, 36, 65.
4. `derived.factor_exposures`: section 2.7. In `planted.py` each exposure has the two values of
   `demo-world.md`, 7.3. `contract.odcs.yaml`: the two new columns; `valid_from` becomes the
   second part of the primary key (`primaryKey: true, primaryKeyPosition: 2`); the description
   of the object becomes "One row per portfolio, risk factor and date." `mapping.yaml`: the
   entity gets `previousExposureValue: previous_exposure_value` and
   `weeklyChange: weekly_change`.
5. `internal.engagements`: section 2.6. The planted engagement `ENG-<R>-0001` has the issuer
   `ISS-GL-0042`, status `open`, date `2026-03-30`, summary "Dialogue with Halcyon Robotics AG
   on executive pay.", topic `EST-GV2`. The other five engagements keep generated issuers that
   are not planted entities; each summary has the form "Dialogue with <issuer name> on
   <subject>." and its topic follows the subject (table of `demo-world.md`, 7.8).
   `contract.odcs.yaml` gets the two new objects and the column `topic_id`; `mapping.yaml` the
   two new objects and the relation `ifp:concernsTopic`.
6. `alternative.macro_linkages`: `ISS-GL-0001` has exactly one sensitivity: indicator
   `MAC-0001`, `sensitivity_beta` `"0.75"`. The file keeps 60 sensitivities.
7. `alternative.supply_chain`: `ISS-GL-0002` and `ISS-GL-0005` each have exactly one peer link,
   back to `ISS-GL-0001` (check; change only if the generator gives them more).
8. `reference.officers`: 60 chief executive roles and 30 board seats, as `demo-world.md`, 7.1
   says: `PER-GL-0001` leads `ISS-GL-0001`; `PER-GL-0002` chairs `ISS-GL-0001` and leads
   `ISS-GL-0060`; `PER-GL-0003` to `PER-GL-0060` lead `ISS-GL-0002` to `ISS-GL-0059`, one each;
   29 of them hold one board seat at a second issuer; a person has at most one role at one
   issuer; `ISS-GL-0001` has no other officer.
9. `internal.holdings`: every quantity follows the rule of `demo-world.md`, 7.3, with the
   conversion table there. Planted: `INS-GL-0001` quantity `457`, weight `3.1`; `INS-GL-0042`
   quantity `182`, weight `2.4`, in both cells. `PRT-<R>-M001` holds `INS-GL-0042` and exactly
   one instrument of the issuer `ISS-GL-0042` exists.
10. `reference.fund_holdings`: 62 lines (60 holdings; the restated one has three versions), so
    186 record rows. The latest weights of each global fund add up to `100.0`.
11. Every `product.yaml` gets `row_budget`, after `ingest:`. The numbers: `reference.issuers`
    60, `reference.security_master` 274, `reference.sector_classification` 141,
    `reference.funds` 38, `reference.fund_holdings` 186, `reference.officers` 150,
    `reference.risk_factors` 8, `reference.regional_funds` 15, `market.eod_prices` 2700,
    `market.factor_returns` 240, `market.macro_series` 96, `market.ticks` `null`,
    `alternative.esg_scores` 120, `alternative.supply_chain` 220,
    `alternative.macro_linkages` 68, `internal.clients` 6, `internal.mandates` 22,
    `internal.holdings` 120, `internal.engagements` 39, `internal.deal_events` 4,
    `derived.factor_exposures` 96. `_lib/seedlib/budget.py` takes `RECORD_ROWS` from these
    numbers (or a test proves they are equal); its `LINES` follow: `holdings.jsonl` of
    `reference.fund_holdings` 62, the three files of `internal.engagements` 12, 9 and 6,
    `exposures.jsonl` 32.
12. `mapping.yaml`: add `resolve: must_exist` to the `from` end of the seven relations whose
    `from` entity the same line does not write: `alternative.macro_linkages` `sensitivities`
    (Issuer), `alternative.supply_chain` `supplier_links` (Issuer) and `peer_links` (Issuer),
    `internal.mandates` `restriction_sectors` (MandateRestriction), `reference.officers`
    `roles` (Person), `reference.sector_classification` `sector_hierarchy` (SectorNode) and
    `issuer_sectors` (Issuer).
13. Free text: a generated text (a name, headline, summary, objective, restriction text) names
    an issuer or an instrument only if its row is that entity or has a relation to it. The
    word `Halcyon` occurs only in rows of `ISS-GL-0042`, `INS-GL-0042` and `ENG-<R>-0001`.
14. Decimals: the landing files already have the forms of `generated-layout.md`, 2.4. The new
    columns follow them (two decimals). `quantity` may stay a JSON number.
15. `data-products/README.md`: the sector id on the line with `SEC-101010` becomes `SEC-A1a`;
    the open points of section 8 that this file closes point here; the row budgets and the new
    objects.

The seed (20261221), the demo date and every planted value not named here stay.

### 4.2 The agents must change

Folder `agents/`.

1. Risk: add the template of section 2.3 (two files). `contract.yaml`: `operations` becomes
   `[factor_exposure_changes, fund_holding_weight, holding_totals, portfolio_factor_exposures,
   portfolio_overview]`.
2. Risk, `templates/holding_totals.rq` and `.yaml`: the query and the result part of
   `generated-layout.md`, 4.4. In short: the query returns `?weight_band`, the two counts and
   nothing else, grouped by `?weight_band`, without the sub-query; `result.subject` is
   `{ label: "Weight band {weight_band}" }`; the line `provenance_of` is removed; the statement
   stays. The expected values of `risk-x1` and `risk-x1-m002` stay.
3. Risk, `questions.yaml`:
   - `risk-slice`: `operation: factor_exposure_changes`, `parameters: { portfolio:
     "PRT-{CELL}-M001" }`, eight facts with the values `factor`, `exposure_value`,
     `previous_value`, `weekly_change` of section 2.3 (for example `{ factor: FAC-MOMENTUM,
     exposure_value: "-0.31", previous_value: "-0.19", weekly_change: "-0.12" }`),
     `fact_count: 8`. The comment that says the change cannot be computed is removed.
   - a new entry `risk-slice-m002`: the question "Which factor exposures moved most this week
     in mandate M-{CELL}-002?", `scopes: [m002]`, `use: [publish_test, routing]`, portfolio
     `PRT-{CELL}-M002`, the eight facts of the second portfolio, `fact_count: 8`,
     `must_not_contain` as `risk-q1-m002`.
   - `risk-q2`: add `provenance: { data_product: reference.fund_holdings, valid_from:
     "2026-09-30" }` to its fact. The header comment "what this file cannot say" loses that
     line.
   - the renames of section 2.5.
4. Risk, `projection.yaml`: add the chunk profile `holding_summary` of `generated-layout.md`,
   4.3 (subject `ifp:Holding`, text "{heldIn.name} holds {holdsInstrument.name}: weight
   {weightPct} percent, quantity {quantity}.", `refs: [["ifp:holdsInstrument",
   "ifp:issuedBy"]]`). The profile `instrument_profile` gets `refs: [["ifp:issuedBy"]]`. The
   comment about "by its subject only" is rewritten: a chunk is removed when any entity it
   references is restricted.
5. Risk, `instructions.md`, `README.md`, `TESTPLAN.md`: "what moved this week" is answered with
   `factor_exposure_changes`; `portfolio_factor_exposures` gives the current sizes.
6. Research, `questions.yaml`: `research-q7` gets `use: [publish_test, routing]`, the fact
   `{ indicator: MAC-0001, indicator_name: "Stand-in Policy Rate", sensitivity_beta: "0.75" }`
   and `fact_count: 1`; the sector id `SEC-101010` becomes `SEC-A1a`; the renames of section
   2.5.
7. Research, `projection.yaml`: `instrument_profile` gets `refs: [["ifp:issuedBy"]]`;
   `deal_note` gets `refs: [["ifp:targets"]]`; the comment as in step 4.
8. Client, `contract.yaml`: `terms.classes` gets `ifp:EsgTopic`, `terms.relations` gets
   `ifp:concernsTopic`. `projection.yaml`: node `ifp:EsgTopic`; edge `ifp:concernsTopic` with
   the constant weight `"1.0"`; `engagement_note` gets `refs: [["ifp:engagesWith"]]`; the
   comment as in step 4. Template: section 2.4.
9. Client, `questions.yaml`: `client-q5` gets `use: [publish_test, routing, suggestion]` and
   the fact `{ engagement: "ENG-{CELL}-0001", issuer: ISS-GL-0042, engagement_status: open,
   engagement_date: "2026-03-30", topic: EST-GV2, topic_name: "Stand-in Topic GV2" }`, without
   `fact_count`; the sector ids `SEC-302020` and `SEC-201010` become `SEC-C2b` and `SEC-B1a`;
   the restriction texts follow section 4.1, step 2; the renames of section 2.5. `client-q3`
   may keep the full objective text as its expected value.
10. Trading, `questions.yaml`: the planted quantities change in three places: `"12500"`
    becomes `"457"` (`INS-GL-0001`, twice) and `"8000"` becomes `"182"` (`INS-GL-0042`).
    `projection.yaml`: `instrument_profile` gets `refs: [["ifp:issuedBy"]]`; the comment as
    in step 4.
11. Ops, `questions.yaml`: the renames of section 2.5.
12. Every `questions.yaml`: the header comment says `cells` is a key of the format
    (`generated-layout.md`, 4.5), not "an addition of this branch"; decimals are written in the
    form of `generated-layout.md`, 2.4.
13. `agents/README.md`: the table row of `risk` lists the five operations; the section "The
    slice" says the question is answered by `factor_exposure_changes`; the open points this
    file closes point here.

`systems/sample-dashboard/` needs no change: it uses two Ops operations that do not change.

### 4.3 What stays as it is

- Every class, relation and attribute name of the ontology.
- Every operation name except the new `factor_exposure_changes`.
- Every planted marker, name, id and value that sections 2 to 4 do not name.

### 4.4 The checker follows (`tests/semantics/`)

Each follower changes the tests and fixtures of its own part.

1. `denylist.yaml`: a new list, one rule per scheme, applied to every `skos:notation` of the
   scheme and to the `code` column of the rows that load it:
   - `sector-standin`: no code of digits only (the code form of licensed sector schemes);
   - `esg-standin`: no code that is one of the letters E, S, G alone or with one digit (the
     code form of a public sustainability reporting standard).
   The top comment says: the hashed list of category names is a guard, not a copy of a scheme;
   it was decided to keep it. `tests/semantics/README.md` says the same in one sentence.
2. Ontology tests and fixtures (`fixtures/ontology/good/sectors.ttl`, `instruments.ttl`,
   `clients.ttl`): the new sector ids and codes; a test that every decimal property and
   decimal attribute has `ifp:scale`, with the values of section 3, step 2; a test that every
   scheme has `ifp:idPrefix`; a test that attribute names are unique and differ from property
   names. The sample text "code 101010" in `test_ontology_taxonomies.py` must now be found by
   the code-form rule when it stands as a sector code.
3. Data-product tests and `fixtures/data-products/demo_world.yaml`: the new sector ids; the
   test of the sector code lengths becomes a test of the pattern of section 2.1; `row_budget`
   equals the rows the generator writes; the two versions and the change of every exposure;
   the engagement objects and the planted engagement; the officers; the quantity rule for
   every mandate holding; the free-text rule of section 4.1, step 13; `seedlib/standin.py`
   equals the ontology's schemes (codes, ids, labels, levels, parents).
4. Agent tests and `fixtures/agents/demo_world.yaml`, `sample_world.yaml`, `bad_cases.yaml`:
   the new sector ids; the quantities `457` and `182` in place of `12500` and `8000`; a
   holding chunk with `refs` is a good case now;
   the keys `cells`, `contains`, `provenance`; no id with a cell suffix, and two entries share
   an id only when their `cells` do not overlap; the aggregate rule (no entity, no
   `provenance_of`, a subject with a label only); the chunk rule (`refs` paths use edges of
   the projection and start at the subject); the comparison rules of `generated-layout.md`,
   4.5.

---

## 5. What later branches build from

| Branch | Reads |
|---|---|
| compiler (08) | layout 2.2 to 2.5 (marks, attributes, scale, id prefix), 3.2 to 3.4 (mapping keys, `row_budget`), 4.2 to 4.5 (`terms.properties`, weights, chains, chunk `refs`, template rules, aggregate rules, question keys), 5 (nine caps), 7.3 to 7.12, 8 (codes `missing_scale`, `attribute_name_clash`, `chain_rule`, `chunk_rule`, `question_rule`) |
| ingest | api/ingest A7 (load order with both ends), A9 (check kind `scale`, either end resolved, null end), layout 7.6, 7.7 |
| projection builder (16) | api/projection-builder steps 1 to 4 and section 7 (property columns, weights, chain depth, chunk `refs`, question tests with `cells`, comparison), test rows 33 to 37; data-model 3.3 |
| query API (18) | api/query-api 4.2 (chunk rule), 6.1 (`values.refs`), 6.2 (decimal form), 9 (totals), test rows 19, 36 to 38; tokens 4.4 |
| ask service, agent runtime | api/ask-service 5.2 and routing; api/agent-runtime, guided mode: entries of the other cell or scope are skipped; entries with the same question text are one match |
| catalog API | api/catalog-api 5.1, 5.9: `other_names`, kind `attribute`; data-model `cat.glossary_term` |

---

## 6. Needs a change in a file this branch may not edit

These files are edited by another branch. The change is small in each case.

| File | Change |
|---|---|
| `docs/contracts/api/jobs.md`, section 1 (`preflight`), and `docs/test-plans/job-preflight.md` | `preflight` also warns when the clock is before `2026-12-18T18:00:00Z` or at or after `2027-06-30`: "the demo data is valid only between these moments; ingestion will reject rows" (S-56). A warning, not a stop |
| `docs/contracts/api/opa-policy.md`, the row `caps` | "the eight numbers" becomes "the nine numbers"; `policy/caps.yaml` gets `chain_depth_cap: 4` (S-27) |
| `docs/contracts/api/ontop-supervisor.md` | if the supervisor checks the prefix lines of a query, it must admit `PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>` beside `PREFIX ifp:` (S-24) |
| `docs/design/design.md` (the row "Entity-resolution tooling") and `docs/design/left-out.md` (the same row) | "the dated ISIN / LEI / FIGI crosswalk" becomes "matching on platform ids; a dated identifier crosswalk is left out of this build" (S-64) |
| `docs/contracts/README.md` | name this file in the list of contract files |

---

## 7. Decided on judgement

These can be turned back without touching the rest.

- **ESG codes (S-02).** `E1`, `S1`, `G1` were changed because a public sustainability
  reporting standard numbers its topics in that form. The lead named only the sector codes.
  Turning it back means: section 2.2 the other way round and the old shape pattern.
- **Risk factor codes (S-02).** `VALUE`, `MOMENTUM`, `SIZE` and the others stay. They are
  ordinary words of finance, not codes of a scheme.
- **The change over a week is a value of the data product (S-07)**, not computed in the
  template. The other way needs both versions in one build, which the selection rule of
  data-model 2.8 does not give.
- **A fixed scale per property (S-13)**, not "no trailing zeros".
- **No crosswalk, no two-mandate row in the demo (S-63, S-64).** Both cases are changed, not
  planted.
- **Research build bound 6,000 rows (S-55).** A bound from the row counts of section 6 of the
  demo world; no build has been run against it.
