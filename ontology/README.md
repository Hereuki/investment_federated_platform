# The ontology

This folder holds the words of the platform: the classes, the relations between
them, the values they carry, the rules for those values, and the invented
stand-in taxonomies. People write these files by hand. A compiler, written in a
later branch, reads them and generates the tables, the mappings and the
checks.*

The binding rules for these files are in
`docs/contracts/generated-layout.md`, section 2. This page is a guide to what
is here. Where this page and the contract disagree, the contract wins.

A line marked with * says something that has not been verified yet. The
compiler does not exist in this branch, so nothing has been run through it.

## 1. What is where

```
ontology/
  ifp.ttl                  the header: version, marks, domains, core graphs,
                           and the platform terms (build, record facts, link,
                           data product)
  instruments/             issuers, instruments, venues, funds
  sectors/                 the sector node
  esg/                     ESG assessments, ESG topics, engagements
  risk/                    risk factors, factor exposures, benchmarks
  clients/                 clients, contacts, mandates, portfolios, holdings,
                           mandate restrictions
  regulatory/              jurisdictions, regulations
  governance/              persons, employees, deal events
  macro/                   macro indicators
  taxonomies/              five invented stand-in schemes
  README.md                this page
  TESTPLAN.md              which checks are implemented
```

Each of the eight domain folders has exactly two files:

- `classes.ttl` - the classes, the relations and the value properties.
- `shapes.ttl` - one shape per class: the rules for its values and relations.

### Counts (version 1.0.0)

| What | Count |
|---|---|
| Domains | 8 |
| Core graphs | 8 |
| Business classes | 23 |
| Relations | 28 |
| Value properties | 34 (12 of them decimals) |
| Relation attributes | 4 (2 of them decimals) |
| Class shapes | 23 (63 value rules, 28 relation rules) |
| Platform classes in `ifp.ttl` | 5 |
| Marks in `ifp.ttl` | 15 |
| Taxonomy concepts | 74 in 5 schemes |
| Names the checker follows | 216, of which 163 are glossary entries (see section 4) |

### Classes per domain

| Domain | Classes |
|---|---|
| instruments | Issuer, Instrument, Venue, Fund |
| sectors | SectorNode |
| esg | EsgAssessment, EsgTopic, Engagement |
| risk | RiskFactor, FactorExposure, Benchmark |
| clients | Client, ClientContact, Mandate, Portfolio, Holding, MandateRestriction |
| regulatory | Jurisdiction, Regulation |
| governance | Person, Employee, DealEvent |
| macro | MacroIndicator |

### The eight core graphs

A core graph is a group of classes and relations. It is not a separate store.
Every class, relation and value property names at least one core graph with
`ifp:coreGraph`.

How a term gets its core graph:

- A class names the core graph of the data products that load its rows.
- A relation names the core graph of the data product that loads its links.
- The classes at the two ends of a relation are members of the relation's core
  graph too, even when they do not name it. They are members **through the
  relation**.

So `supply_chain_peer` names no class of its own. Its two relations link
issuers, and Issuer is a member through them. With this rule the core graphs
of the terms a data product loads are the core graphs that
`docs/contracts/demo-world.md`, section 6, gives for that product.*

| Core graph | Kind | Classes that name it | Relations that name it | Members through a relation |
|---|---|---|---|---|
| security_corporate | entity | Issuer, Instrument, Venue, SectorNode, DealEvent | classifiedAs, issuedBy, listedOn, partOfSector, targets | - |
| fund_mandate_benchmark | entity | Fund, Mandate, Portfolio, Holding, MandateRestriction, Benchmark, Jurisdiction, Regulation | hasPortfolio, hasMandatePortfolio, heldIn, holdsInstrument, benchmarkedAgainst, domiciledIn, governedBy, subjectTo, restricts, excludesSector | Instrument, SectorNode |
| people_governance | entity | Person, Employee | holdsRoleAt, ledBy | Issuer, Engagement |
| client | entity | Client, ClientContact, Mandate, MandateRestriction | contactFor, givenBy, restricts, excludesSector | SectorNode |
| risk_factor_exposure | analytical | RiskFactor, FactorExposure | exposureOf, toFactor | Portfolio |
| esg_stewardship | analytical | EsgAssessment, EsgTopic, Engagement | assesses, engagesWith, concernsTopic, ledBy, partOfTopic | Issuer, Employee |
| supply_chain_peer | analytical | - | suppliesTo, peerOf | Issuer |
| macro_linkages | analytical | MacroIndicator | sensitiveTo | Issuer |

