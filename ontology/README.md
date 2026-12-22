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
                           and the platform terms (build, record facts, link)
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
| Relations | 27 |
| Value properties | 29 |
| Relation attributes | 4 |
| Class shapes | 23 (58 value rules, 27 relation rules) |
| Platform classes in `ifp.ttl` | 4 |
| Taxonomy concepts | 74 in 5 schemes |
| Glossary entries | 207 |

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

Every class, relation and value property names at least one core graph with
`ifp:coreGraph`.

| Core graph | Kind | Members |
|---|---|---|
| security_corporate | entity | Issuer, Instrument, Venue, SectorNode, DealEvent and their relations |
| fund_mandate_benchmark | entity | Fund, Mandate, Portfolio, Holding, MandateRestriction, Benchmark, Jurisdiction, Regulation |
| people_governance | entity | Person, Employee, the role relation |
| client | entity | Client, ClientContact, Mandate, MandateRestriction |
| risk_factor_exposure | analytical | RiskFactor, FactorExposure |
| esg_stewardship | analytical | EsgAssessment, EsgTopic, Engagement |
| supply_chain_peer | analytical | the relations `suppliesTo` and `peerOf` (no class of its own) |
| macro_linkages | analytical | MacroIndicator, the relation `sensitiveTo` |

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
3. **Platform terms live in `ifp.ttl`.** They describe builds, record facts and
   links. They belong to no domain and no core graph.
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

## 4. The glossary

There is no separate glossary file. The glossary is read from the ontology:

- `rdfs:label` - the one main name of a term (`skos:prefLabel` for a concept).
- `skos:altLabel` - other names that business people use.
- `skos:definition` - one or two plain sentences.

Every name, main or other, leads to exactly one term. Do not give two terms
the same name. A definition must not use prefixed names such as `ifp:name`,
and it must say more than the label does.

## 5. The stand-in taxonomies

The platform has no licence for any commercial taxonomy. Every scheme here is
invented. Its names, codes and layout are made up for this platform.

| File | Scheme | Class of its concepts | Levels | Concepts |
|---|---|---|---|---|
| `sector-standin.ttl` | sector | SectorNode | 3 (4 + 12 + 24) | 40 |
| `esg-standin.ttl` | ESG topic | EsgTopic | 2 (3 + 9) | 12 |
| `riskfactor-standin.ttl` | risk factor | RiskFactor | 1 | 8 |
| `regulation-standin.ttl` | regulation | Regulation | 1 | 6 |
| `macro-standin.ttl` | macro indicator | MacroIndicator | 1 | 8 |

Rules for these files:

- Every label starts with `Stand-in `.
- Never copy a name, a code or the layout of a licensed scheme. The one place
  where a licensed scheme may be named is the value of `ifp:standInFor` on the
  scheme itself. A check searches every ontology file for such names.
- Every scheme carries `ifp:synthetic true`, `ifp:standInFor`,
  `ifp:conceptClass` and `ifp:levels`.
- Every concept carries a code (`skos:notation`), a label, a definition, its
  level, and its parent when it is below level 1.
- A sector code is two, four or six digits. A child code starts with the code
  of its parent.

**Membership is dated.** A concept file does not say which issuer is in which
sector. That is data. It is carried by the relation `ifp:classifiedAs`
(Issuer to SectorNode), and every relation row has a from-date and a to-date.
An issuer that moves from one sector to another has two rows: the old one is
closed on the day the new one starts.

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
7. **Add test records.** Put at least one good record in
   `tests/semantics/fixtures/ontology/good/<domain>.ttl` and one bad record
   for each new rule in `bad/<domain>.ttl`. List each bad record in
   `bad/expected.yaml`.
8. **Run the checker** (next section). Fix what it reports.
9. **Raise the version** in `ifp.ttl` (`owl:versionInfo`) when the change is
   released.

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
Mandate, MandateRestriction, Jurisdiction, DealEvent. The reason for each is in
`tests/semantics/fixtures/ontology/fibo_verified.yaml`.

Some of these links are close matches, not exact ones. An ESG assessment is
linked to the general FIBO rating, and a benchmark to the FIBO reference
index. The ontology owner should confirm these two.*

## 9. Open points

- The compiler is not written yet. The two checks that need it are skipped
  until branch 08 (see `TESTPLAN.md`).*
- No data product feeds `Employee` or `EsgTopic` yet. `Employee` exists
  because the test plan asks for a person class for employees. `EsgTopic`
  exists because the ESG stand-in scheme needs a class for its concepts.
- The kinds of time series (for example a closing price) have no term here.
  The series tables are described in the data model contract, not in the
  ontology.*
