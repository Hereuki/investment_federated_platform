# Changes after the semantics alignment

> **Drawing 07 (2026-12-25).** This is a history file. Where it says Ontop, SPARQL, the steward
> endpoints or the translator, it describes the design of that time. Ontop was removed in branch 54,
> when Neo4j had replaced it (`docs/design/decisions.md` 4a; `docs/plan/delivery-plan.md`, phase H);
> the rows below are the record, and the current contracts describe the Neo4j design.

The ontology, the data products and the agent folders were written from the contracts. Their
writers, reviewers and fixers left open points: places where the contracts were silent, wrong or
did not fit each other. This file records every open point with its decision. The decisions are
written into the contracts; this file says where, and which folders must follow.

The decisions were reviewed twice. Section 9 lists what the second review found and what was
done with each finding. Section 10 says where every reported open point went. When the three
folders had followed, the whole branch was reviewed once more: section 11.

How to read it:

- **Id**: `S-<nn>`. Other files refer to these ids. Ids from `S-72` on came with the second
  review; `S-91` came with the review of the finished branch.
- **Source**: the list the point came from (`ontology`, `data products`, `agents`: the reports
  of the three branches and their README files), the direction of the lead (`D-1` to `D-13`)
  and the second review (`review`).
- **Written in**: the contract text that now holds the rule. `layout` = `generated-layout.md`,
  `demo` = `demo-world.md`.
- **Must follow**: `ONT` = `ontology/`, `DP` = `data-products/`, `AG` = `agents/`, `CHK` = the
  semantics checker `tests/semantics/`, `C08` = the schema compiler (branch 08), `B16` = the
  projection builder (branch 16), `Q18` = the query API (branch 18), `LIB` = the shared library
  `ifp_common`, `other` = named in the row. `-` = nothing to do.

Sections 2 to 5 hold the exact values and the three work lists for the folders that exist
today. Section 6 lists what later branches build from. Section 7 lists changes needed in files
this branch may not edit. Section 8 lists what was decided on judgement and can be turned back.

Nothing is released yet. So the ontology, every data product, every contract and every template
keep version `1.0.0`.

---

## 1. The decisions

### 1.1 Stand-in taxonomies

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-01 | D-1; ontology, data products, agents | Sector codes are letters in three levels: `A`, `A1`, `A1a`. Ids are `SEC-<code>`. The digit codes (2, 4, 6 digits) had the form of a licensed scheme and are gone. The labels do not change: the code is the key at the end of the label. Full list in section 2.1 | layout 2.5, 7.12; demo 6, 7.1 | ONT, DP, AG, CHK |
| S-02 | D-1; review | The same test for the other schemes: the codes of a scheme, taken together over all its levels, may not have the form of the codes of a real scheme. ESG codes `E`, `S`, `G`, `E1` ... had the form of a public sustainability reporting standard. The first answer, `EN`, `SO`, `GV` with a digit, was worse: these are indicator codes of a public reporting guideline. The codes are now `XA`, `XB`, `XC`, `XA1` ... `XC3` (section 2.2). Regulations (`GL-01` ...) and macro indicators (`0001` ...) stay. One capital letter at the first sector level is also how public statistical classifications letter their sections; the form `A`, `A1`, `A1a` over three levels is no scheme's. The checker gets one list of refused code forms per scheme (section 3, step A-13) | layout 2.5; demo 7.8 | ONT, DP, AG, CHK |
| S-72 | review | Two risk factors are renamed: `YIELD` becomes `CARRY`, `LIQUIDITY` becomes `TERM` (section 2.8). With the two old words the eight factors were, in name and in number, the eight factor groups of one licensed factor classification. Every value, count and order stays; no two changes are equal in size, so no order changes. The checker refuses the two old codes | layout 2.5; demo 7.1, 7.3 | ONT, DP, AG, CHK |
| S-03 | ontology | Every scheme states `ifp:idPrefix`. The entity id of a concept is the prefix plus the notation: `SEC-`, `EST-`, `FAC-`, `REG-`, `MAC-`. ESG topics get ids `EST-<code>` (before: the bare code) | layout 2.5 | ONT, DP, AG, CHK, C08 |
| S-04 | ontology | The address of a concept is `tax:<scheme>/<notation>`. In a Turtle short name the `/` is escaped (`tax:sector-standin\/A1`). Kept as it is | layout 2.5 | - |
| S-05 | D-7; data products | `generated/taxonomies/<scheme>.json` has a fixed format: scheme, label, stand_in_for, synthetic, concept_class, id_prefix, levels, and `concepts` with code, id, label, level, broader. Until the compiler exists, `seedlib/standin.py` holds the same lists and a test compares them with the ontology | layout 7.12, 3.5 | DP, CHK, C08 |
| S-06 | D-13; ontology | The deny list of licensed category names, kept as hashes, stays. It is a guard, not a copy of a scheme | this file | CHK (wording, step A-13) |
| S-73 | ontology; review | A stand-in has the same kind of structure as the scheme it replaces (a tree with levels, or a flat list): that is the owner's decision D6. Its numbers of levels and nodes are its own (sector: 3 levels with 4, 12 and 24 nodes). The level words `Sector`, `Group`, `Industry`, `Pillar`, `Topic` are ordinary words and stay. The checker keeps its rule against the one licensed shape (4 levels with 11 top nodes) | layout 2.5 | - |
| S-74 | ontology | `ifp:standInFor` is free text that names the kind of scheme replaced. The five values of ontology 1.0.0: `GICS / ICB`, `SASB`, `Barra`, `a licensed regulatory taxonomy`, `a licensed macro indicator taxonomy` | layout 2.5 | - |

### 1.2 The slice and the questions

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-07 | D-2; agents | The slice question is answered by the Risk operation `factor_exposure_changes` (REST `/v1/risk/factor_exposure_changes`), with one parameter, the portfolio. The change is supplied by the data product as its own values (`previousExposureValue`, `weeklyChange`), not computed in the template. Reason: a build holds only the newest version of a record (data-model 2.8), so the version of a week before is not in a standing build and a self-join cannot read it; and a plain property read is the surest thing for Ontop. Each exposure has two record versions, `2026-12-11` and `2026-12-18`. `portfolio_factor_exposures` stays. Template in section 2.3 | layout 4.2, 7.8, 7.10; demo 3, 7.3, 8; api/oversight-service | ONT, DP, AG, CHK, C08 |
| S-08 | data products | A factor exposure is a unit-free number of the stand-in factor model, written with two decimals. The definition of `ifp:exposureValue` says so | demo 7.3 | ONT |
| S-09 | D-3; agents | `questions.yaml` has the key `cells: [eu]` or `[us]`; left out means both. An entry of the other cell is skipped by the builder (publish tests), by `ask-service` (suggestions, routing examples) and by the agent runtime (guided mode). The id of a question is the same in both cells: there are no ids with a cell suffix. Renames in section 2.5 | layout 4.5; api/projection-builder 7; api/ask-service 5.2; api/agent-runtime | AG, CHK, C08, B16, other: ask-service, agent runtime |
| S-10 | agents | One operation per entry. A question with two operations is two entries with the same question text and the ids `<id>` and `<id>b`. In guided mode entries with the same question text are one match | layout 4.5; api/agent-runtime | AG (already so), other: agent runtime |
| S-11 | D-8; agents; review | An entry can also say `contains` (a text inside a string column) and `provenance` (data product and dates of the fact). The provenance keys are compared with the columns `?_prov_source`, `?_prov_valid_from`, `?_prov_valid_to` and `?_prov_known_at` of the compiled query; `provenance` is not allowed on a total. It cannot say: the range of a value, `live`, the number of items outside the view, a fixed time pair, totals from the other cell. Those are tested at level L3 by the stack tests | layout 4.5, 8 (`question_rule`) | AG, CHK, C08, B16 |
| S-12 | D-8; agents; review | Expected values are compared: an entity by its id, a decimal as a number, integer and boolean by value, a `dateTime` as a moment (Ontop returns `+00:00` where the contract writes `Z`), every other value as exact text. One routine, `ifp_common.questions.matches` (S-76) | layout 4.5; api/projection-builder 7 | CHK, B16, LIB |
| S-13 | D-8; ontology, data products, agents; review | The written form of a decimal is fixed in one place: a fixed scale per property (`ifp:scale`). Scale 0: `quantity`, `totalScore`, `environmentScore`, `socialScore`, `governanceScore`, `limitPct`. Scale 1: `weightPct`, attribute `revenueSharePct`. Scale 2: `navAmount`, `indicativeValue`, `exposureValue`, `previousExposureValue`, `weeklyChange`, attribute `sensitivityBeta`. Reason: the planted values already have these forms (`4.5`, `4.0`, `0.00`), and "no trailing zeros" would change them. At the border ingestion accepts fewer decimals than the scale and rejects more (check kind `scale`). The query API writes every graph decimal with exactly its scale, rounded half up; a computed column states its scale. One routine, `ifp_common.decimals.fixed` (S-76) | layout 2.4, 3.6, 4.4, 7.5, 7.7; api/query-api 6.2; api/ingest A9 | ONT, DP, AG, CHK, C08, Q18, LIB, other: ingest |
| S-14 | agents; review | Two questions had no fact to expect. Now planted: `ISS-GL-0001` has exactly one macro sensitivity (`MAC-0005` Stand-in Energy Price Index, `0.75`) for `research-q7`; the engagement `ENG-<R>-0001` for `client-q5`. The first choice, `MAC-0001` Stand-in Policy Rate, did not fit an energy company | demo 7.1, 7.8, 8 | DP, AG, CHK |
| S-75 | review | The compiler writes two forms of each question file. The routing form `generated/questions/<agent>.json` holds, per entry, `id`, `question`, `scopes`, `cells`, `time`, `use`, `expect.operation` and `expect.parameters`; it is in the images of `ask-service` and of the agent. The test form `generated/questions/<agent>.tests.json` holds the entries with `publish_test` with every key; it is in the image of `projection-builder` only. Expected values are never stored in a database, embedded, logged, audited or sent to a model. One source file and one image serve both cells, so the builder's image holds the expected values of both cells: right for the demo only. With real data an expected value of a walled or resident fact may not be written into `questions.yaml`; such an entry states `fact_count` and `must_not_contain` only | layout 4.5, 7.1; api/projection-builder 2, 7; api/ask-service 5.2; api/agent-runtime | C08, B16, other: ask-service, agent runtime |
| S-76 | review | The shared routines are specified: `ifp_common.decimals.fixed(value, scale) -> str` (exactly `scale` decimals, half up away from zero, zero without a minus sign, a float is refused); `ifp_common.questions.holds_here(entry, cell, scope_slug) -> bool`; `ifp_common.questions.matches(entry, rows, template) -> list[str]` (the list of what does not match; empty = passed). Test cases LIB-24 and LIB-25 | tokens 8.12; test plan shared-library | LIB, B16, Q18 |