The checker can list the members of a core graph, of both kinds
(`core_graph_classes` in `tests/semantics/semlib.py`).

### The marks

A mark is an annotation property. `ifp.ttl` declares fifteen of them, the
ones of `generated-layout.md`, 2.2. There is no other mark, and no "reference
only" mark: every class and relation is in a core graph.

| Mark | Stands on | Says |
|---|---|---|
| `ifp:domain` | class, relation, property | the domain folder of the term |
| `ifp:coreGraph` | class, relation, property | a core graph of the term |
| `ifp:fiboEquivalent` | class | the FIBO class that means the same |
| `ifp:noFiboEquivalent` | class | FIBO has no such class |
| `ifp:describesPerson` | class | its entities describe a natural person |
| `ifp:attribute` | relation | declares a value carried by the link |
| `ifp:datatype` | attribute | the type of the attribute |
| `ifp:scale` | decimal property, decimal attribute | the fixed number of decimals |
| `ifp:standInFor` | scheme | the kind of licensed scheme it replaces |
| `ifp:synthetic` | scheme | the scheme is invented |
| `ifp:conceptClass` | scheme | the class its concepts become |
| `ifp:idPrefix` | scheme | the text before a code that makes the entity id |
| `ifp:levels` | scheme | how many levels the scheme has |
| `ifp:level` | concept | the level of the concept |
| `ifp:graphKind` | core graph | entity graph or analytical graph |

## 2. The names

| Prefix | Address | Used for |
|---|---|---|
| `ifp:` | `https://ifp.example/ontology#` | every class, relation, property and mark |
| `id:` | `https://ifp.example/id/` | one thing: `id:<class in snake_case>/<id>` |
| `tax:` | `https://ifp.example/taxonomy/` | one concept: `tax:<scheme>/<code>` |

A slash is not allowed inside a short Turtle name. Write it with a backslash:
`tax:sector-standin\/A1a`. The address is the same.

Classes are written `UpperCamelCase`. Relations and properties are written
`lowerCamelCase`. Shapes are named `ifp:<Class>Shape`.

## 3. The rules of this folder

1. **One file per term.** A term is written in exactly one file.
2. **The folder is the domain.** A term in `esg/` carries `ifp:domain "esg"`.
3. **Platform terms live in `ifp.ttl`.** They describe builds, record facts,
   links and data products. They belong to no domain and no core graph, and
   no class of that file becomes a table.*
4. **A relation lives with its subject.** `ifp:issuedBy` goes from Instrument
   to Issuer, so it is in `instruments/`.
5. **A relation has one start class and one end class.** Exactly one
   `rdfs:domain` and one `rdfs:range`. When two classes need the same kind of
   link, write two relations (for example `hasPortfolio` for a fund and
   `hasMandatePortfolio` for a mandate).
6. **A shared value property is written once.** `ifp:name` is in
   `instruments/`, `ifp:code` and `ifp:hierarchyLevel` are in `sectors/`,
   `ifp:countryCode` is in `instruments/`. Its core graphs are the core graphs
   of all classes whose shape uses it.
7. **Six value types only:** `xsd:string`, `xsd:integer`, `xsd:decimal`,
   `xsd:boolean`, `xsd:date`, `xsd:dateTime`.
8. **OWL is used for the class tree only.** No restrictions, no inverse or
   transitive relations, no equivalent classes. Rules go into shapes.
9. **Every class says where it stands against FIBO.** Either
   `ifp:fiboEquivalent <address>` or `ifp:noFiboEquivalent true`. Never both,
   never neither.
10. **A class about a natural person says so:** `ifp:describesPerson true`.
    Today these are ClientContact, Person and Employee.
11. **Text files use LF line ends** and English text. The taxonomy files and
    all labels are plain ASCII.
12. **Every statement is about a term that says what it is.** A subject
    without `rdf:type` is refused.
