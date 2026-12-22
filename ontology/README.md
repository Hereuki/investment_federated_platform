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
| Value properties | 32 |
| Relation attributes | 4 |
| Class shapes | 23 (61 value rules, 28 relation rules) |
| Platform classes in `ifp.ttl` | 5 |
| Taxonomy concepts | 74 in 5 schemes |
| Glossary entries | 212 (see section 4) |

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

## 2. The names

| Prefix | Address | Used for |
|---|---|---|
| `ifp:` | `https://ifp.example/ontology#` | every class, relation, property and mark |
| `id:` | `https://ifp.example/id/` | one thing: `id:<class in snake_case>/<id>` |
| `tax:` | `https://ifp.example/taxonomy/` | one concept: `tax:<scheme>/<code>` |

A slash is not allowed inside a short Turtle name. Write it with a backslash:
`tax:sector-standin\/101010`. The address is the same.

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

### How many links a thing has

A shape can say which class a link must point to. It cannot say how many
links there must be: the contract has no check for that. This table says what
is meant. No check enforces it.*

| How many | Relations |
|---|---|
| Exactly one | `issuedBy`, `heldIn`, `holdsInstrument`, `exposureOf`, `toFactor`, `assesses`, `engagesWith`, `targets`, `restricts`, `givenBy`, `contactFor`, `hasPortfolio`, `hasMandatePortfolio`, `domiciledIn` |
| At most one at a time | `classifiedAs`, `benchmarkedAgainst`, `excludesSector`, `ledBy`; `partOfSector` and `partOfTopic` (exactly one below level 1, none at level 1) |
| Any number | `listedOn`, `governedBy`, `subjectTo`, `suppliesTo`, `peerOf`, `sensitiveTo`, `holdsRoleAt`, `concernsTopic` |

A data-product mapping should use `resolve: must_exist` for the links in the
first row. A row whose other end is missing is then rejected.*

Two more limits of a link:

- A link is known by its two ends. Two things have at most one link of one
  relation at a time. So a person has one role link per issuer; two roles at
  one issuer are written in the one role title.
- A value on a link (a relation attribute) has a name and a type, and no
  other rule. A revenue share of 350 percent would pass.*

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

The 212 entries, by kind:

| Kind | Count | In the catalog list? |
|---|---|---|
| class | 28 (23 business, 5 platform) | yes |
| relation | 31 (28 business, 3 platform) | yes |
| property | 41 (32 business, 9 platform) | yes |
| concept | 74 | yes |
| relation attribute | 4 | no kind for it in the contract |
| mark (annotation property) | 13 | no |
| domain | 8 | no |
| core graph | 8 | no |
| scheme | 5 | no |

The catalog list of the contract (`generated-layout.md`, 7.11) knows the
first four kinds and has no field for other names. So 174 entries can reach
the catalog today; the 4 relation attributes ("revenue share", "role") and
all other names cannot. This is an open point for the compiler branch.

## 5. The stand-in taxonomies

The platform has no licence for any commercial taxonomy. Every scheme here is
invented. Its names are made up for this platform. The sector code form is
fixed by the demo-world contract and has the form of a licensed scheme's
codes; this is an open point for the owner (section 10).

| File | Scheme | Class of its concepts | Levels | Concepts | Entity id of a concept |
|---|---|---|---|---|---|
| `sector-standin.ttl` | sector | SectorNode | 3 (4 + 12 + 24) | 40 | `SEC-<code>` |
| `esg-standin.ttl` | ESG topic | EsgTopic | 2 (3 + 9) | 12 | `<code>` |
| `riskfactor-standin.ttl` | risk factor | RiskFactor | 1 | 8 | `FAC-<code>` |
| `regulation-standin.ttl` | regulation | Regulation | 1 | 6 | `REG-<code>` |
| `macro-standin.ttl` | macro indicator | MacroIndicator | 1 | 8 | `MAC-<code>` |

A concept becomes one entity of its class: the label becomes `ifp:name`, the
code becomes `ifp:code`, the level becomes `ifp:hierarchyLevel` (schemes with
levels only), and the parent becomes `ifp:partOfSector` or `ifp:partOfTopic`.
The domain of a concept is the domain of its class.*

Rules for these files:

- Every label starts with `Stand-in `.
- In a scheme with levels, a label is a letter-and-number key and nothing
  else: `Stand-in Sector A`, `Stand-in Group A1`, `Stand-in Industry A1a`,
  `Stand-in Pillar E`, `Stand-in Topic E1`. The check holds one form per
  level.
- Never copy a name, a code or the layout of a licensed scheme. The one place
  where a licensed scheme may be named is the value of `ifp:standInFor` on the
  scheme itself, and the check allows only the five values in use. A check
  searches every ontology file for scheme names and for category names.
- Every scheme carries `ifp:synthetic true`, `ifp:standInFor`,
  `ifp:conceptClass` and `ifp:levels`.
- Every concept carries a code (`skos:notation`), a label, a definition, its
  level, and its parent when it is below level 1.
- A sector code is two, four or six digits. A child code starts with the code
  of its parent.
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
   (a name, a type, a label and a definition).
5. **Write or reuse its value properties.** Each one is an
   `owl:DatatypeProperty` with a label, a definition, `ifp:domain`,
   `ifp:coreGraph` and `rdfs:range` (one of the six types). Do not use a name
   that the build keeps for itself, such as `id`, `walls`, `source`,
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
| SectorNode | name, code, hierarchyLevel | - |
| EsgAssessment | totalScore, assessmentDate | environmentScore, socialScore, governanceScore |
| EsgTopic | name, code, hierarchyLevel | - |
| Engagement | summary, engagementStatus | engagementDate |
| RiskFactor | name, code | - |
| FactorExposure | exposureValue | - |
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

## 10. Open points

For the owner:

- **Sector codes.** The stand-in sector codes are two digits per level in
  steps of ten (10, 1010, 101010), because `demo-world.md` plants ids such as
  `SEC-101010`. That is the code form of a licensed scheme, and many of these
  numbers are live codes there with another meaning.* The names are invented.
  A way out is a contract change: letter codes that follow the labels (A, A1,
  A1a, so `SEC-C2b` in place of `SEC-302020`).
- **The deny list.** The check for licensed content needs a list of what to
  look for. Scheme and owner names are held in plain text. Category names are
  held as hashes only (`tests/semantics/denylist.yaml`). A hash of a
  well-known name can be guessed. Whether such a list may be kept is the
  owner's call.
- **Five close FIBO matches** (section 8).*
- **The unit of a factor exposure.** No contract says what the number of
  `exposureValue` is. The closest reading is standard deviations of the
  factor.* The definition says nothing about the unit until this is
  confirmed.

Stated limits of this version:

- **One role per person and issuer.** The role is a plain link with a title,
  and a link is known by its two ends. A person who is both chair and chief
  executive of one issuer has one link; both roles go into the one title.
- **A regulation is a name and a code.** The area a rule applies in is only
  the start of its code (GL, EU, US). Nothing says what the rule obliges.
  The demo questions need only the name.
- **An amount without a currency** can still pass for a deal event. Its value
  and its currency are both optional.
- **No data product feeds `Employee` or `EsgTopic`** yet. So the relations
  `concernsTopic`, `ledBy` and `partOfTopic` have no rows. `Employee` exists
  because the test plan asks for a person class for employees. `EsgTopic`
  exists because the ESG stand-in scheme needs a class for its concepts.
- **The three scores of an ESG assessment** (environment, social, governance)
  are fixed property names. They repeat the three pillars of the scheme.

For later branches:

- The compiler is not written yet. The two checks that need it are skipped
  until branch 08 (see `TESTPLAN.md`).*
- `ifp.ttl` holds more than the platform terms that `generated-layout.md`,
  2.2, lists: the classes `OntologyDomain`, `CoreGraph` and `DataProduct`,
  the sixteen named domains and core graphs, and the mark `ifp:graphKind`.
  The compiler must not make a table for any class of `ifp.ttl`, and must
  not ask it for a domain or a core graph.*
- The glossary list of the contract has no kind for a relation attribute and
  no field for other names (section 4).
- The risk agent's contract needs `ifp:Mandate` and
  `ifp:hasMandatePortfolio` to reach "the mandate's portfolio". A fund and a
  mandate have a relation each to their portfolio.
- The kinds of time series (for example a closing price) have no term here.
  The series tables are described in the data model contract, not in the
  ontology.*
- Membership rows of real generators do not exist yet. The check for dated
  membership runs on sample rows; the data-products branch must run it on
  the rows its generator writes (`check_membership` in `semlib.py`).*