### 1.3 Barriers

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-15 | D-4; agents; review | Every chunk row records the entities it references in the column `refs`: the subject; every entity a placeholder of the text reads; every entity on a path of the spec key `refs`, at each step of the path and not only at its end; and every entity the name net finds (S-79). Each entry is `<class in snake_case>/<id>`. The query API removes a chunk when any of them is restricted; a search fact lists them in `values.refs`. `chunk_id` is `<profile>:<class in snake_case>/<subject id>`. A placeholder without a target gives an empty text; several targets are joined by `, ` in the order of their ids. Chunks about holdings and engagements are allowed again when they carry `refs` | data-model 3.3; layout 4.3, 7.6; api/projection-builder step 4; api/query-api 4.2, 6.1; demo 7.7 | DP (test), AG, CHK, C08, B16, Q18 |
| S-79 | review | The name net. The builder adds to `refs` every node of the build whose `name` stands in the filled chunk text as whole words (names shorter than 4 characters are not searched). So a forgotten `refs` entry does not leak a name, and the free-text limit shrinks to: a text that names an entity by a word that is not its `name`, or an entity that is not in the build | layout 4.3; api/projection-builder step 4, test row 38; demo 7.7 | B16 |
| S-16 | D-5; agents; review | `terms.properties` limits both: what a template may read and what a build copies. A build table has only the listed property columns. The layout says how the compiler applies the first limit | layout 4.2, 4.3; data-model 3.3; api/projection-builder step 1 | C08, B16 |
| S-17 | D-6; agents | A total names no entity and no record. `holding_totals` returns one fact per weight band with `weight_band`, `holding_count`, `group_size`. The subject has only a label (`Weight band large`); class and id are null; no column is an entity; there is no `provenance_of`. In the fact's provenance `data_product`, `owner`, `valid_from`, `valid_to`, `known_at` and `quality_score` are null; `freshness_ok` and `synthetic` describe the whole build. The same shape in an ordinary session and across cells. Template in layout 4.4 | layout 4.4; tokens 4.4; api/query-api 9; api/web (Evidence tabs); demo 8 | AG, CHK, C08, Q18, other: web app |
| S-77 | review | A total carries no free text. Every column of a total is `integer`, `decimal`, `boolean` or `enum`, and an `enum` column states `values`, the closed list of its group labels. No `entity`, `string`, `date` or `dateTime` column. The `SELECT` returns exactly the variables of the columns. `label` names `enum` columns only, `statement` names columns only. The query API checks every row again at run time: an enum value outside `values`, or an address, ends the request with 500 `internal_error`; the home side refuses a remote envelope that breaks the rule (502 `xregion_remote_invalid`). In the demo: `{ name: weight_band, var: weight_band, type: enum, values: [large, other] }` | layout 4.4, 8 (`aggregate_rule`); api/query-api 9, 9.1, test row 39; test plan xregion-broker | AG, CHK, C08, Q18 |
| S-78 | review | No walled or resident value in a text the platform shows or sends: `instructions.md`, `agent.yaml`, the `summary` and `description` of a template, the description of a parameter, the text of a question. The compiler cannot know which values are walled; the semantics checker tests the rule for the planted values (code `planted_value`) and the barrier tests search every prompt for the markers | layout 4.6 | AG, CHK (both: see S-91) |
| S-91 | review of the branch | The text and the parameters of a question name a walled or resident record by its id, never by one of its values. `ops-q2` and `ops-q4-regional` named a regional fund by its name ("the Atlas Europe Equity Fund"); the routing form holds the entries of both cells and is in images of both cells, so the name of an EU fund was in the US images and the reverse. Now the text is "fund FND-<R>-0001". The name of a global record (an issuer, a global fund) may stand in a text. The checker searches the routing form of every entry (id, text, scopes, cells, time, use, operation, parameters) for the planted values, and the names of the six regional funds are among them; the expected values are not searched | layout 4.5, 4.6; demo 8 | AG, CHK |
| S-18 | D-1, D-6; ontology | The example of `api/xregion-broker.md` used an invented operation, `ifp:Sector` and a fact with an entity. It now shows `holding_totals` with the shape of S-17 | api/xregion-broker | - |

### 1.4 Ontology rules

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-19 | D-7; ontology | A relation attribute is declared inside the relation: `ifp:attribute [ ifp:name "revenueSharePct" ; ifp:datatype xsd:decimal ; ifp:scale 1 ]`. It becomes a column of the relation's table and is read as `ifp:<name>` on the link node. An attribute name is unique among all attributes and differs from every property name (`attribute_name_clash`) | layout 2.2, 7.3 | ONT (scale), CHK, C08 |
| S-20 | ontology | `ifp:name` has two uses and keeps them: a value property of entities, and, inside an attribute declaration, the attribute's name | layout 2.2 | - |
| S-21 | D-7; ontology | An attribute may carry rules inside its declaration: `sh:minInclusive`, `sh:maxInclusive`, `sh:in`. They become checks of kind `range` and `in`. None is required today | layout 2.2, 7.7 | C08 |
| S-22 | D-7; agents | `provenance_of` of a template may name a link node. A link node has the record terms (`ifp:recSource`, `ifp:recValidFrom`, `ifp:recValidTo`, `ifp:recKnownAt`) | layout 4.4, 7.3 | C08 |
| S-23 | D-7; agents; review | The compiler puts the provenance pattern and the identity check into the outermost group of the query. A template may hold at most one sub-query, not nested; the subject variable and the `provenance_of` variable are visible in the outermost group. An aggregate gets the identity check and no provenance pattern | layout 4.4, 7.5 | C08 |
| S-24 | D-7; agents; review | A template may use the prefixes `ifp:` and `xsd:` and no other. The compiled query declares both. The Ontop supervisor needs no change: its admission checks do not look at prefix lines | layout 4.4, 7.5 | C08 |
| S-25 | D-7; agents | An edge weight may come from a property of the class at one end (`"Holding.weightPct"`) or from an attribute of the edge's own relation (`"suppliesTo.revenueSharePct"`), times `scale` | layout 4.3; api/projection-builder step 2 | C08, B16 |
| S-26 | D-7; agents | `combine` of a chain is one of `product`, `min`, `max`, `sum`. One list in both files | layout 4.3; api/projection-builder step 3 | C08, B16 |
| S-27 | D-7; agents | The largest chain depth is a cap: `chain_depth_cap: 4`, the ninth number of `policy/caps.yaml`. A chain's `depth` is at least 1, at most the number of steps of its path and at most the cap (`chain_rule`) | layout 4.3, 5, 7.8 | C08, B16, other: policy (section 7) |
| S-28 | agents | The tables `reach_<chain>`, `d_<name>` and `score` have no ontology terms in the first build and are not in the Ontop mapping. No template reads them. A template that needs a chain walks its relations a fixed number of steps | layout 4.3; data-model 3.3; api/projection-builder step 3 | C08, B16 |
| S-36 | D-11; ontology | `ifp:DataProduct`, `ifp:OntologyDomain`, `ifp:CoreGraph`, their sixteen named individuals, `ifp:graphKind` and the marks are platform terms. The compiler makes no table, no glossary entry and no domain for them | layout 2.2 | C08 |
| S-37 | D-11; ontology | Example addresses of FIBO that do not exist are replaced by the verified ones of the ontology. Issuer: `https://spec.edmcouncil.org/fibo/ontology/FBC/FinancialInstruments/FinancialInstruments/Issuer`. Venue is linked to `https://spec.edmcouncil.org/fibo/ontology/FBC/FunctionalEntities/Markets/Exchange`; the example of a class without an equivalent is `ifp:Mandate` | layout 2.3; api/catalog-api 5.1; api/oversight-service | - |
| S-38 | ontology | A class has a FIBO link or the mark `ifp:noFiboEquivalent true`. There is no third state "not verified" | layout 2.3 | - |
| S-39 | ontology | The glossary is made from `rdfs:label`, `skos:altLabel` and `skos:definition`; there is no glossary file. Kinds: `class`, `relation`, `property`, `attribute`, `concept`. An entry has `other_names` (the alternative labels). Platform terms are not in the glossary. A concept takes the domain of its scheme's concept class | layout 2.2, 7.11; data-model (`cat.glossary_term`); api/catalog-api 5.1, 5.9 | C08, other: catalog-api |
| S-40 | ontology | A value property is declared once, with `ifp:domain` and `ifp:coreGraph`, even when several classes use it. There is no "reference only" mark | layout 2.2 | - |
| S-41 | ontology | A relation has one subject class (one `rdfs:domain`) and belongs to one ontology domain. Where two classes need the same kind of link, there are two relations (`hasPortfolio` and `hasMandatePortfolio`; `governedBy` and `subjectTo`) | layout 2.2 | - |
| S-35 | ontology | There is no check kind for "at least one link". A link that must exist is enforced by `required` on the column that holds the other end's id, together with `resolve: must_exist` | layout 7.7 | - |
| S-84 | ontology | Series values have no ontology term and no shape. The series kinds are a platform list (layout 3.3). A bad tick value is refused by the stream's own check (`api/stream.md`), not by an ontology shape | layout 3.3 | - |
| S-85 | ontology | One role per person and issuer: a link is known by its two ends, so a person who holds two roles at one issuer has one link with both roles in the one title. The demo plants no such person ("a person has at most one role at one issuer"). A stated limit | demo 7.1 | - |
| S-86 | ontology | Five FIBO links are close matches, not exact ones: `EsgAssessment`, `Benchmark`, `SectorNode`, `ClientContact`, `Venue` (`ontology/README.md`, section 8). They stay. The owner of the ontology confirms them; no contract depends on the answer | - | other: the owner |

### 1.5 Templates, projections and instructions

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-80 | agents; review | Six rules that only the checker held are contract rules now, with compiler codes. (1) `subject_class`: the query types the subject variable with the class of `result.subject.class`, or binds it from an entity parameter of that class. (2) `column_type`: the type of a column fits what its variable is bound to. (3) `parameter_mismatch` also says: every parameter of type `entity` comes back in every row, as an `entity` column or as the subject. (4) `forbidden_sparql` also says: no `SELECT *`, `LIMIT`, `OFFSET`, `FROM` or `GRAPH`; a `SELECT` template ends with an `ORDER BY` whose last key cannot be equal in two rows; no `GROUP BY` and no aggregate function outside the sub-query of a template with `aggregate: false`. (5) `instructions_rule`: `instructions.md` is not empty and at most 2,500 characters. (6) a `series` entry of a projection has one of the kinds `eod_close`, `factor_return`, `macro_value` (`stream_source_in_plan`). Two source files break them today: `fund_holding_weight.rq` has no `ORDER BY`, and the column `engagement_status` of `stewardship_engagements` is `string` where its parameter is `enum` (section 5, steps C-3 and C-9) | layout 4.3, 4.4, 4.6, 8 | AG, CHK, C08 |
| S-81 | agents; review | Two rules stay rules of the checker only: `cross_product` (a query with parts that share no variable) and `link_untied` (a link node not tied to its relation and both ends). They are advice on writing; the compiler does not refuse them. The checker's `publish_test_empty` is part of `question_rule`. The checker's `chunk_names_restrictable` is replaced by the `refs` rule of S-15 | layout 8 | CHK |
| S-82 | agents; review | The three SPARQL forms the agents' report named as doubtful for Ontop (a sub-query with `GROUP BY`, `ABS()` in `ORDER BY`, `BIND (IF(...))`) were run against Ontop 5.5.0 by the first reviewer of this branch and passed. The run is not part of the repository. The compiler branch repeats it as a test at level L2 | - | C08 |
| S-83 | ontology; agents | `tests/semantics/` stays an independent check of the source files. The compiler's `test` target does not call it. Its two skipped tests (the compiler half of OLG-14, and OLG-15) are switched on by the compiler branch | test plan ontology | C08, CHK |
| S-42 | agents | The example Risk contract and projection of the layout follow the real folder: Mandate, MacroIndicator, `terms.properties`, five operations, a holding chunk with `refs` | layout 4.2, 4.3 | - |
| S-43 | agents | The catalog entry of an operation takes its `summary` from the template | layout 7.10 | C08 |
| S-89 | review | A fact of a total is exempt from the quality target of a contract: its score is null by rule and says nothing about quality | layout 7.10 | C08, Q18, other: web app |
| S-90 | review | Plans: every decimal column of a build plan carries its `scale` (the builder needs it for chunk texts); `src_resolve` and `resolve` are left out when the value is `none`; the printed example is cut short | layout 7.6 | C08 |