13. **A decimal says how many decimals it has.** Every property and every
    relation attribute of type `xsd:decimal` carries `ifp:scale`, a whole
    number from 0 to 8. Nothing else carries it. The scale is the one written
    form of the value everywhere (`generated-layout.md`, 2.4).

    | Scale | Written | Properties and attributes |
    |---|---|---|
    | 0 | `62`, `457` | `quantity`, `totalScore`, `environmentScore`, `socialScore`, `governanceScore`, `limitPct` |
    | 1 | `4.5`, `35.0` | `weightPct`; attribute `revenueSharePct` |
    | 2 | `0.42`, `-0.12` | `navAmount`, `indicativeValue`, `exposureValue`, `previousExposureValue`, `weeklyChange`; attribute `sensitivityBeta` |
14. **An attribute name is used once.** It is unique among the attributes of
    all relations and differs from the name of every value property. It
    becomes a column of the relation's table and is read as `ifp:<name>` on
    the link node.

### How many links a thing has

A shape can say which class a link must point to. It cannot say how many
links there must be: the contract has no check kind for "at least one link"
(`generated-layout.md`, 7.7). This table says what is meant.

| How many | Relations |
|---|---|
| Exactly one | `issuedBy`, `heldIn`, `holdsInstrument`, `exposureOf`, `toFactor`, `assesses`, `engagesWith`, `targets`, `restricts`, `givenBy`, `contactFor`, `hasPortfolio`, `hasMandatePortfolio`, `domiciledIn` |
| At most one at a time | `classifiedAs`, `benchmarkedAgainst`, `excludesSector`, `ledBy`; `partOfSector` and `partOfTopic` (exactly one below level 1, none at level 1) |
| Any number | `listedOn`, `governedBy`, `subjectTo`, `suppliesTo`, `peerOf`, `sensitiveTo`, `holdsRoleAt`, `concernsTopic` |

A link that must exist is enforced in the data product: `required: true` on
the column that holds the id of the other end, and `resolve: must_exist` in
the mapping. A row whose other end is missing is then rejected.*

Two more limits of a link:

- A link is known by its two ends. Two things have at most one link of one
  relation at a time. So a person has one role link per issuer; two roles at
  one issuer are written in the one role title.
- A value on a link (a relation attribute) has a name, a type and, when it
  is a decimal, a scale. Its declaration may also hold `sh:minInclusive`,
  `sh:maxInclusive` and `sh:in` (`generated-layout.md`, 2.2). No attribute
  holds such a rule today, so a revenue share of 350 percent would pass.

## 4. The glossary

There is no separate glossary file. The glossary is read from the ontology:

- `rdfs:label` - the one main name of a term (`skos:prefLabel` for a concept).
- `skos:altLabel` - other names that business people use.
- `skos:definition` - one or two plain sentences.

Every name, main or other, leads to exactly one term. Do not give two terms
the same name. A definition must not use prefixed names such as `ifp:name`,
and it must say more than the label does. Do not add another name that is
also a plain word for a different term (for example "rule" for a regulation,
when a mandate restriction is a rule too).

The checker follows 216 names, by kind:

| Kind | Count | A glossary entry of the catalog? |
|---|---|---|
| class | 28 (23 business, 5 platform) | the 23 business classes |
| relation | 31 (28 business, 3 platform) | the 28 business relations |
| property | 43 (34 business, 9 platform) | the 34 business properties |
| relation attribute | 4 | yes, kind `attribute` |
| concept | 74 | yes |
| mark (annotation property) | 15 | no |
| domain | 8 | no |
| core graph | 8 | no |
| scheme | 5 | no |

The glossary list of the contract (`generated-layout.md`, 7.11) has one entry
per class, relation, value property, relation attribute and concept: 163
entries. Each entry carries its other names (`other_names`). A concept takes
the domain of the class its scheme names. The platform terms of `ifp.ttl`,
the marks, the domains, the core graphs and the schemes themselves are not
glossary entries. The compiler writes the list; it is not written yet.*

## 5. The stand-in taxonomies

The platform has no licence for any commercial taxonomy. Every scheme here is
invented. Its names and its codes are made up for this platform. A stand-in
has the same kind of structure as the scheme it replaces (a tree with levels,
or a flat list). Its numbers of levels and nodes are its own.

| File | Scheme | Class of its concepts | Levels | Concepts | Code form | Entity id of a concept | Loaded by |
|---|---|---|---|---|---|---|---|
| `sector-standin.ttl` | sector | SectorNode | 3 (4 + 12 + 24) | 40 | `A`, `A1`, `A1a` | `SEC-<code>` | `reference.sector_classification` |
| `esg-standin.ttl` | ESG topic | EsgTopic | 2 (3 + 9) | 12 | `XA`, `XA1` | `EST-<code>` | `internal.engagements` |
| `riskfactor-standin.ttl` | risk factor | RiskFactor | 1 | 8 | one word in capitals | `FAC-<code>` | `reference.risk_factors` |
| `regulation-standin.ttl` | regulation | Regulation | 1 | 6 | `GL-01`, `EU-02` | `REG-<code>` | `reference.funds` |
| `macro-standin.ttl` | macro indicator | MacroIndicator | 1 | 8 | `0001` | `MAC-<code>` | `alternative.macro_linkages` |

A concept becomes one entity of its class. Its id is the `ifp:idPrefix` of
the scheme plus the code (`SEC-A1a`, `EST-XC2`). The label becomes
`ifp:name`, the code becomes `ifp:code`, the level becomes
`ifp:hierarchyLevel` (schemes with levels only), and the parent becomes
`ifp:partOfSector` or `ifp:partOfTopic`. The domain of a concept is the
domain of its class. A data product loads the concepts like any other row;
the last column names it.*

Rules for these files:

- Every label starts with `Stand-in `.
- In a scheme with levels, a label is a letter-and-number key and nothing
  else: `Stand-in Sector A`, `Stand-in Group A1`, `Stand-in Industry A1a`,
  `Stand-in Pillar XA`, `Stand-in Topic XA1`. The check holds one form per
  level. The key at the end of the label is the code of the node.
- Never copy a name, a code, the form of a code or the layout of a real
  scheme, licensed or public. The one place where a licensed scheme may be
  named is the value of `ifp:standInFor` on the scheme itself, and the check
  allows only the five values in use. A check searches every ontology file
  for scheme names and for category names.
- Every scheme carries `ifp:synthetic true`, `ifp:standInFor`,
  `ifp:conceptClass`, `ifp:idPrefix` and `ifp:levels`.
- Every concept carries a code (`skos:notation`), a label, a definition, its
  level, and its parent when it is below level 1.
- A sector code is a letter, then a digit, then a small letter: `A`, `A1`,
  `A1a`. A child code starts with the code of its parent.
- An ESG code is `XA`, `XB` or `XC`, alone for a pillar or with one digit for
  a topic: `XA`, `XA1`. The letters are not the initials of what a pillar is
  about, on purpose: codes made of such initials and a number are the codes
  of public sustainability reporting standards.
- The eight risk factor codes are `VALUE`, `MOMENTUM`, `SIZE`, `QUALITY`,
  `LOWVOL`, `GROWTH`, `CARRY` and `TERM`. A label may use an ordinary word of
  finance. The labels of a scheme, taken together, may not be the list of a
  real scheme; that is why two factors are `CARRY` and `TERM`.
- The codes of a scheme, taken together, may not have the form of the codes
  of a real scheme. The checker holds the refused forms, one list per scheme
  (`scheme_code_rules` in `tests/semantics/denylist.yaml`): a sector code of
  digits only; an ESG code made of `E`, `S` or `G` and digits, and two more
  forms of public standards; the factor codes `YIELD` and `LIQUIDITY`.
- The shapes hold the code forms too: `SectorNode.code` matches
  `^[A-Z]([1-9][a-z]?)?$`, `EsgTopic.code` matches `^X[A-C][1-9]?$`.
- A scheme with more than one level needs a relation from its concept class
  to itself, to hold the parent.

**Membership is dated.** A concept file does not say which issuer is in which
sector. That is data. It is carried by the relation `ifp:classifiedAs`
(Issuer to SectorNode). Every relation row has a from-date. Its to-date is
empty while the link still holds. An issuer that moves from one sector to
another has two rows: the old one is closed on the day the new one starts.*

## 6. How to add a class

1. **Pick the domain folder.** If no folder fits, stop and ask the ontology
   owner. A ninth domain is a contract change.
2. **Look in FIBO first.** Search the published FIBO release for a class that
   means the same. Use only a class that is in the release and is not
   deprecated.
   - Found: add `ifp:fiboEquivalent <address>` to the class, and add the class
     and the address to the `verified` list in
     `tests/semantics/fixtures/ontology/fibo_verified.yaml`.
   - Not found: add `ifp:noFiboEquivalent true`, and add the class with the
     reason to the `no_equivalent` list in the same file.
   - Never cite an address that you have not seen in the release.