### 1.6 Data products and ingestion

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-29 | D-7; data products | A relation of a mapping may state `attributes:` (attribute name to source column) | layout 3.3, 7.6 | C08, other: ingest |
| S-30 | D-7; data products | `resolve` may stand on the `from` end, the `to` end and a series `subject`. `must_exist` is met by an id in the class table, by an earlier line of the same file, or by an entity the same line writes. The default is `none`. The plan holds `src_resolve` for the `from` end, and the load order counts both ends | layout 3.3, 7.6; api/ingest A7, A9 | DP, CHK, C08, other: ingest |
| S-31 | data products | A relation whose `from` or `to` id is built from a null or empty column writes no link row and no error | layout 3.3; api/ingest A9 | C08, other: ingest |
| S-32 | D-7; data products | `not_future` is a custom quality rule of the data contract: `{ type: custom, engine: ifp, implementation: not_future, severity: score, dimension: timeliness }`. It is also a check kind: a date is not later than the UTC day the batch started | layout 3.2, 7.7 | DP (already so), C08, other: ingest |
| S-33 | data products | A series entry of a mapping may state `when: { column: kind, equals: trade_price }`. The time of a point is the column `ts` | layout 3.3 | C08 |
| S-34 | D-7; data products | `product.yaml` has `row_budget`: the record rows per cell after the first load, the number of demo 6; `null` for a stream. The generators and the tests read it; the compiler accepts the key | layout 3.4; demo 6 | DP, CHK, C08 |
| S-44 | data products | The data contract is ODCS `apiVersion: v3.2.0`. The key `dataProduct` is kept | layout 3.2, 7.11 | - |
| S-45 | data products (G-d) | `required: true` in a data contract means "never null". A field that is always present but may be null is `required: false` | layout 3.2 | - |
| S-46 | data products (G-e) | `freshness_target_seconds` is the contract's `frequency` (batch) or `latency` (stream) in seconds | layout 3.4 | - |
| S-47 | data products | The generators are at `data-products/<family>/<product>/generator.py` | api/ingest B1 | - |
| S-48 | data products | The five rows ingestion must reject sit in the normal landing files, after the good rows | demo 7.5; test plan data-products | - |
| S-60 | data products | Reject row 2 names a portfolio that does not exist either. The wall stage runs first, so its reason is `unknown_wall` | demo 7.5 | - |
| S-61 | data products | The planted bad tick (the 50th message, value -1) is already fixed in `api/stream.md`. Closed | - | - |
| S-56 | D-10; data products; review | Ingestion rejects a `known_at` later than now. The demo data is known up to `2026-12-18T18:00:00Z`. So the demo is valid when the clock is at or after that moment; `preflight` should warn before it. There is no later bound: the three planted future ESG rows are dated `2099-12-31` (before: `2027-06-30`, which would have ended the demo's validity on that day) | demo 1, 7.6; api/ingest A9 | DP, CHK, other: preflight (section 7) |

### 1.7 Planted values

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-49 | D-9; ontology, data products; review | The stand-in ESG topics are loaded: `internal.engagements` writes the 12 topics, the 9 hierarchy links and, for each of the 6 engagements, one issuer link and one topic link (39 rows). The Client contract reads them. The planted engagement has the topic `EST-XC2`. The subject of a summary decides the topic, by the definitions of the topics in the ontology (section 2.6). `Employee` and `ledBy` stay in the ontology and are "not loaded in the demo": no question needs them | demo 3, 6, 7.8; layout 2.5 | ONT (README), DP, AG, CHK |
| S-50 | D-10; data products; review | Quantity, price, portfolio value and weight of a mandate holding fit each other: quantity = weight / 100 x NAV / value of one unit, rounded half up, at least 1. For a share one unit is one share; for a bond one unit is 100 of face value in the bond's currency. The division is exact decimal arithmetic, rounded once at the end. The conversion rates are fixed in demo 7.3. A stated simplification: every quantity is sized with the close and the rates of the demo date, whatever the date of the holding row. Planted quantities: `457` (`INS-GL-0001`, before `12500`) and `182` (`INS-GL-0042`, before `8000`) | demo 7.3, 8; layout 3.6 | DP, AG, CHK |
| S-51 | D-10; data products; review | The 20 holdings of a mandate portfolio are a part of it; the rest of the value is in assets the demo does not list (cash and other holdings). Their weights add up to between `30.0` and `65.0`, not to 100 | demo 7.3 | - |
| S-52 | D-10; data products | `reference.fund_holdings` has 60 holdings in 62 versions: 186 rows (before: 190). The latest weights of each global fund add up to `100.0`; fund quantities are free | demo 6, 7.2 | DP, CHK |
| S-53 | D-10; data products | 60 persons, 90 roles: every issuer has one chief executive. `PER-GL-0002` is the chair of `ISS-GL-0001` and also the chief executive of `ISS-GL-0060`; one generated person (`PER-GL-0003` to `PER-GL-0060`) leads each of `ISS-GL-0002` to `ISS-GL-0059`; 29 generated persons hold a second role, a board seat | demo 6, 7.1 | DP, CHK |
| S-54 | D-10; data products | Prices and factor returns cover 30 trading days (`2026-11-09` to `2026-12-18`). A window of 30 days is 31 calendar days and holds 23 points per series | demo 3, 6 | - |
| S-55 | D-10; data products | A research build stays under 6,000 rows and 300 chunks. This is a bound, not a planted number. Per cell: 1,567 graph rows and 3,036 series points | demo 6 | - |
| S-57 | data products | Values the generators choose are named: the four venues, the coined names, "no global fund is domiciled in `JUR-LU` or `JUR-US`". Every value an ontology shape requires is supplied, also where the demo world does not name it | demo 7.1 | - |
| S-58 | data products; agents | A peer pair is two links, one in each direction (50 pairs, 100 rows); `peerOf` is read from its subject. A supplier link runs from the supplier to the customer. `ISS-GL-0002` and `ISS-GL-0005` each have one peer link, back to `ISS-GL-0001` | demo 6, 7.1 | DP (test), CHK |
| S-59 | data products | The restriction texts of the US mandates are written out, with the new sector ids | demo 7.3 | - |
| S-87 | data products | Coined and planted names were not searched in registers of companies or persons; a likeness to a real name is by chance. The venue codes `XSTA`, `XSTB`, `XSTD`, `XSTG` have the form of a public market code; the writer of the data products chose them against the public code list so that none is a registered one. That check was not repeated here | demo 7.1 | - |
| S-88 | ontology; data products; agents | Limits that stay and are stated: a regulation is a name and a code only; a deal value may lack a currency; the three score names of an ESG assessment repeat the three pillars; generated supplier links are random; every question is `time: latest` (S-11); source files hold no SQL, so the independent expected answers are stated in words and computed by the stack tests | `ontology/README.md` 10; `data-products/README.md` 8; `agents/README.md` | - |

### 1.8 Test plans, layout, housekeeping

| Id | Source | Decision | Written in | Must follow |
|---|---|---|---|---|
| S-62 | D-12; data products | Test plans and traceability name the 21 products of `data-products/` | test plans data-products, agent-*; traceability | - |
| S-63 | D-12; data products; review | DPR-10: a row derived from two mandates is not planted in the demo data. Rows with two walls are fixtures of the tests that need them: LIB-16, DBR-11, ING-07, BLD-05. The "restricted issuer and its note" is the deal event `DEAL-<R>-0001` with its marker headline; the "private quote" is the walled series `MARK-PRT-<R>-M001`; the "awkward ticks" are the planted bad tick. Reason for not planting: a two-mandate row needs a product no agent reads | test plans README, data-products, ingest, agent-risk (ARK-07) | CHK (case text) |
| S-64 | D-12; data products | DPR-18 and ING-13: this build has no dated identifier crosswalk and no reused identifier. Entities are resolved by platform id; the invented ISIN and LEI values are properties. The cases are changed to that. Reason for not planting: a crosswalk needs a new table, a new resolution mode and a second key in every reference | test plans data-products, ingest; traceability | other: design (section 7) |
| S-65 | D-12; ontology | OLG-06: no "reference only" mark. OLG-10: Employee is marked as describing a person and is not loaded. OLG-11: one list of refused code forms per scheme | test plan ontology | ONT (`TESTPLAN.md`) |
| S-66 | D-12; all | "How to run": today the L1 checks of the ontology, the data products and the agent folders run with `docker build -f tests/semantics/Dockerfile --target test .`. The other lines work when their branches exist | test plans ontology, data-products, agent-* | ONT, DP, AG (`TESTPLAN.md` files) |
| S-67 | agents | The layout lists a Dockerfile per agent and `agents/_runtime/`. They belong to the agent runtime branch; the layout check lets them be | - | - |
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
| 1 | `E`, `S`, `G` | `XA`, `XB`, `XC` | `EST-XA`, `EST-XB`, `EST-XC` | `Stand-in Pillar XA`, `Stand-in Pillar XB`, `Stand-in Pillar XC` |
| 2 | `E1`, `E2`, `E3` | `XA1`, `XA2`, `XA3` | `EST-XA1`, `EST-XA2`, `EST-XA3` | `Stand-in Topic XA1`, `Stand-in Topic XA2`, `Stand-in Topic XA3` |
| 2 | `S1`, `S2`, `S3` | `XB1`, `XB2`, `XB3` | `EST-XB1`, `EST-XB2`, `EST-XB3` | `Stand-in Topic XB1`, `Stand-in Topic XB2`, `Stand-in Topic XB3` |
| 2 | `G1`, `G2`, `G3` | `XC1`, `XC2`, `XC3` | `EST-XC1`, `EST-XC2`, `EST-XC3` | `Stand-in Topic XC1`, `Stand-in Topic XC2`, `Stand-in Topic XC3` |

A node keeps its meaning: `E1` becomes `XA1`, and so on. The definitions stay; only the pillar
name inside a topic's definition follows ("inside Stand-in Pillar XA").

Shape pattern of `EsgTopic.code`: `^X[A-C][1-9]?$`.

The letters are not the initials of "environment", "social" and "governance" on purpose. Codes
made of such initials and a number are the codes of public sustainability reporting standards.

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
| | `FAC-CARRY` | `0.03` | `0.02` | `0.01` |
| | `FAC-TERM` | `-0.02` | `-0.02` | `0.00` |
| `PRT-<R>-M002` | `FAC-LOWVOL` | `0.21` | `0.11` | `0.10` |
| | `FAC-VALUE` | `-0.12` | `-0.05` | `-0.07` |
| | `FAC-MOMENTUM` | `0.27` | `0.33` | `-0.06` |
| | `FAC-QUALITY` | `0.33` | `0.28` | `0.05` |
| | `FAC-CARRY` | `0.15` | `0.19` | `-0.04` |
| | `FAC-GROWTH` | `-0.08` | `-0.11` | `0.03` |
| | `FAC-SIZE` | `0.05` | `0.07` | `-0.02` |
| | `FAC-TERM` | `0.01` | `0.00` | `0.01` |

### 2.4 The template `stewardship_engagements` (S-49, S-80)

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

In `stewardship_engagements.yaml`:

- two columns are added after `issuer_name`: `{ name: topic, var: topic, type: entity }` and
  `{ name: topic_name, var: topic_name, type: string }`;
- the column `engagement_status` becomes
  `{ name: engagement_status, var: engagement_status, type: enum, values: [open, closed] }`:
  its variable is bound from the parameter `status`, which is an `enum` (`column_type`).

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

Example lines:

```json
{"topic_id":"EST-XC","code":"XC","name":"Stand-in Pillar XC","hierarchy_level":1,"valid_from":"2025-01-01"}
{"topic_id":"EST-XC2","code":"XC2","name":"Stand-in Topic XC2","hierarchy_level":2,"valid_from":"2025-01-01"}
{"topic_id":"EST-XC2","parent_topic_id":"EST-XC","valid_from":"2025-01-01"}
{"engagement_id":"ENG-EU-0001","issuer_id":"ISS-GL-0042","topic_id":"EST-XC2","summary":"Dialogue with Halcyon Robotics AG on executive pay.","engagement_status":"open","engagement_date":"2026-03-30","valid_from":"2026-03-30"}
```

The files are written in this order: `esg_topics`, `esg_topic_hierarchy`, `engagements`.

The subject at the end of a summary ("Dialogue with <issuer name> on <subject>.") decides the
topic. The eight subjects are the ones the generator has today:

| Subject | `topic_id` |
|---|---|
| emissions reporting | `EST-XA1` |
| water use | `EST-XA2` |
| workplace safety | `EST-XB1` |
| labour standards at suppliers | `EST-XB2` |
| data privacy | `EST-XB3` |
| board independence | `EST-XC1` |
| executive pay | `EST-XC2` |
| lobbying disclosure | `EST-XC3` |

### 2.7 The product `derived.factor_exposures` (S-07)

One landing file, `exposures.jsonl`, 32 lines per cell. The primary key is (`exposure_id`,
`valid_from`). Two new columns, both `logicalType: number`, `required: false`:
`previous_exposure_value` and `weekly_change`. Example lines:

```json
{"exposure_id":"FEX-PRT-EU-M001-FAC-VALUE","mandate_id":"M-EU-001","portfolio_id":"PRT-EU-M001","factor_id":"FAC-VALUE","exposure_value":"0.37","previous_exposure_value":null,"weekly_change":null,"valid_from":"2026-12-11","computed_at":"2026-12-11T06:00:00Z"}
{"exposure_id":"FEX-PRT-EU-M001-FAC-VALUE","mandate_id":"M-EU-001","portfolio_id":"PRT-EU-M001","factor_id":"FAC-VALUE","exposure_value":"0.42","previous_exposure_value":"0.37","weekly_change":"0.05","valid_from":"2026-12-18","computed_at":"2026-12-18T06:00:00Z"}
```

The 16 lines of 11 December come first, then the 16 lines of 18 December. The values of both
dates: `demo-world.md`, 7.3, and section 2.3 above.

### 2.8 Risk factors (S-72)

| Old code | New code | New id | New label | New definition |
|---|---|---|---|---|
| `YIELD` | `CARRY` | `FAC-CARRY` | `Stand-in Carry Factor` | "The invented factor for income earned by holding: instruments that pay more while they are held than others." |
| `LIQUIDITY` | `TERM` | `FAC-TERM` | `Stand-in Term Factor` | "The invented factor for time to repayment: instruments that pay back late against those that pay back soon." |

The other six factors stay: `VALUE`, `MOMENTUM`, `SIZE`, `QUALITY`, `LOWVOL`, `GROWTH`. The
order of the eight stays, with `CARRY` seventh and `TERM` eighth. Ids that follow:
`FACRET-FAC-CARRY` and `FACRET-FAC-TERM` (series), `FEX-<portfolio>-FAC-CARRY` and
`FEX-<portfolio>-FAC-TERM` (exposures). Every number that belonged to `YIELD` now belongs to
`CARRY`, and every number of `LIQUIDITY` to `TERM`.

---

## 3. Work list A: the ontology must change

Folder `ontology/`, and the ontology part of the checker `tests/semantics/`. The steps have the
ids `A-1` to `A-14`. No class, relation or attribute is added or removed. The version stays
`1.0.0`.

Order of the three lists: A first. B and C start from a tree that holds A, because their tests
read the ontology (the new properties, the new codes). B and C change different files.
`tests/semantics/denylist.yaml` and `tests/semantics/README.md` are changed in list A only.

- **A-1.** `ontology/ifp.ttl`: declare two marks as `owl:AnnotationProperty`, in the form of
  the marks beside them (`rdfs:label`, `skos:definition`): `ifp:scale` (label "scale";
  definition "The fixed number of decimals of a decimal property or attribute.") and
  `ifp:idPrefix` (label "id prefix"; definition "The text put before a concept's notation to
  make the id of its entity.").
- **A-2.** `ifp:scale` on every decimal property (a whole number after the mark):
  `ifp:quantity` 0, `ifp:limitPct` 0, `ifp:totalScore` 0, `ifp:environmentScore` 0,
  `ifp:socialScore` 0, `ifp:governanceScore` 0, `ifp:weightPct` 1, `ifp:navAmount` 2,
  `ifp:indicativeValue` 2, `ifp:exposureValue` 2. Inside the two attribute declarations:
  `revenueSharePct` gets `ifp:scale 1`, `sensitivityBeta` gets `ifp:scale 2`.
- **A-3.** `ontology/risk/classes.ttl`:
  - two new value properties, in the form of `ifp:exposureValue` (range `xsd:decimal`,
    `ifp:scale 2`, `ifp:domain "risk"`, `ifp:coreGraph "risk_factor_exposure"`):
    `ifp:previousExposureValue`, label "previous exposure value", definition "The size of the
    same factor exposure one week earlier. Empty when no earlier value exists."; and
    `ifp:weeklyChange`, label "weekly change", alternative label "change over the week",
    definition "The exposure value minus the exposure value one week earlier. Empty when no
    earlier value exists.";
  - the definition of `ifp:exposureValue` becomes "The size of a factor exposure, a unit-free
    number of the stand-in factor model. A positive number means the portfolio moves with the
    factor, a negative number against it. Zero means no exposure." (S-08).
- **A-4.** `ontology/risk/shapes.ttl`, `ifp:FactorExposureShape`: two more properties, both
  `sh:datatype xsd:decimal ; sh:maxCount 1` and no `sh:minCount`:
  `ifp:previousExposureValue` with `sh:minInclusive -10 ; sh:maxInclusive 10`, and
  `ifp:weeklyChange` with `sh:minInclusive -20 ; sh:maxInclusive 20`.
- **A-5.** `ontology/taxonomies/sector-standin.ttl`: for all 40 concepts change the short name
  and the `skos:notation` to the new code of section 2.1 (`tax:sector-standin\/A1a`,
  `skos:notation "A1a"`), and every `skos:broader` to the new name. Labels, definitions and
  levels stay. Add `ifp:idPrefix "SEC-"` to the scheme. Rewrite the comment at the top: the
  codes are letters of our own; a code is the key in the label; nothing says "the same form as
  a licensed scheme" any more.
- **A-6.** `ontology/sectors/shapes.ttl`: the pattern of `ifp:code` becomes
  `^[A-Z]([1-9][a-z]?)?$` (today `^[0-9]{2}([0-9]{2}){0,2}$`).
- **A-7.** `ontology/taxonomies/esg-standin.ttl`: for all 12 concepts change the short name,
  the notation and the label as in section 2.2 (`tax:esg-standin\/XA1`, `skos:notation "XA1"`,
  `skos:prefLabel "Stand-in Topic XA1"`); in every topic definition "inside Stand-in Pillar
  E / S / G" becomes "inside Stand-in Pillar XA / XB / XC"; every `skos:broader` follows; the
  three comment lines `# --- Pillar E ---` follow. The rest of each definition stays. Add
  `ifp:idPrefix "EST-"`. Rewrite the comment at the top: the entity of a node is
  `id:esg_topic/EST-<code>`; the product `internal.engagements` loads the nodes; the letters
  are not initials on purpose.
- **A-8.** `ontology/esg/shapes.ttl`, `ifp:EsgTopicShape`: the pattern of `ifp:code` becomes
  `^X[A-C][1-9]?$` (today `^[ESG][1-9]?$`).
- **A-9.** `ontology/taxonomies/riskfactor-standin.ttl`: the two renames of section 2.8: short
  names `tax:riskfactor-standin\/CARRY` and `tax:riskfactor-standin\/TERM`, `skos:notation
  "CARRY"` and `"TERM"`, the two labels, the two definitions. Add `ifp:idPrefix "FAC-"`.
  `ifp:standInFor "Barra"` stays. In the comment at the top, the sentence "The factor ideas are
  common textbook ones; no name, code, definition or number of a licensed model appears here."
  becomes "The eight factors are a list of our own: taken together, their names are the list of
  no licensed model. No name, code or definition of a licensed model appears here."
- **A-10.** `ontology/taxonomies/regulation-standin.ttl`: add `ifp:idPrefix "REG-"`.
  `ontology/taxonomies/macro-standin.ttl`: add `ifp:idPrefix "MAC-"`. Codes, labels and
  `ifp:standInFor` of these two stay.
- **A-11.** `ontology/README.md`:
  - section 2 (line with `tax:sector-standin\/101010`): the example becomes
    `tax:sector-standin\/A1a`;
  - section 5: the first paragraph no longer says the sector code has the form of a licensed
    scheme; the table column "Entity id of a concept" has `EST-<code>` for the ESG scheme; the
    label examples become `Stand-in Pillar XA`, `Stand-in Topic XA1`; the rule "A sector code is
    two, four or six digits" becomes "A sector code is a letter, then a digit, then a small
    letter: `A`, `A1`, `A1a`"; the list of what every scheme carries gets `ifp:idPrefix`; the
    eight risk factor codes are named with `CARRY` and `TERM`; the ESG topics are loaded by
    `internal.engagements`;
  - the new marks `ifp:scale` and `ifp:idPrefix`, and the two new properties, where the file
    lists marks and properties and their counts;
  - section 10: "Sector codes" is closed by S-01; "The deny list" by S-06 (kept: a guard, not
    a copy); "The unit of a factor exposure" by S-08; "Five close FIBO matches" stays open for
    the owner (S-86); "No data product feeds `Employee` or `EsgTopic`" becomes "No data product
    feeds `Employee`; `ledBy` has no rows. They are not loaded in the demo." (S-49); the points
    for later branches about `ifp.ttl` and the glossary are closed by S-36 and S-39. Each
    closed point names its id and this file.
- **A-12.** `ontology/TESTPLAN.md`: follow `docs/test-plans/ontology.md` (OLG-06, OLG-10,
  OLG-11, how to run); the line about OLG-12 "checked by the data-products branch" names the
  test that exists (`test_sector_membership_is_dated_and_never_overlaps`); the "last run"
  numbers are the ones of the run after these steps.
- **A-13.** `tests/semantics/denylist.yaml` and the ontology tests that read it:
  - a new key `scheme_code_rules`: per scheme a list of `{ name, regex }`. A test applies the
    list to every `skos:notation` of the scheme (and lists B and C apply it to the `code` of
    the rows and to the ids, without their prefix, that they write). The rules:
    `sector-standin`: `^[0-9]+$` (digits only, the code form of licensed sector schemes);
    `esg-standin`: `^[ESG][0-9]*$`, `^(EC|EN|LA|HR|SO|PR)[0-9]+$` and `^[A-Z]{2}-[A-Z]{2}`
    (the code forms of public sustainability reporting standards and of the framework named in
    `ifp:standInFor`); `riskfactor-standin`: `^(YIELD|LIQUIDITY)$` (they complete the list of
    a licensed factor classification);
  - the test that lists the keys of the deny list
    (`test_olg11_category_names_are_held_as_hashes_only`) gets the new key;
  - the top comment: the sentence "Whether a list of this kind may be kept at all is the
    owner's call (ontology/README.md, "Open points")." becomes "It was decided to keep this
    list: it is a guard, not a copy of a scheme (docs/contracts/CHANGES-AFTER-SEMANTICS.md,
    S-06)." `tests/semantics/README.md` says the same in one sentence;
  - `forbidden_structures` stays as it is (S-73).
- **A-14.** Ontology tests and fixtures (`tests/semantics/test_ontology_*.py`,
  `tests/semantics/fixtures/ontology/`):
  - the new sector ids and codes in `good/sectors.ttl`, `good/instruments.ttl`,
    `good/clients.ttl`, `bad/sectors.ttl`, `membership.yaml`, `glossary_terms.yaml` and
    `demo_world_terms.yaml`, wherever a digit sector code stands;
  - `demo_world_terms.yaml`: `FAC-YIELD` and `FAC-LIQUIDITY` (two lines) become `FAC-CARRY`
    and `FAC-TERM`; the terms `previousExposureValue` and `weeklyChange` are added where the
    file lists the terms the demo world needs;
  - new tests: every decimal property and decimal attribute has `ifp:scale`, with the values
    of A-2; every scheme has `ifp:idPrefix`, with the values of S-03; attribute names are
    unique and differ from every property name; the ESG codes match `^X[A-C][1-9]?$`; the
    eight risk factor codes are exactly `VALUE`, `MOMENTUM`, `SIZE`, `QUALITY`, `LOWVOL`,
    `GROWTH`, `CARRY`, `TERM`;
  - the sample text "code 101010" in `test_ontology_taxonomies.py` must now be found by the
    rule of A-13 when it stands as a sector code; the test of the per-level label form uses
    the new ESG labels.
  - Run: `docker build -f tests/semantics/Dockerfile --target test .`. The data-product and
    agent tests that compare with the ontology fail until lists B and C are done.

---

## 4. Work list B: the data products must change

Folder `data-products/`, and the data-product part of the checker. The steps have the ids `B-1`
to `B-18`. The seed (20261221), the demo date (2026-12-18) and every planted value not named
here stay.

- **B-1.** `_lib/seedlib/standin.py`:
  - `_sector_nodes()` gives the codes of section 2.1 (level 1 a letter `A` to `D`, level 2 the
    letter and a digit 1 to 3, level 3 that and a small letter `a` or `b`); `sector_id` gives
    `SEC-<code>`; labels, levels and parents stay;
  - `RISK_FACTORS`: the last two entries become `("CARRY", "Stand-in Carry Factor")` and
    `("TERM", "Stand-in Term Factor")`;
  - new: `ESG_TOPICS`, the 12 nodes of section 2.2 (code, label, level, parent code), and a
    function `topic_id(code)` that gives `EST-<code>`.
- **B-2.** `_lib/seedlib/planted.py`:
  - `ISSUERS`: the value of `"sector"` becomes the new code: `"101010"` to `"A1a"`
    (`ISS-GL-0001`, `-0002`, `-0005`), `"201010"` to `"B1a"` (`ISS-GL-0003`), `"201020"` to
    `"B1b"` (`ISS-GL-0006`, `ISS-GL-0042`);
  - `MANDATES`: `"excluded_sector": "SEC-302020"` becomes `"SEC-C2b"` (mandate 1, both cells),
    `"SEC-201010"` becomes `"SEC-B1a"` (mandate 2, both cells). The texts stay: "No
    investments in Stand-in Industry C2b" and "No investments in Stand-in Industry B1a";
  - `EXPOSURES`: `YIELD` becomes `CARRY`, `LIQUIDITY` becomes `TERM`; each exposure gets its
    value of 11 December beside the value of 18 December (both tables of `demo-world.md`,
    7.3);
  - `ESG_FUTURE_DATE = "2099-12-31"` (today `"2027-06-30"`);
  - new planted values: the engagement of B-6, the sensitivity of B-7, the quantities of B-10.
- **B-3.** `reference.sector_classification`: `sector_nodes.jsonl` has `sector_id` `SEC-A` ...
  and `code` `A` ...; the other two files use the new ids. Line counts stay 40, 36, 65.
- **B-4.** `reference.risk_factors`: two rows change: `FAC-CARRY`, code `CARRY`, name
  "Stand-in Carry Factor"; `FAC-TERM`, code `TERM`, name "Stand-in Term Factor".
  `market.factor_returns`: the series follow (`FACRET-FAC-CARRY`, `FACRET-FAC-TERM`). The row
  counts stay 8 and 240.
- **B-5.** `derived.factor_exposures`: section 2.7. 32 lines per cell: the 16 lines of
  `2026-12-11` (`computed_at` `2026-12-11T06:00:00Z`, the two new columns null), then the 16
  lines of `2026-12-18` (`computed_at` `2026-12-18T06:00:00Z`, `previous_exposure_value` = the
  value of 11 December, `weekly_change` = value of 18 December minus value of 11 December, two
  decimals). `contract.odcs.yaml`: the two new columns; `valid_from` becomes the second part
  of the primary key (`primaryKey: true, primaryKeyPosition: 2`); the description of the
  object becomes "One row per portfolio, risk factor and date." `mapping.yaml`: the entity
  gets `previousExposureValue: previous_exposure_value` and `weeklyChange: weekly_change`.
- **B-6.** `internal.engagements`: section 2.6. `generator.py` writes the three files in the
  order given. The planted engagement `ENG-<R>-0001`: issuer `ISS-GL-0042`, status `open`,
  `engagement_date` and `valid_from` `2026-03-30`, summary "Dialogue with Halcyon Robotics AG
  on executive pay.", `topic_id` `EST-XC2`. The other five (`ENG-<R>-0002` to `-0006`) keep
  generated issuers that are not planted entities; each summary keeps the form "Dialogue with
  <issuer name> on <subject>." and its `topic_id` follows the subject by the table of section
  2.6. `valid_from` of every topic row and hierarchy link is `2025-01-01`.
  `contract.odcs.yaml` gets the two new objects and the column `topic_id`; `mapping.yaml` the
  two new objects and the relation `ifp:concernsTopic`.
- **B-7.** `alternative.macro_linkages`: `ISS-GL-0001` has exactly one sensitivity: indicator
  `MAC-0005` (Stand-in Energy Price Index), `sensitivity_beta` `"0.75"`. The file keeps 60
  sensitivities and 68 record rows.
- **B-8.** `alternative.supply_chain`: `ISS-GL-0002` and `ISS-GL-0005` each have exactly one
  peer link, back to `ISS-GL-0001`. The generator appears to give that already; a test proves
  it. Change the generator only if the test fails.
- **B-9.** `reference.officers`: 60 chief executive roles and 30 board seats, as
  `demo-world.md`, 7.1, says: `PER-GL-0001` leads `ISS-GL-0001`; `PER-GL-0002` chairs
  `ISS-GL-0001` and leads `ISS-GL-0060`; one generated person (`PER-GL-0003` to
  `PER-GL-0060`) leads each of `ISS-GL-0002` to `ISS-GL-0059`; 29 of the generated persons
  hold one board seat at a second issuer; a person has at most one role at one issuer;
  `ISS-GL-0001` has no other officer. 60 persons, 90 roles, 150 record rows.
- **B-10.** `internal.holdings`: every quantity of a mandate holding follows the rule of
  `demo-world.md`, 7.3: quantity = `weight_pct` / 100 x NAV / value of one unit, half up, at
  least 1; value of one unit = the close of `2026-12-18` converted with the table there (EUR
  1, CHF 1.06, GBP 1.17, SEK 0.088, JPY 0.0061, 1 EUR = 1.14 USD), for a USD portfolio
  multiplied by 1.14; one unit of a bond is 100 of face value in the bond's currency. Compute
  with `decimal.Decimal`, not with floats, and round once at the end. Planted: `INS-GL-0001`
  quantity `457`, weight `3.1`; `INS-GL-0042` quantity `182`, weight `2.4`, in both cells.
  `PRT-<R>-M001` holds `INS-GL-0042`, and exactly one instrument of the issuer `ISS-GL-0042`
  exists. The weights of a portfolio add up to between `30.0` and `65.0`; the band counts stay
  (3 and 17; 6 and 14).
- **B-11.** `reference.fund_holdings`: 62 lines (60 holdings; the restated one has three
  versions), so 186 record rows. The latest weights of each global fund add up to `100.0`.
- **B-12.** `alternative.esg_scores`: the three planted future rows get `assessed_on` and
  `valid_from` `2099-12-31` (through `planted.ESG_FUTURE_DATE`); their `published_at` stays
  `2026-12-10T09:00:00Z`. Nothing else changes.
- **B-13.** Every `product.yaml` gets `row_budget`, after `ingest:`. The numbers:
  `reference.issuers` 60, `reference.security_master` 274, `reference.sector_classification`
  141, `reference.funds` 38, `reference.fund_holdings` 186, `reference.officers` 150,
  `reference.risk_factors` 8, `reference.regional_funds` 15, `market.eod_prices` 2700,
  `market.factor_returns` 240, `market.macro_series` 96, `market.ticks` `null`,
  `alternative.esg_scores` 120, `alternative.supply_chain` 220, `alternative.macro_linkages`
  68, `internal.clients` 6, `internal.mandates` 22, `internal.holdings` 120,
  `internal.engagements` 39, `internal.deal_events` 4, `derived.factor_exposures` 96.
  `_lib/seedlib/budget.py`: `RECORD_ROWS` takes these numbers (three change:
  `reference.fund_holdings` 190 to 186, `internal.engagements` 12 to 39,
  `derived.factor_exposures` 48 to 96), or a test proves they are equal; `LINES` follow:
  `holdings.jsonl` of `reference.fund_holdings` 63 to 62; `internal.engagements`:
  `esg_topics.jsonl` 12, `esg_topic_hierarchy.jsonl` 9, `engagements.jsonl` 6;
  `exposures.jsonl` 16 to 32.
- **B-14.** `mapping.yaml`: add `resolve: must_exist` to the `from` end of the seven relations
  whose `from` entity the same line does not write: `alternative.macro_linkages`
  `sensitivities` (Issuer), `alternative.supply_chain` `supplier_links` (Issuer) and
  `peer_links` (Issuer), `internal.mandates` `restriction_sectors` (MandateRestriction),
  `reference.officers` `roles` (Person), `reference.sector_classification` `sector_hierarchy`
  (SectorNode) and `issuer_sectors` (Issuer).
- **B-15.** Free text: a generated text (a name, headline, summary, objective, restriction
  text) names an issuer or an instrument only if its row is that entity or has a relation to
  it. The word `Halcyon` occurs only in rows of `ISS-GL-0042`, `INS-GL-0042` and
  `ENG-<R>-0001`.
- **B-16.** Decimals: the landing files already have the forms of `generated-layout.md`, 2.4.
  The new columns follow them (two decimals, as strings). `quantity` may stay a JSON number.
- **B-17.** `data-products/README.md`: the sector id on the line with `SEC-101010` becomes
  `SEC-A1a`; the row budgets, the new objects and the two factor names; in section 8 the
  points this file closes name their ids (S-49, S-50 to S-53, S-56). `data-products/TESTPLAN.md`
  follows `docs/test-plans/data-products.md` (the 21 products, DPR-10, DPR-18, how to run).
- **B-18.** Data-product tests (`tests/semantics/test_dataproducts_*.py`, `dplib.py`) and
  `tests/semantics/fixtures/data-products/demo_world.yaml`:
  - the new sector ids; the test of the sector code lengths becomes a test of the pattern of
    section 2.1; `FAC-CARRY` and `FAC-TERM` in place of the two old ids (three lines of the
    fixture); `2099-12-31` in place of `2027-06-30` (fixture and
    `test_dataproducts_generators.py`);
  - `row_budget` of every product equals the record rows the generator writes;
  - every exposure has its two versions, and the change equals the difference;
  - the engagement objects, the topic of every engagement by the table of section 2.6, the
    planted engagement;
  - the officers (B-9), the peer links (B-8), the one sensitivity of `ISS-GL-0001` (B-7);
  - the quantity rule for every mandate holding, computed a second time in the test with
    exact decimals;
  - the free-text rule of B-15;
  - `seedlib/standin.py` equals the ontology's schemes (codes, ids, labels, levels, parents)
    for all five schemes, the ESG scheme included;
  - the `code` of every row that loads a scheme passes the `scheme_code_rules` of the deny
    list (A-13);
  - the stand-in for ingestion in `dplib.py` resolves the `from` end (B-14).
  - Run: `docker build -f tests/semantics/Dockerfile --target test .`.

---

## 5. Work list C: the agents and systems must change

Folder `agents/`, and the agent part of the checker. The steps have the ids `C-1` to `C-17`.
`systems/sample-dashboard/` needs no change: it uses two Ops operations that do not change.

- **C-1.** Risk: add the template of section 2.3 (two files). `contract.yaml`: `operations`
  becomes `[factor_exposure_changes, fund_holding_weight, holding_totals,
  portfolio_factor_exposures, portfolio_overview]`.
- **C-2.** Risk, `templates/holding_totals.rq` and `.yaml`: the query and the result part of
  `generated-layout.md`, 4.4. The query, without a sub-query:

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

  In the `.yaml`: `result.subject` is `{ label: "Weight band {weight_band}" }` (no `var`, no
  `class`); the first column is
  `{ name: weight_band, var: weight_band, type: enum, values: [large, other] }`; the line
  `provenance_of` is removed; the statement, the two count columns, `limit: 10`,
  `parameters: []` and `aggregate: true` stay. The expected values of `risk-x1` and
  `risk-x1-m002` stay.
- **C-3.** Risk, `templates/fund_holding_weight.rq`: add the last line `ORDER BY ?holding`. It
  is the only template without an `ORDER BY`.
- **C-4.** Risk, `questions.yaml`:
  - `risk-slice`: `operation: factor_exposure_changes`, `parameters: { portfolio:
    "PRT-{CELL}-M001" }`, eight facts with the values `factor`, `exposure_value`,
    `previous_value`, `weekly_change` of section 2.3 (for example `{ factor: FAC-MOMENTUM,
    exposure_value: "-0.31", previous_value: "-0.19", weekly_change: "-0.12" }`),
    `fact_count: 8`. The comment that says the change cannot be computed is removed;
  - a new entry `risk-slice-m002`: the question "Which factor exposures moved most this week
    in mandate M-{CELL}-002?", `scopes: [m002]`, `use: [publish_test, routing]`, portfolio
    `PRT-{CELL}-M002`, the eight facts of the second portfolio, `fact_count: 8`,
    `must_not_contain` as `risk-q1-m002`;
  - `risk-q1-m002`: `FAC-YIELD` becomes `FAC-CARRY`, `FAC-LIQUIDITY` becomes `FAC-TERM` (the
    values `0.15` and `0.01` stay);
  - `risk-q2`: add `provenance: { data_product: reference.fund_holdings, valid_from:
    "2026-09-30" }` to its fact. The header comment "what this file cannot say" loses that
    line;
  - the renames of section 2.5.
- **C-5.** Risk, `projection.yaml`: add the chunk profile `holding_summary` of
  `generated-layout.md`, 4.3 (subject `ifp:Holding`, text "{heldIn.name} holds
  {holdsInstrument.name}: weight {weightPct} percent, quantity {quantity}.", `refs:
  [["ifp:holdsInstrument", "ifp:issuedBy"]]`). The profile `instrument_profile` gets `refs:
  [["ifp:issuedBy"]]`. The comment about "by its subject only" is rewritten: a chunk is
  removed when any entity it references is restricted.
- **C-6.** Risk, `instructions.md`, `README.md`, `TESTPLAN.md`: "what moved this week" is
  answered with `factor_exposure_changes`; `portfolio_factor_exposures` gives the current
  sizes. `instructions.md` stays at or below 2,500 characters (today 2,175) and names no
  planted value.
- **C-7.** Research, `questions.yaml`: `research-q7` gets `use: [publish_test, routing]`, the
  fact `{ indicator: MAC-0005, indicator_name: "Stand-in Energy Price Index",
  sensitivity_beta: "0.75" }` and `fact_count: 1`; the sector id `SEC-101010` becomes
  `SEC-A1a`; the renames of section 2.5.
- **C-8.** Research, `projection.yaml`: `instrument_profile` gets `refs: [["ifp:issuedBy"]]`;
  `deal_note` gets `refs: [["ifp:targets"]]`; the comment as in C-5.
- **C-9.** Client, `contract.yaml`: `terms.classes` gets `ifp:EsgTopic`, `terms.relations`
  gets `ifp:concernsTopic`. `projection.yaml`: node `ifp:EsgTopic`; edge `ifp:concernsTopic`
  with the constant weight `"1.0"`; `engagement_note` gets `refs: [["ifp:engagesWith"]]`; the
  comment as in C-5. Template `stewardship_engagements`: section 2.4, both files (the two
  topic columns, and `engagement_status` as an `enum` with `values: [open, closed]`).
- **C-10.** Client, `questions.yaml`: `client-q5` gets `use: [publish_test, routing,
  suggestion]` and the fact `{ engagement: "ENG-{CELL}-0001", issuer: ISS-GL-0042,
  engagement_status: open, engagement_date: "2026-03-30", topic: EST-XC2, topic_name:
  "Stand-in Topic XC2" }`, without `fact_count`; the sector ids `SEC-302020` and `SEC-201010`
  become `SEC-C2b` and `SEC-B1a`; the restriction texts are "No investments in Stand-in
  Industry C2b" and "No investments in Stand-in Industry B1a"; the renames of section 2.5.
  `client-q3` may keep the full objective text as its expected value.
- **C-11.** Trading, `questions.yaml`: the planted quantities change in three places:
  `"12500"` becomes `"457"` (`INS-GL-0001`, twice) and `"8000"` becomes `"182"`
  (`INS-GL-0042`). `projection.yaml`: `instrument_profile` gets `refs: [["ifp:issuedBy"]]`;
  the comment as in C-5.
- **C-12.** Ops, `questions.yaml`: the renames of section 2.5.
- **C-13.** Every `questions.yaml`: the header comment says `cells` is a key of the format
  (`generated-layout.md`, 4.5), not "an addition of this branch"; decimals are written in the
  form of `generated-layout.md`, 2.4. No id has a cell suffix; two entries share an id only
  when their `cells` do not overlap.
- **C-14.** Every template is read once against the rules of S-80 (`generated-layout.md`,
  4.4). A scan of the 25 templates of today found two breaks, C-3 and the column of C-9; the
  scan read the parameters, the subject and the `ORDER BY`, not every column type.
- **C-15.** `agents/README.md`: the table row of `risk` lists the five operations; the section
  "The slice" says the question is answered by `factor_exposure_changes`; the list of chunk
  profiles; the open points this file closes name their ids (1: S-09, 2: S-15 and S-79, 3:
  S-07, 4: S-17 and S-77, 5: S-16, 6: S-19, 7: S-22, 8: S-23, 9: S-28, 10: S-25, 11: S-26,
  12: S-27, 13: S-12, 14: S-11, 15: S-13, 16: S-58, 17: S-14, 18: S-59, 19: S-55). The
  `TESTPLAN.md` files of `agents/` and of each agent follow `docs/test-plans/agent-*.md` (how
  to run; the slice; ARK-07).
- **C-16.** Agent tests (`tests/semantics/test_agents_*.py`, `agentlib.py`, `sampleworld.py`)
  and `tests/semantics/fixtures/agents/` (`demo_world.yaml`, `sample_world.yaml`,
  `bad_cases.yaml`):
  - the new sector ids; `FAC-CARRY` and `FAC-TERM` in place of the two old ids
    (`demo_world.yaml`, `sample_world.yaml`, `test_agents_answers.py`); the quantities `457`
    and `182` in place of `12500` and `8000`; `MAC-0005` with `0.75` for `research-q7`;
    `EST-XC2` for `client-q5`; the two versions of every exposure in the sample world, with
    the change;
  - the rule `chunk_names_restrictable` is replaced: a placeholder that reads an Issuer or an
    Instrument is allowed; a chunk whose subject is a Holding needs a `refs` path to its
    instrument and on to the issuer; an Instrument chunk needs `refs` to its issuer; an
    Engagement or DealEvent chunk needs `refs` to the issuer its text names; a `refs` path
    uses edges of the projection and starts at the subject (`chunk_rule`); the placeholder
    form `{^relation.property}` is accepted. The old bad cases of a holding chunk become good
    cases with `refs` and bad cases without;
  - the sample world removes a chunk when any entity of its `refs` is restricted (case P5),
    path steps and name net included;
  - the keys `cells`, `contains`, `provenance`; `provenance` on a total is refused;
  - the aggregate rule: no entity, no `provenance_of`, a subject with a label only, only
    `integer`, `decimal`, `boolean` and `enum` columns, `values` on an `enum` column, the
    `SELECT` returns exactly the column variables;
  - `column_type` also covers a column bound from a typed blank (C-9); an `ORDER BY` is
    required on every `SELECT` template (C-3);
  - the comparison rules of `generated-layout.md`, 4.5 (an entity by id, a decimal as a
    number, a `dateTime` as a moment);
  - `planted_value` knows the new planted values (`457`, `182`, the exposure values of both
    dates) and no longer the old ones.
  - Run: `docker build -f tests/semantics/Dockerfile --target test .`.
- **C-17.** `systems/`: no change. `tests/semantics/test_systems_files.py` stays.
- **C-18.** Ops, `questions.yaml` (S-91): the texts of `ops-q2` and `ops-q4-regional` name
  the regional fund by its id: "Which regulation governs fund FND-{CELL}-0001?" and "What is
  the registration number of fund FND-{CELL}-0001?". Parameters and expected values stay.
- **C-19.** Client, `projection.yaml`: `restriction_text` gets `refs:
  [["ifp:excludesSector"]]`. The wording of a restriction names the sector node it excludes
  without a placeholder (S-15).
- **C-20.** Checker (S-91): `agentlib.routing_form` and `routing_form_findings`; the names of
  the regional funds in `planted.names`; the group `routing` in `bad_cases.yaml`; the path of
  a `MandateRestriction` chunk in `chunk_refs`; the files of a system are searched for planted
  values; the second half of DPR-17 is a check and no longer a skip.

What stays as it is, in all three lists:

- every class, relation and attribute name of the ontology;
- every operation name except the new `factor_exposure_changes`;
- every planted marker, name, id and value that sections 2 to 5 do not name.

---

## 6. What later branches build from

| Branch | Reads |
|---|---|
| compiler (08) | layout 2.2 to 2.5 (marks, attributes, scale, id prefix), 3.2 to 3.4 (mapping keys, `row_budget`), 4.2 to 4.6 (`terms.properties`, weights, chains, series kinds, chunk text and `refs`, template rules, aggregate rules, question keys, the two compiled question forms, instructions), 5 (nine caps), 7.1, 7.3 to 7.12, 8 (codes `forbidden_sparql`, `parameter_mismatch`, `subject_class`, `column_type`, `aggregate_rule`, `stream_source_in_plan`, `missing_scale`, `attribute_name_clash`, `chain_rule`, `chunk_rule`, `question_rule`, `instructions_rule`). It repeats the Ontop run of S-82 and switches on the two skipped checker tests (S-83) |
| shared library (`ifp_common`) | tokens 8.12: `decimals.fixed`, `questions.holds_here`, `questions.matches`; test plan shared-library LIB-24, LIB-25 |
| ingest | api/ingest A7 (load order with both ends), A9 (check kind `scale`: fewer decimals accepted, more rejected; either end resolved; null end; `not_future`), layout 3.6, 7.6, 7.7 |
| projection builder (16) | api/projection-builder section 2 (its image holds the test forms only), steps 1 to 4 (property columns, weights, chain depth, chunk text, `chunk_id`, `refs` with path steps and the name net) and section 7 (question tests from `generated/questions/<agent>.tests.json`, `cells`, comparison, provenance columns; expected values never logged), test rows 33 to 40; data-model 3.3 |
| query API (18) | api/query-api 4.2 (chunk rule), 6.1 (`values.refs`), 6.2 (decimal form with `fixed`, `dateTime` with `Z`), 9 and 9.1 (totals: shape, no free text, the run-time check, the check of a remote envelope), test rows 19, 36 to 40; tokens 4.4; layout 7.10 (quality exemption of a total) |
| ask service (21), agent runtime | api/ask-service 5.2 and routing; api/agent-runtime, guided mode: they hold the routing form `generated/questions/<agent>.json` only, with no expected value; entries of the other cell or scope are skipped (`holds_here`); entries with the same question text are one match. The routing form holds no value of a walled or resident record (S-91); `ops-q2` and `ops-q4-regional` now have one text for both cells, with `{CELL}` |
| catalog API | api/catalog-api 5.1, 5.9: `other_names`, kind `attribute`; data-model `cat.glossary_term` |
| oversight service | api/oversight-service: the list of Risk operations holds `factor_exposure_changes` |
| web app | api/web, Evidence tabs: a fact of a total has no class, no id and no record provenance; it is exempt from the quality mark (S-89) |
| cross-region broker | api/xregion-broker example; test plan xregion-broker: the test data is `holding_totals`, weight band `other` with 17 holdings passes, band `large` with 3 never leaves its cell |
| preflight | section 7, first row |

---

## 7. Needs a change in a file this branch may not edit

These files are edited by another branch. The change is small in each case.

| File | Change |
|---|---|
| `docs/contracts/api/jobs.md`, section 1 (`preflight`), and `docs/test-plans/job-preflight.md` | `preflight` also warns when the clock of the machine is before `2026-12-18T18:00:00Z`: "the demo data is valid only from this moment on; ingestion will reject rows". A warning, not a stop. There is no upper bound (S-56) |
| `docs/contracts/api/opa-policy.md`, the row `caps` | "the eight numbers" becomes "the nine numbers"; `policy/caps.yaml` gets `chain_depth_cap: 4` (S-27) |
| `docs/contracts/api/embedding.md`, the example request (the line with "quantity 12500") | the text is a chunk about a fund holding; its quantity is the one of `demo-world.md`, 7.2: "... weight 4.5 percent, quantity 104000." |
| `docs/design/design.md` (the row "Entity-resolution tooling") and `docs/design/left-out.md` (the same row) | "the dated ISIN / LEI / FIGI crosswalk" becomes "matching on platform ids; a dated identifier crosswalk is left out of this build" (S-64) |
| `docs/contracts/README.md` | name this file in the list of contract files |
| `docs/contracts/CHANGES-AFTER-REVIEW.md`, the row "Example and caps of `policy/data.json`" | "the caps are eight numbers" was true when it was written. Either leave the record as it is, or add "(nine since `chain_depth_cap`, S-27)" |

Looked at and found to need no change: `docs/contracts/api/ontop-supervisor.md` (its admission
checks do not look at prefix lines, S-24); the design documents on "the same structure" (S-73
now says the same); `docs/contracts/topology.md` and `topology.yaml` (they name no question
file).

---

## 8. Decided on judgement

These can be turned back without touching the rest.

- **ESG codes `XA`, `XB`, `XC` (S-02).** Chosen so that the letters are no initials. They were
  not searched against every real scheme. Turning it back means: section 2.2 with other
  letters and another shape pattern.
- **Two risk factors renamed (S-72).** The smallest change that makes the list of eight differ
  from the licensed list. Two other ways: invent all eight (`FAC-K1` to `FAC-K8`, labels
  without a finance word), or keep the old list by an explicit decision of the owner. Either
  touches the same files as the renames.
- **Expected values of both cells in the builder's image (S-75).** Compiled files per cell
  were not chosen: one image serves both cells and D-3 keeps one source file with `cells`.
  The limit is stated as a limit of the demo.
- **The name net (S-79)** in place of a build that fails when a text names an unreferenced
  entity. The net cannot stop a build, and it also catches what a team forgot.
- **`MAC-0005` for the planted sensitivity (S-14)** and **`2099-12-31` for the future ESG rows
  (S-56).**
- **The change over a week is a value of the data product (S-07)**, not computed in the
  template. The other way needs both versions in one build, which the selection rule of
  data-model 2.8 does not give.
- **A fixed scale per property (S-13)**, not "no trailing zeros".
- **No crosswalk, no two-mandate row in the demo (S-63, S-64).** Both cases are changed, not
  planted.
- **Research build bound 6,000 rows (S-55).** A bound from the row counts of section 6 of the
  demo world; no build has been run against it.
- **`cross_product` and `link_untied` stay checker rules (S-81).**
- **A regional fund is named by its id in a question text (S-91).** The other way: keep the
  names and write an exemption into `generated-layout.md`, 4.5 and 4.6 ("the name of a
  resident entity behind no wall may stand in a question text; a marker or a walled value may
  not"). The id was chosen because it needs no exemption from the rule that resident data
  stays in its cell. Turning it back touches `agents/ops/questions.yaml`, `demo-world.md`
  section 8, the two layout paragraphs and `planted.names` of the checker.
- **`research-q4` keeps the name of the target issuer in its text.** The issuer is a global
  record and the text is a question, not a statement. But the entry of each cell asks about
  the issuer its cell's deal targets, and the entries of both cells are in the routing form.
  With real data such a question could not be shipped as a suggestion; the demo keeps it,
  because the barrier test asks the same question behind no wall and expects no fact.
- **What "used by a guarantee" means in DPR-17.** At least one agent contract reads the
  product, every contract that reads it states both guarantees, and its `min_quality_score`
  is not above the product's `quality_target`. The freshness target is not compared with
  `max_build_age_hours`.

---

## 9. The second review

Two reviewers read the first version of these decisions. Each finding and what was done:

### 9.1 First reviewer

| Finding | Grade | Done | Where |
|---|---|---|---|
| M1: a template without `ORDER BY` is cut at a different row each time; `fund_holding_weight.rq` has none | major | applied | S-80; layout 4.4, 7.5; step C-3 |
| M2: a total may carry a name in a text column | major | applied | S-77 |
| M3: `ifp_common.decimals.fixed` and `ifp_common.questions.matches` are named and specified nowhere | major | applied | S-76 |
| M4: the eight risk factors are the list of a licensed classification | major | applied | S-72 |
| m1: Ontop returns a `dateTime` with `+00:00`, the contract writes `Z` | minor | applied | S-12; api/query-api 6.2 |
| m2: the provenance keys of a question are not tied to compiled columns; gaps in `question_rule` | minor | applied | S-11 |
| m3: the quality target against the null score of a total | minor | applied | S-89 |
| m4: the operations list of `api/oversight-service.md` lacks the slice | minor | applied | api/oversight-service |
| m5: `api/embedding.md` shows the old quantity | minor | listed | section 7 (a file of the other branch) |
| m6: layout 2.5 forbade what the owner decided ("the same structure") | minor | applied | S-73 |
| m7: the example of `ifp:listedOn` lacks its marks | minor | applied | layout 2.3 |
| m8: the plan example is not complete | minor | applied | S-90 |
| m9: what ingestion does with fewer decimals than the scale | minor | applied | S-13 |
| m10: the sub-query rule | minor | applied | S-23 |
| m11: how the compiler applies `terms.properties` | minor | applied | S-16 |
| m12: `src_resolve` when there is nothing to resolve | minor | applied | S-90 |
| m13: the Ontop supervisor needs no change | minor | applied | S-24; section 7 |
| m14: the test data of the cross-region broker plan | minor | applied | test plan xregion-broker |
| m15: what a placeholder gives with no or several targets; the form of `chunk_id` | minor | applied | S-15 |
| m16: a comment in the question example; `policy/role_agents.yaml` in layout 7.8 | minor | applied | layout 4.5, 7.8 |
| m17: the code-form test and the single capital letter | minor | applied | S-02 |

### 9.2 Second reviewer

| Finding | Grade | Done | Where |
|---|---|---|---|
| B1: `EN`, `SO`, `GV` with a digit are indicator codes of a public reporting guideline | blocker | applied, with other letters than proposed. The proposed `TA`, `TB`, `TC` were not taken: `TC` is a sector prefix of the framework named in `ifp:standInFor` | S-02 |
| M1: the risk factor list | major | applied | S-72 |
| M2: expected values of walled facts sit in images of both cells | major | applied in part: the values stay in the builder's image only and are never logged; compiled files per cell were not taken (one image serves both cells) | S-75 |
| M3: free text in a total | major | applied | S-77 |
| M4: no test uses a row with two walls | major | not applied as written: LIB-16, DBR-11, ING-07 and BLD-05 use such rows as fixtures. The wording of the test-plan README is corrected | S-63 |
| M5: `refs` recorded only the end of a path | major | applied | S-15 |
| M6: rules the checker holds and the contract does not | major | applied for six rules; two stay with the checker | S-78, S-80, S-81 |
| m1: the free-text limit rests on a test of the generators only | minor | applied as the name net | S-79 |
| m2: "the rest is cash" | minor | applied | S-51 |
| m3: the unit of a bond | minor | applied | S-50 |
| m4: holding dates against the price date | minor | applied as a stated simplification | S-50 |
| m5: a policy rate as the one sensitivity of an energy company | minor | applied | S-14 |
| m6: `2027-06-30` ends the demo's validity | minor | applied | S-56 |
| m7: the code-form test | minor | applied | S-02 |
| m8: structure and level names | minor | applied | S-73 |
| m9: the wording of S-41 | minor | applied | S-41 |
| m10: exact arithmetic for the quantity | minor | applied | S-50 |
| m11: no table from reported open point to decision | minor | applied | section 10 |
| m12: "eight caps" in the Choices of the layout | minor | applied | layout, Choices |
| open points without a row | - | applied | S-73, S-74, S-81 to S-88 |
| wrong entries in "Must follow" | - | applied | S-03, S-08, S-12, S-13, S-32, S-34, S-58, S-65, S-66 |

One more change came from this pass itself: the table of engagement subjects and topics now
follows the definitions of the topics in the ontology (S-49, section 2.6).

---

## 10. Where each reported open point went

The numbers are those of the reports of the three branches. "ontology W" is the list of the
ontology writer, "ontology F" the one of its fixer, and so on.

| List | Point | Decision |
|---|---|---|
| ontology W | 1 concept addresses in Turtle | S-04 |
| ontology W | 2 levels, "same structure", digit sector codes | S-01, S-73 |
| ontology W | 3 two uses of `ifp:name` | S-20 |
| ontology W | 4 FIBO example addresses | S-37 |
| ontology W | 5 no state "not verified" | S-38 |
| ontology W | 6 "reference only" mark | S-40, S-65 |
| ontology W | 7 Employee, EsgTopic without a data product | S-49, S-65 |
| ontology W | 8 no glossary file | S-39 |
| ontology W | 9 where a property is declared; attributes on a link; `ifp:standInFor` values | S-40, S-19, S-74 |
| ontology W | 10 one domain per relation; peer direction; one role per pair | S-41, S-58, S-85 |
| ontology W | 11 no ontology term for series values | S-61, S-84 |
| ontology W | 12 where the ontology checks run | S-66, S-83 |
| ontology W | 13 LF and `.gitattributes` | S-69 |
| ontology F | 1 sector ids | S-01 |
| ontology F | 2, 3 platform terms of `ifp.ttl`, `ifp:DataProduct` | S-36 |
| ontology F | 4 the example of the broker | S-18 |
| ontology F | 5 the example Risk contract | S-42 |
| ontology F | 6 glossary kinds and other names | S-39 |
| ontology F | 7 rules on an attribute; "at least one link" | S-21, S-35 |
| ontology F | 8 FIBO address of Issuer | S-37 |
| ontology F | 9 unit of an exposure; required values | S-08, S-57 |
| ontology F | 10 "reference only"; how to run | S-65, S-66 |
| ontology F | 11 identifier crosswalk | S-64 |
| ontology F | 12 `ifp:levels 4` in the example | S-73 |
| ontology F | closed: data-model 2.3 | S-70 |
| ontology README 10 | sector codes; deny list; close FIBO matches; unit | S-01; S-06; S-86; S-08 |
| ontology README 10 | stated limits | S-85, S-88, S-49 |
| ontology README 10 | for later branches | S-83, S-36, S-39, S-42 |
| data products W | 1 two-mandate row | S-63 |
| data products W | 2 crosswalk | S-64 |
| data products W | 3 product names in the test plans | S-62, S-63 |
| data products W | 4 `attributes:` in a mapping | S-29 |
| data products W | 5 `resolve` on the `from` end | S-30 |
| data products W | 6 a null id in a relation end | S-31 |
| data products W | 7 `not_future` | S-32 |
| data products W | 8 series time; two kinds in one object | S-33 |
| data products W | 9 taxonomy list format | S-05 |
| data products W | 10 row budget | S-34 |
| data products W | 11 generator path | S-47 |
| data products W | 12 where the reject rows sit | S-48 |
| data products W | 13 ODCS version | S-44 |
| data products W | 14 30 days of prices; research build size | S-54, S-55 |
| data products W | 15 fund holdings budget | S-52 |
| data products W | 16 values the demo world does not give; venue codes | S-57, S-87 |
| data products W | 17 `known_at` in the future | S-56 |
| data products W | 18 an entity written by the same row | S-30 |
| data products W | 19 reject row 2 | S-60 |
| data products W | 20 module names | S-68 |
| data products W | 21 how to run | S-66 |
| data products W | 22 stand-in lists | S-02, S-49, S-72 |
| data products F | G-a sector codes | S-01 |
| data products F | G-b weights and quantities | S-50, S-51 |
| data products F | G-c ESG topics not loaded | S-49 |
| data products F | G-d `required` and null | S-45 |
| data products F | G-e freshness target | S-46 |
| data products F | G-f fund holdings | S-52 |
| data products F | G-g officers | S-53 |
| data products F | not verified: names, venue codes | S-87 |
| agents W | 1 the slice operation | S-07 |
| agents W | 2 values per cell | S-09 |
| agents W | 3 one operation per entry | S-10 |
| agents W | 4 what a question cannot say | S-11 |
| agents W | 5 attributes on a link node | S-19 |
| agents W | 6 provenance of a relation | S-22 |
| agents W | 7 aggregate rows | S-17, S-23, S-77 |
| agents W | 8 chain and score tables | S-28 |
| agents W | 9 chain depth; `combine` | S-27, S-26 |
| agents W | 10 weight source | S-25 |
| agents W | 11 the example contract and projection | S-42 |
| agents W | 12 `terms.properties` | S-16 |
| agents W | 13 the example summary | S-43 |
| agents W | 14 the `xsd:` prefix | S-24 |
| agents W | 15 how to run | S-66 |
| agents W | 16 Dockerfile and `_runtime` | S-67 |
| agents W | not verified: Ontop forms | S-82 |
| agents W | rules of the checker that were its own choice | S-80, S-81 |
| agents W | peer direction | S-58 |
| agents F | 1 `cells` | S-09 |
| agents F | 2 chunks and restrictions | S-15, S-79 |
| agents F | 3 the slice | S-07 |
| agents F | 4 totals name an entity | S-17, S-77 |
| agents F | 5 what `terms.properties` limits | S-16 |
| agents F | 6 to 12 | S-19, S-22, S-23, S-28, S-25, S-26, S-27 |
| agents F | 13 comparison of expected values | S-12 |
| agents F | 14 what a question cannot say | S-11 |
| agents F | 15 the form of a decimal | S-13 |
| agents F | 16 peer direction | S-58 |
| agents F | 17 no sensitivity, no engagement planted | S-14 |
| agents F | 18 US restriction texts | S-59 |
| agents F | 19 research build size | S-55 |
| agents F | new checker codes `column_type`, `subject_class`, `planted_value`, `publish_test_empty`, `chunk_names_restrictable` | S-80, S-78, S-81, S-15 |

---

## 11. The review of the finished branch

When the ontology, the data products, the agents and the checker had followed sections 3 to 5,
one reviewer read the whole branch. No blocker. Each finding and what was done:

| Finding | Grade | Done | Where |
|---|---|---|---|
| M1: four question texts of the Ops agent hold the name of a regional fund; the contracts disagree (layout 4.5 against demo 8) and the checker does not see it | major | applied: the texts name the fund by its id; the rule is written out in layout 4.5 and 4.6 and demo 8; the checker searches the routing form of every question and knows the six fund names. A fund name added to `instructions.md` now fails the build | S-91, C-18, C-20 |
| M1, softer case: `research-q4` names the target issuer of a walled deal | judgement | not applied: the issuer is a global record. Stated as a limit of the demo | section 8 |
| m1: the second half of DPR-17 was skipped with a reason that was no longer true | minor | applied: the check is written | C-20; `data-products/TESTPLAN.md` |
| m2: DPR-12 says "no shared resident row"; the ESG topic rows are the same in both cells | minor | applied: the plan names the exception | test plan data-products |
| m3: the `values.refs` example of a holding chunk lacks the mandate that the name net adds in a Risk build | minor | applied | api/query-api 6.1; api/projection-builder, test row 36 |
| m4: the chunk `restriction_text` names a sector node without a placeholder and without `refs` | minor | applied | C-19, C-20 |
| m4, related: in a Trading build a `portfolio_summary` chunk of a fund portfolio names the fund and references only the portfolio | minor | not applied: the fund is no node of a Trading build, so no `refs` path can reach it. This is the stated limit of the name net (S-79). Closing it means adding `ifp:Fund` and `ifp:hasPortfolio` to the Trading contract, which is the team's choice | S-79 |
| m5: the pages of each agent folder do not name the checker run or the slice | minor | applied | `agents/<agent>/README.md`, `TESTPLAN.md` |
| m6: counts of an earlier run in two test plans | minor | applied | `ontology/TESTPLAN.md`, `data-products/TESTPLAN.md` |
| m7: two sensitivities of the sample world are not in the scale form | minor | applied | `tests/semantics/fixtures/agents/sample_world.yaml` |
| m8: two raw landing files have more lines than `row_budget` | note | nothing to do: the extra lines are the planted rows to reject, which demo 6 does not count | - |
| "eight numbers" in `CHANGES-AFTER-REVIEW.md` | - | listed | section 7 |