3. **Write the class** in `<domain>/classes.ttl`:

   ```turtle
   ifp:Venue a owl:Class ;
       rdfs:label "Venue" ;
       skos:altLabel "exchange", "trading venue" ;
       skos:definition "A place where instruments are listed and traded." ;
       ifp:domain "instruments" ;
       ifp:coreGraph "security_corporate" ;
       ifp:fiboEquivalent <https://spec.edmcouncil.org/fibo/ontology/FBC/FunctionalEntities/Markets/Exchange> .
   ```

   Add `ifp:describesPerson true` when the class is about a natural person.
4. **Write its relations.** Each one is an `owl:ObjectProperty` with a label,
   a definition, `ifp:domain`, `ifp:coreGraph`, one `rdfs:domain` and one
   `rdfs:range`. A value on the link itself is declared with `ifp:attribute`
   (a name, a type, a label and a definition, and `ifp:scale` when the type
   is `xsd:decimal`). The name must be new: no other attribute and no
   property has it.
5. **Write or reuse its value properties.** Each one is an
   `owl:DatatypeProperty` with a label, a definition, `ifp:domain`,
   `ifp:coreGraph` and `rdfs:range` (one of the six types). A decimal also
   carries `ifp:scale`; add it with its scale to the list `scales` in
   `tests/semantics/fixtures/ontology/demo_world_terms.yaml`. Do not use a
   name that the build keeps for itself, such as `id`, `walls`, `source`,
   `valid_from` or `weight`.
6. **Write the shape** in `<domain>/shapes.ttl`: one `sh:NodeShape` named
   `ifp:<Class>Shape` with `sh:targetClass`.
   - A value rule has `sh:path`, `sh:datatype` and `sh:maxCount 1`. It may add
     `sh:minCount 1`, `sh:pattern`, `sh:minInclusive`, `sh:maxInclusive` or
     `sh:in`. Nothing else: every rule must be able to become a table check.*
   - A relation rule has `sh:path` and `sh:class` only.
   - Every property and relation of the class must be in the shape.
   - Think twice before you write `sh:minCount 1`. It makes the column of the
     record table NOT NULL, and that cannot be taken back after a release:
     record tables only ever grow.* Use it only when no source can lack the
     value.
7. **Add test records.** Put at least one good record in
   `tests/semantics/fixtures/ontology/good/<domain>.ttl` and one bad record
   for each new rule in `bad/<domain>.ttl`. List each bad record in
   `bad/expected.yaml`.
8. **Run the checker** (next section). Fix what it reports.
9. **Raise the version** in `ifp.ttl` (`owl:versionInfo`) when the change is
   released. A released term cannot be renamed, removed or given another
   type: the compiler refuses that (`breaking_ontology_change`,
   `generated-layout.md`, 7.2).* Add a new term in its place.

Keep the ontology lean. Add a class only when a data product or a question of
an agent needs it. The checker holds the list of classes that the demo world
needs; a new class must be added to that list on purpose
(`tests/semantics/fixtures/ontology/demo_world_terms.yaml`).

## 7. How to run the checker

You need Docker and nothing else. From the root of the repository:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The build fails when a check fails. The last lines of the output name each
failed check and what is wrong. `TESTPLAN.md` lists the checks.

## 8. FIBO links

The ontology is small and written for this platform. It does not import FIBO.
Each class points at the FIBO class that means the same, where one exists.

The links were checked against the FIBO production quick-start file (release
dated 2026-10-06). Each cited address is a class in that file and is not
deprecated. The checker itself does not fetch FIBO; it checks the form of each
address and that the ontology agrees with the list of checked addresses.

| Class | FIBO class |
|---|---|
| Issuer | FBC / FinancialInstruments / FinancialInstruments / Issuer |
| Instrument | FBC / FinancialInstruments / FinancialInstruments / FinancialInstrument |
| Venue | FBC / FunctionalEntities / Markets / Exchange |
| Fund | SEC / Securities / Pools / CollectiveInvestmentVehicle |
| SectorNode | FND / Arrangements / ClassificationSchemes / IndustrySectorClassifier |
| EsgAssessment | FND / Arrangements / Ratings / Rating |
| Benchmark | IND / MarketIndices / BasketIndices / ReferenceIndex |
| Client | FND / ProductsAndServices / ProductsAndServices / Client |
| ClientContact | FND / AgentsAndPeople / People / Contact |
| Portfolio | FND / OwnershipAndControl / Ownership / Portfolio |
| Holding | FND / OwnershipAndControl / Ownership / Holding |
| Regulation | FND / Law / LegalCapacity / Regulation |
| Person | FND / AgentsAndPeople / People / Person |
| Employee | FND / Organizations / FormalOrganizations / Employee |
| MacroIndicator | IND / EconomicIndicators / EconomicIndicators / EconomicIndicator |

Marked "no equivalent": EsgTopic, Engagement, RiskFactor, FactorExposure,
Mandate, MandateRestriction, Jurisdiction, DealEvent, and the five platform
classes of `ifp.ttl`. The reason for each business class is in
`tests/semantics/fixtures/ontology/fibo_verified.yaml`.

Five of the links are close matches, not exact ones. The ontology owner
should confirm each of them.*

| Class | Why the match is only close |
|---|---|
| EsgAssessment | Linked to the general FIBO rating. FIBO has no ESG rating of its own. |
| Benchmark | Linked to the FIBO reference index. A benchmark is the use of an index, not the index. |
| SectorNode | Linked to the FIBO industry sector classifier. Ours is one node of a hierarchy of three levels. |
| ClientContact | Linked to the general FIBO contact. Ours is always a person at a client. |
| Venue | Linked to the FIBO exchange. FIBO keeps other kinds of venue (multilateral trading facility, organized trading facility) as classes apart from it. |

Person is linked to the FIBO person. The role a person holds at an issuer is
not a class here; it is the relation `holdsRoleAt` with its role title. The
nearer FIBO terms for that role are BoardMember and CorporateOfficer
(BE / OwnershipAndControl / Executives). Both are classes of the same FIBO
file. They are named here for the reader; nothing links to them.

## 9. What a data product must supply

A row that lacks a required value is rejected as a shape violation.* The demo
world expects an exact number of rejected rows, so every generator must fill
these values, also where `demo-world.md` does not name them.

| Class | Required values | Optional values |
|---|---|---|
| Issuer | name | countryCode, lei |
| Instrument | name, instrumentType | currency, isin |
| Venue | name | countryCode, mic |
| Fund | name | registrationNumber, currency |
| SectorNode | name, code (`A`, `A1`, `A1a`), hierarchyLevel | - |
| EsgAssessment | totalScore, assessmentDate | environmentScore, socialScore, governanceScore |
| EsgTopic | name, code (`XA`, `XA1`), hierarchyLevel | - |
| Engagement | summary, engagementStatus | engagementDate |
| RiskFactor | name, code | - |
| FactorExposure | exposureValue | previousExposureValue, weeklyChange |
| Benchmark | name | currency |
| Client | name | clientType |
| ClientContact | name | jobTitle |
| Mandate | name | objective, currency |
| Portfolio | name, currency | navAmount |
| Holding | - | quantity, weightPct |
| MandateRestriction | restrictionText, restrictionType | limitPct |
| Jurisdiction | name, countryCode | - |
| Regulation | name, code | - |
| Person | name | - |
| Employee | name | jobTitle |
| DealEvent | headline, dealStatus | indicativeValue, currency |
| MacroIndicator | name, code | unit |

Notes:

- **Holding.** Quantity and weight are optional in the shape, because the
  record table of the contract has both columns without NOT NULL
  (`data-model.md`, 2.3). The data product's own contract says that a source
  row must carry them (`required: true`).
- **Portfolio.** The currency is required, so that a portfolio value always
  says what it is counted in. A fund's portfolio needs one too.
- **DealEvent.** Every deal event needs a headline, also the ones for which
  the demo world plants none. A made-up headline must not hold a wall marker.
- **Identifiers.** `isin`, `lei` and `mic` are public ISO identifiers, not
  licensed taxonomies. They are optional, and every value must be invented.
  The shapes check the form only (length and kind of characters), not the
  check digits. There is no term for identifiers that need a licence.
- **Dates of an identifier.** An identifier that changes is a new version of
  the row, with its own from-date. Nothing more is needed.*
- **Decimals.** A decimal is written with the scale of its property (rule 13
  of section 3). At the border a value with fewer decimals is accepted and a
  value with more is rejected.*
- **FactorExposure.** An exposure value is a unit-free number of the stand-in
  factor model. The value one week earlier and the weekly change are
  optional: the first version of an exposure has neither. The weekly change
  is the value minus the value one week earlier. The shape checks each of
  the three numbers on its own, not that they fit each other.
- **Concepts.** The id of a concept's entity is the id prefix of its scheme
  plus the code. The code must have the form of the scheme and must not be a
  refused form (section 5).

## 10. Open points

Decisions are recorded in `docs/contracts/CHANGES-AFTER-SEMANTICS.md`. The
ids `S-nn` below are the ids of that file.

For the owner, still open:

- **Five close FIBO matches** (section 8): EsgAssessment, Benchmark,
  SectorNode, ClientContact, Venue. They stay as they are until the owner of
  the ontology confirms them. No contract depends on the answer (S-86).*

Closed:

- **Sector codes.** Closed by S-01. The codes are letters in three levels
  (`A`, `A1`, `A1a`), the ids are `SEC-<code>`. The digit codes had the form
  of a licensed scheme and are gone.
- **The codes of the other schemes.** Closed by S-02, S-03 and S-72. ESG
  codes are `XA`, `XB`, `XC` with a digit, the ids are `EST-<code>`. Two risk
  factors are `CARRY` and `TERM`. Every scheme states its id prefix.
- **The deny list.** Closed by S-06. The list is kept: it is a guard, not a
  copy of a scheme. Scheme and owner names are held in plain text, category
  names as hashes only (`tests/semantics/denylist.yaml`).
- **The unit of a factor exposure.** Closed by S-08. An exposure is a
  unit-free number of the stand-in factor model, written with two decimals.
  The definition of `exposureValue` says so.
- **The written form of a decimal.** Closed by S-13: a fixed scale per
  property and attribute (`ifp:scale`).
- **The change of an exposure over a week.** Closed by S-07: the data product
  supplies it as two values of the exposure, `previousExposureValue` and
  `weeklyChange`.

Stated limits of this version:

- **One role per person and issuer.** The role is a plain link with a title,
  and a link is known by its two ends. A person who is both chair and chief
  executive of one issuer has one link; both roles go into the one title
  (S-85).
- **A regulation is a name and a code.** The area a rule applies in is only
  the start of its code (GL, EU, US). Nothing says what the rule obliges.
  The demo questions need only the name (S-88).
- **An amount without a currency** can still pass for a deal event. Its value
  and its currency are both optional (S-88).
- **No data product feeds `Employee`; `ledBy` has no rows.** They are not
  loaded in the demo. `Employee` exists because the test plan asks for a
  person class for employees. The ESG topics are loaded: the product
  `internal.engagements` writes the 12 nodes, their 9 hierarchy links and
  one topic link per engagement (S-49).
- **The three scores of an ESG assessment** (environment, social, governance)
  are fixed property names. They repeat the three pillars of the scheme
  (S-88).
- **The three numbers of an exposure are not checked against each other.**
  A shape cannot say that the weekly change is the difference of the two
  values. The data-product checks compare them.*
- **Series values have no term here.** The kinds of time series (for example
  a closing price) are a platform list, described in the data model contract
  and in `generated-layout.md`, 3.3, not in the ontology (S-84).

For later branches:

- The compiler is not written yet. The two checks that need it are skipped
  until branch 08 (see `TESTPLAN.md`). The checker stays an independent check
  of the source files; the compiler's test target does not call it (S-83).*
- `ifp.ttl` holds the classes `OntologyDomain`, `CoreGraph` and
  `DataProduct`, the sixteen named domains and core graphs, and the mark
  `ifp:graphKind`. Closed by S-36: they are platform terms of the contract
  now (`generated-layout.md`, 2.2). The compiler makes no table, no glossary
  entry and no domain for a term of `ifp.ttl`.*
- The glossary list of the contract had no kind for a relation attribute and
  no field for other names. Closed by S-39: it has the kind `attribute` and
  the field `other_names` (section 4).
- The risk agent's contract needs `ifp:Mandate` and
  `ifp:hasMandatePortfolio` to reach "the mandate's portfolio". A fund and a
  mandate have a relation each to their portfolio. The example of the
  contract follows that now (S-42).
- The compiler must refuse a decimal without a scale (`missing_scale`) and an
  attribute name that is used twice or is the name of a property
  (`attribute_name_clash`). The checker holds both rules already
  (`scale_problems` and `attribute_name_problems` in `semlib.py`).*
- Membership rows of real generators are checked now: the data-product
  checks run `check_membership` of `semlib.py` on the rows the generator
  writes (`test_sector_membership_is_dated_and_never_overlaps`).
