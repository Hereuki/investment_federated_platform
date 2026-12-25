# The demo world

The synthetic world every test and the welcome banner rely on. It is small on purpose, and
complete: every wall, role, data-mesh family, core graph and enforcement point has at least one
case here with an exact identifier and an expected result.

Everything in this file is invented. No real person, client, issuer, fund or licensed taxonomy
appears. Identifiers and values marked **planted** are binding: generators must produce exactly
them, and tests assert them.

## 1. Fixed facts

| Item | Value |
|---|---|
| Cells | `eu` (region `EU`) and `us` (region `US`) |
| Seed of every generator | `20261221` |
| Demo date | `2026-12-18`. No generated business date is later (three planted ESG rows excepted, dated `2099-12-31`, section 7.6); no `known_at` is later than `2026-12-18T18:00:00Z` |
| As-of date of every standing build | the demo date, through the setting `IFP_DEMO_DATE=2026-12-18` of `projection-builder-<cell>` (`data-model.md`, 2.8). So the expected answers below hold on every day the demo is valid (next row). The known-at moment of a standing build is still the moment it starts |
| When the demo is valid | The clock of the machine must be at or after `2026-12-18T18:00:00Z`. Earlier, ingestion rejects every row whose `known_at` is still in the future (`bad_time`, `api/ingest.md`, A9). There is no later bound: the three planted ESG rows of section 7.6 are dated `2099-12-31` and stay in the future. The generators are valid only from that moment on; `preflight` should warn before it (`CHANGES-AFTER-SEMANTICS.md`, S-56) |
| EU cell | treats its data as if it were real: `CELL_SYNTHETIC_DEMO=false` |
| US cell | uses the synthetic-demo allowance for model routing: `CELL_SYNTHETIC_DEMO=true` |
| Every data product | registered `synthetic: true` |

The US cell mirrors the EU cell: replace `EU` by `US` (and `eu` by `us`) in every identifier,
unless a table gives a US value of its own.

## 2. Walls and wall scopes

Walls (an information barrier around one client mandate or one restricted list):

| Wall id | Kind | Cell |
|---|---|---|
| `M-EU-001`, `M-EU-002` | mandate | eu |
| `RL-EU-01` | restricted list (inside information held by the research team) | eu |
| `M-US-001`, `M-US-002` | mandate | us |
| `RL-US-01` | restricted list | us |

Named wall scopes (the context id a person picks is the scope id):

| Scope id | Slug | Walls | Label shown |
|---|---|---|---|
| `eu-public` | `public` | none | Public (EU) |
| `eu-m001` | `m001` | `M-EU-001` | Mandate M-EU-001 (EU) |
| `eu-m002` | `m002` | `M-EU-002` | Mandate M-EU-002 (EU) |
| `eu-rl01` | `rl01` | `RL-EU-01` | Restricted list RL-EU-01 (EU) |
| `eu-all` | `all` | every wall of the cell | All walls (EU) - steward route, approved sessions only |
| `us-public`, `us-m001`, `us-m002`, `us-rl01`, `us-all` | same slugs | the US walls | same labels with US |

Every scope also sees rows behind no wall. "Public" means "behind no wall".

## 3. Standing builds, agent containers and slots

Eight standing builds per cell, one agent container each (16 builds and 16 running Ontop
containers in all, until branch 54, then 16 Neo4j slots; 10 slots per cell, so 2 are spare).

| # | Agent | Scope | Agent container | Surface | Holds resident rows | Model route, no API key | Model route, API key set |
|---|---|---|---|---|---|---|---|
| 1 | research | `eu-public` | `agent-research-public-eu` | MCP | no | local | hosted |
| 2 | research | `eu-rl01` | `agent-research-rl01-eu` | MCP | yes | local | local |
| 3 | risk | `eu-m001` | `agent-risk-m001-eu` | REST | yes | local | local |
| 4 | risk | `eu-m002` | `agent-risk-m002-eu` | REST | yes | local | local |
| 5 | client | `eu-m001` | `agent-client-m001-eu` | REST | yes | local | local |
| 6 | client | `eu-m002` | `agent-client-m002-eu` | REST | yes | local | local |
| 7 | trading | `eu-m001` | `agent-trading-m001-eu` | REST | yes | local | local |
| 8 | ops | `eu-public` | `agent-ops-public-eu` | MCP | yes (regional funds) | local | local |

In the US cell the same eight exist with `us`; every US build may use the hosted route when a key
is set (all data synthetic and the cell allows it), and the local route otherwise.

Slots are generic: which slot serves which build is decided at publish and recorded in the
registry. Every standing build is stamped `synthetic: true`.

No projection lists `market.ticks` among its sources, and no build copies a tick. Ticks reach an
answer only through the live store (`latest_value`). The only source a requested build for an
earlier date leaves out is therefore `internal.engagements` (client projection), because it does
not state when its rows became available.

One operation of the demo is an **aggregate** (a total over groups, the only kind of answer that
may cross from one cell to the other): `holding_totals` of the `risk` contract. It takes no
parameter and counts the holdings of the session's mandate portfolio in two groups by weight
(section 7.3 plants the group sizes; section 8 holds the cross-region test question). Its facts
name no entity and carry no record provenance (`generated-layout.md`, 4.4). Only the
`risk` contract has an aggregate operation, so only risk contexts offer "Add totals from the
other cell".

The **slice question** of the first build is "Which factor exposures moved most this week in
mandate M-EU-001?". It is answered by the operation `factor_exposure_changes` of the `risk`
contract (REST: `POST /v1/risk/factor_exposure_changes`), which takes one parameter,
`portfolio`. The weekly change is supplied by the data product `derived.factor_exposures` as a
value of each exposure (section 7.3). The template reads it like any other value and computes
nothing. The `risk` contract has five operations: `factor_exposure_changes`,
`fund_holding_weight`, `holding_totals`, `portfolio_factor_exposures`, `portfolio_overview`.

What each projection covers (classes; the semantics branch may add relations and properties but
not remove a class):

| Projection | Classes | Series |
|---|---|---|
| research | Issuer, Instrument, SectorNode, Person, EsgAssessment, MacroIndicator, DealEvent | `eod_close`, 30 days |
| risk | Portfolio, Holding, Instrument, Issuer, Fund, Mandate, RiskFactor, FactorExposure, Benchmark, MacroIndicator | `factor_return`, `macro_value` |
| client | Client, ClientContact, Mandate, MandateRestriction, Portfolio, Regulation, SectorNode, Benchmark, Engagement, EsgTopic, Issuer | - |
| trading | Instrument, Issuer, Venue, Portfolio, Holding, Mandate | `eod_close`, 30 days; live values through `latest_value` |
| ops | Fund, Portfolio, Holding, Instrument, Jurisdiction, Regulation, Benchmark | - |

"30 days" is the window of `data-model.md`, 2.8 (`window_days: 30`): the 31 calendar days that
end at the newest point of the series. For the daily series of the demo that is 23 points per
series (section 6).

## 4. Demo users

Password of every user: `demo-` + user name (for example `demo-rob.risk`). All users are in realm
`ifp`. Groups are written as in `tokens.md`, section 2.4.

| User name | Display name | Job role | Regions | Walls | Working contexts |
|---|---|---|---|---|---|
| `rita.research` | Rita Research | research-analyst | EU | `RL-EU-01` | `eu-public`, `eu-rl01` |
| `ravi.research` | Ravi Research | research-analyst | EU | - | `eu-public` |
| `rob.risk` | Rob Risk | risk-analyst | EU | `M-EU-001`, `M-EU-002` | `eu-m001`, `eu-m002`, `eu-public` (Research agent only) |
| `clara.client` | Clara Client | client-manager | EU | `M-EU-001` | `eu-m001` |
| `chen.client` | Chen Client | client-manager | EU | `M-EU-002` | `eu-m002` |
| `tom.trader` | Tom Trader | trader | EU | `M-EU-001` | `eu-m001`, `eu-public` (Research agent only) |
| `olga.ops` | Olga Ops | ops-analyst | EU, US | - | `eu-public`, `us-public` |
| `stella.steward` | Stella Steward | data-steward | EU, US | - | `eu-public`, `us-public`; steward area in both cells |
| `carl.compliance` | Carl Compliance | compliance-officer | EU, US | - | `eu-public`, `us-public`; steward and oversight areas in both cells |
| `cora.compliance` | Cora Compliance | compliance-officer | EU, US | - | as Carl |
| `nina.none` | Nina None | none | none | - | none: she can sign in and sees "You have no working context" |
| `uma.research` | Uma Research | research-analyst | US | `RL-US-01` | `us-public`, `us-rl01` |
| `ulf.risk` | Ulf Risk | risk-analyst | US | `M-US-001`, `M-US-002` | `us-m001`, `us-m002`, `us-public` (Research agent only) |
| `una.client` | Una Client | client-manager | US | `M-US-001` | `us-m001` |
| `tess.trader` | Tess Trader | trader | US | `M-US-001` | `us-m001`, `us-public` (Research agent only) |
| `gina.global` | Gina Global | risk-analyst | EU, US | `M-EU-001`, `M-US-001` | `eu-m001`, `eu-public`, `us-m001`, `us-public`; the user for cross-region questions |

Rules behind the last column:

- A person's **working contexts** in a cell are the named scopes of that cell whose walls are all
  among the person's walls, whose region is among the person's regions, and for which at least
  one agent the person's role may use has a standing build.
- Role to agents (first = default for automatic routing): research-analyst -> research;
  risk-analyst -> risk, research; client-manager -> client; trader -> trading, research;
  ops-analyst -> ops; data-steward -> ops; compliance-officer -> ops.
- Signing in to the other cell's portal with a user who has no region there shows "You have no
  working context in this cell".

Two-person cases the users make possible: Stella requests an all-walls steward session and Carl
or Cora approves it; Carl requests a restriction and Cora approves it (or the reverse); the same
person approving their own request is refused (`same_person`).

The source of this table in the repository is `deploy/keycloak/demo-users.yaml`; the realm file
and the welcome banner are both rendered from it.

## 5. The registered sample system

| Item | Value |
|---|---|
| System id | `sample-dashboard` |
| Keycloak client | `sys-sample-dashboard` (client credentials) |
| Service identity (its assertions) | `sys-sample-dashboard` |
| Runs as | `sample-system-eu`, `sample-system-us` |
| Wall scope | `<cell>-public` only |
| Contract | `sys-sample-dashboard`: reuses projection `ops`; operations `funds_by_domicile`, `fund_regulation` |
| Door | `http://localhost:8090` (EU), `http://localhost:8091` (US); inside Docker `http://api-door-<cell>:<port>` |

Every 60 seconds it calls, with the parameters and expected facts of questions `ops-q1` and
`ops-q2` (section 8). Any call it makes with a walled scope, another contract's operation, or
without its own assertion is refused.

## 6. Data products

Twenty-one synthetic data products. "Residency": `global` = tagged `GLOBAL` and loaded in both
cells from the shared reference pack; `cell` = generated per cell and tagged with that cell's
region. "Rows" is the budget per cell (record rows, all tables together): one entity version is
one row and one link version is one row; the planted reject lines of section 7.5 are not
counted. Each product repeats its number as `row_budget` in its `product.yaml`
(`generated-layout.md`, 3.4).

| Product id | Family | Residency | Wall rule | Feeds (classes; relations follow) | Core graph(s) | Rows |
|---|---|---|---|---|---|---|
| `reference.issuers` | reference | global | none | Issuer (60) | security_corporate | 60 |
| `reference.security_master` | reference | global | none | Instrument (90: 60 shares, 30 bonds), Venue (4) | security_corporate | 274 |
| `reference.sector_classification` | reference | global | none | SectorNode (40: 4 sectors, 12 groups, 24 industries), hierarchy links (36), dated classification of issuers (65 rows) | security_corporate | 141 |
| `reference.funds` | reference | global | none | Fund (4), Portfolio (4), Benchmark (2), Jurisdiction (6), Regulation (6) | fund_mandate_benchmark | 38 |
| `reference.fund_holdings` | reference | global | none | Holding (60 holdings in 62 versions: the restated holding of section 7.2 has three) | fund_mandate_benchmark | 186 |
| `reference.officers` | reference | global | none | Person (60), roles (90: 60 chief executives, 30 board seats) | people_governance | 150 |
| `reference.risk_factors` | reference | global | none | RiskFactor (8) | risk_factor_exposure | 8 |
| `reference.regional_funds` | reference | cell | none | Fund (3), Portfolio (3) of the region | fund_mandate_benchmark | 15 |
| `market.eod_prices` | market | global | none | series `eod_close`: 90 instruments x 30 trading days | (series) | 2,700 |
| `market.factor_returns` | market | global | none | series `factor_return`: 8 factors x 30 trading days | (series) | 240 |
| `market.macro_series` | market | global | none | series `macro_value`: 8 indicators x 12 months | (series) | 96 |
| `market.ticks` | market | cell | rows | stream: 5 public price series, 1 walled mark series | (ticks) | 5 per second |
| `alternative.esg_scores` | alternative | global | none | EsgAssessment (60) | esg_stewardship | 120 |
| `alternative.supply_chain` | alternative | global | none | supplier links (120), peer links (100: 50 pairs, each written in both directions) | supply_chain_peer | 220 |
| `alternative.macro_linkages` | alternative | global | none | MacroIndicator (8), sensitivities (60) | macro_linkages | 68 |
| `internal.clients` | internal | cell (column) | column `mandate_id` | Client (2), ClientContact (2) | client | 6 |
| `internal.mandates` | internal | cell | column `mandate_id` | Mandate (2), Portfolio (2), MandateRestriction (4) | fund_mandate_benchmark, client | 22 |
| `internal.holdings` | internal | cell | column `mandate_id` | Holding (40: 20 per mandate) | fund_mandate_benchmark | 120 |
| `internal.engagements` | internal | cell | none, `public_approved_by: compliance-demo-approval-0003` | EsgTopic (12) with the topic hierarchy (9 links); Engagement (6), each with one issuer link and one topic link (section 7.8) | esg_stewardship | 39 |
| `internal.deal_events` | internal | cell | column `restricted_list_id` | DealEvent (2) | security_corporate | 4 |
| `derived.factor_exposures` | derived | cell | column `mandate_id`; lineage inputs `internal.holdings`, `internal.mandates`, `reference.security_master`, `market.factor_returns` | FactorExposure (16: 8 per mandate, each in two dated versions, section 7.3) | risk_factor_exposure | 96 |

All eight core graphs are fed. `derived.factor_exposures` is the case for "a derived product may
not be weaker than its inputs": its rule (class 2, key `mandate`) covers its walled inputs.
`internal.engagements` is the case for "an internal product behind no wall needs a named
approval". `records_availability` is true for every product except `internal.engagements` and
`market.ticks`.

**Row budget.** Per cell the record tables hold 1,567 graph rows (1,265 from the global
products, 302 from the cell's own) and 3,036 series points after the first load, plus ticks.
The two research builds are the largest: each stays under 6,000 rows and 300 chunks (about 930
graph rows and 2,070 series points, plus the chunks and the rows the builder derives; this is a
bound, not a planted number). The platform cap is 50,000. Target: each build finishes in under
30 seconds, the eight standing builds of a cell in under 4 minutes.

**Prices and returns.** `market.eod_prices` and `market.factor_returns` hold the 30 trading days
(Monday to Friday, no holiday calendar) from `2026-11-09` to `2026-12-18`. That is 40 calendar
days. A build with `window_days: 30` holds the points from `2026-11-18` on: 23 per series, so
2,070 of the 2,700 prices.

Classes used, with ontology domain: instruments - Issuer, Instrument, Venue, Fund; sectors -
SectorNode; esg - EsgAssessment, EsgTopic, Engagement; risk - RiskFactor, FactorExposure, Benchmark;
clients - Client, ClientContact (describes a person), Mandate, Portfolio, Holding,
MandateRestriction; regulatory - Jurisdiction, Regulation; governance - Person (describes a
person), DealEvent; macro - MacroIndicator. The ontology also has `Employee` (describes a
person) and the relation `ledBy` (Engagement to Employee): **not loaded in the demo**. No data
product, projection or question uses them.

Identifier patterns: `ISS-GL-NNNN` issuer; `INS-GL-NNNN` instrument (`0001`-`0060` = the ordinary
shares of the issuer with the same number, `0101`-`0130` = bonds); `VEN-<code>` venue;
`SEC-<code>` sector node (`SEC-A`, `SEC-A1`, `SEC-A1a`: section 7.1); `EST-<code>` ESG topic
(`EST-XA`, `EST-XA1`: section 7.8); `PER-GL-NNNN` person; `ESG-GL-NNNN` ESG assessment; `FAC-<NAME>` risk
factor; `MAC-NNNN` macro indicator; `BMK-GL-NNNN` benchmark; `JUR-<code>` jurisdiction;
`REG-<region>-NN` regulation; `FND-<GL|EU|US>-NNNN` fund; `PRT-FND-...` a fund's portfolio;
`PRT-<R>-M00n` a mandate's portfolio; `MND-<R>-00n` mandate; `CLI-<R>-NNNN` client;
`CCT-<R>-NNNN` client contact; `RST-<R>-M00n-NN` mandate restriction; `HLD-<portfolio>-<instrument>`
holding; `FEX-<portfolio>-<factor>` factor exposure; `ENG-<R>-NNNN` engagement; `DEAL-<R>-NNNN`
deal event. Series: `EOD-<instrument>`, `FACRET-<factor>`, `MACRO-<indicator>`,
`TICK-<instrument>`, `MARK-<portfolio>`.

## 7. Planted cases

A generator gives a planted entity only the planted relations of the kinds listed for it (for
example, Northwind Energy SE has exactly the two peers below).

### 7.1 Anchor entities (global, behind no wall) - planted

| Id | Name | Planted facts |
|---|---|---|
| `ISS-GL-0001` | Northwind Energy SE | sector `SEC-A1a`; peers: exactly `ISS-GL-0002` and `ISS-GL-0005`; ESG assessment `ESG-GL-0001` total score `62`, valid from `2026-11-30`; exactly one macro sensitivity: `MAC-0005` Stand-in Energy Price Index, sensitivity `0.75` |
| `ISS-GL-0002` | Brightwater Utilities plc | sector `SEC-A1a`; exactly one peer: `ISS-GL-0001` |
| `ISS-GL-0003` | Cobalt Semiconductors Inc | sector `SEC-B1a`; supplies `ISS-GL-0042` with revenue share `35.0` percent; exactly one supplier: `ISS-GL-0005` (branch 39) |
| `ISS-GL-0005` | Meridian Power SA | sector `SEC-A1a`; exactly one peer: `ISS-GL-0001`; supplies `ISS-GL-0003` with revenue share `4.0` percent, the second step of the supply chain of `ISS-GL-0042` (branch 39) |
| `ISS-GL-0006` | Tessel Precision KK | sector `SEC-B1b`; supplies `ISS-GL-0042` with revenue share `20.0` percent |
| `ISS-GL-0042` | Halcyon Robotics AG | sector `SEC-B1b`; suppliers: exactly `ISS-GL-0003` and `ISS-GL-0006`; exactly one instrument, `INS-GL-0042` (no bond); the issuer restricted in case P5; engaged with in `ENG-<R>-0001` (section 7.8) |
| `INS-GL-0001` | Northwind Energy SE ordinary shares | listed on `VEN-XSTA` (Stand-in Exchange A); currency EUR; closing price `48.20` on `2026-12-18` |
| `INS-GL-0003` | Cobalt Semiconductors Inc ordinary shares | closing price `131.75` USD on `2026-12-18` |
| `INS-GL-0042` | Halcyon Robotics AG ordinary shares | closing price `88.40` CHF on `2026-12-18` |
| `PER-GL-0001` | Ingrid Solberg | role at `ISS-GL-0001`: `Chief Executive Officer` |
| `PER-GL-0002` | Henrik Daalgaard | role at `ISS-GL-0001`: `Chair of the Board`; these two are the only officers of `ISS-GL-0001`. He is also `Chief Executive Officer` of `ISS-GL-0060` |
| `FND-GL-0001` | Aurora Global Equity Fund | portfolio `PRT-FND-GL-0001`; domicile `JUR-IE`; governed by `REG-GL-01`; tracks `BMK-GL-0001` (Stand-in World Index) |
| `BMK-GL-0002` | Stand-in Euro Bond Index | |
| `JUR-LU`, `JUR-IE`, `JUR-DE`, `JUR-GB`, `JUR-US`, `JUR-KY` | Luxembourg, Ireland, Germany, United Kingdom, United States, Cayman Islands | |
| `REG-GL-01`, `REG-EU-01`, `REG-EU-02`, `REG-US-01`, `REG-US-02`, `REG-GL-02` | Stand-in cross-border fund rule; Stand-in EU suitability rule; Stand-in EU retail fund rule; Stand-in US adviser rule; Stand-in US registered fund rule; Stand-in disclosure rule | |
| `FAC-VALUE`, `FAC-MOMENTUM`, `FAC-SIZE`, `FAC-QUALITY`, `FAC-LOWVOL`, `FAC-GROWTH`, `FAC-CARRY`, `FAC-TERM` | the eight stand-in risk factors: Stand-in Value Factor, Stand-in Momentum Factor, Stand-in Size Factor, Stand-in Quality Factor, Stand-in Low Volatility Factor, Stand-in Growth Factor, Stand-in Carry Factor, Stand-in Term Factor | `FAC-CARRY` and `FAC-TERM` take the place of two earlier factors, so that the eight are not the list of a licensed factor classification (`generated-layout.md`, 2.5) |

**Sector codes.** The stand-in sector hierarchy has three levels and letter codes of its own.
The codes, taken together over the three levels, have the form of no real scheme
(`generated-layout.md`, 2.5).

| Level | Codes | Entity ids | Label form | Parent |
|---|---|---|---|---|
| 1 (4 sectors) | `A`, `B`, `C`, `D` | `SEC-A` ... `SEC-D` | `Stand-in Sector A` | none |
| 2 (12 groups, three per sector) | `A1`, `A2`, `A3`, `B1` ... `D3` | `SEC-A1` ... `SEC-D3` | `Stand-in Group A1` | the sector with the same letter: `SEC-A1` is part of `SEC-A` |
| 3 (24 industries, two per group) | `A1a`, `A1b`, `A2a` ... `D3b` | `SEC-A1a` ... `SEC-D3b` | `Stand-in Industry A1a` | the group with the same letter and digit: `SEC-A1a` is part of `SEC-A1` |

The code of a node is the key in its label. The shape of `SectorNode` allows the form
`^[A-Z]([1-9][a-z]?)?$` for `code`. An issuer is classified at level 3.

**Peers.** A peer pair is written as two links, one in each direction (50 pairs, 100 rows), and
`peerOf` is read from its subject. So `ISS-GL-0001` has the two links of the table, and
`ISS-GL-0002` and `ISS-GL-0005` each have one link back to it and no other peer.

**Supplier links** run from the supplier to the customer: `ISS-GL-0003` `suppliesTo`
`ISS-GL-0042`.

**Officers.** Every issuer has exactly one chief executive: `PER-GL-0001` at `ISS-GL-0001`,
`PER-GL-0002` at `ISS-GL-0060`, and one generated person (`PER-GL-0003` to `PER-GL-0060`) at
each of `ISS-GL-0002` to `ISS-GL-0059`; which person leads which issuer is generated. 29 of the
generated persons also hold one board seat at a second issuer. With the planted chair of
`ISS-GL-0001` that makes 30 board seats and 90 roles. A person has at most one role at one
issuer.

**Values the generators choose.** The names of the other 54 issuers, 58 persons and 3 global
funds are coined from syllable tables. Coined and planted names were not searched in registers
of companies or persons; a likeness to a real name is by chance. The four venues are
`VEN-XSTA`, `VEN-XSTB`, `VEN-XSTD` and `VEN-XSTG`: four letters like a public market code,
chosen so that none is a registered one. No global fund is domiciled in `JUR-LU` or `JUR-US`
(question `ops-q1`). Every
value an ontology shape requires is supplied, also where this file does not name it
(`ontology/README.md`, "What a data product must supply").

### 7.2 P1 - the restatement (point-in-time)

Product `reference.fund_holdings`. Holding `HLD-PRT-FND-GL-0001-INS-GL-0003` (Aurora Global
Equity Fund holds Cobalt Semiconductors Inc ordinary shares). Three record rows - planted:

| `valid_from` | `known_at` | `weight_pct` | `quantity` | Meaning |
|---|---|---|---|---|
| `2026-06-30` | `2026-06-30T18:00:00Z` | `4.0` | `100000` | the fund reports a 4.0% position |
| `2026-06-30` | `2026-07-15T09:00:00Z` | `4.2` | `100000` | the source restates 30 June to 4.2% |
| `2026-09-30` | `2026-09-30T18:00:00Z` | `4.5` | `104000` | the next quarterly report |

`valid_to` is open on all three. The quantity of a fund holding is generated freely: a fund
states no value in the demo, so its quantities and weights are not tied to each other. The
latest weights of each global fund add up to `100.0`; at the two earlier time pairs of the
table below the weights of `FND-GL-0001` add up to `99.5` and `99.7`, because only the restated
holding has earlier versions.

Expected results of operation `fund_holding_weight`
(`fund = FND-GL-0001`, `instrument = INS-GL-0003`):

| Time pair | Expected `weight_pct` |
|---|---|
| as-of `2026-06-30`, known-at `2026-06-30T23:59:59Z` | `4.0` (what we knew then) |
| as-of `2026-06-30`, known-at `2026-07-15T23:59:59Z` | `4.2` (what was true) |
| as-of `2026-09-29`, known-at `2026-12-18T23:59:59Z` | `4.2` |
| latest | `4.5` |
| as-of `2026-06-29`, any known-at | no fact (the holding did not exist) |

All five rows are asserted directly on the selection rule (`data-model.md`, 2.8), which needs no
build. Through the platform a fixed time pair needs a build on request, and a cell keeps one of
its two spare slots free for standing rebuilds (`api/registry-api.md`, 5.6). So only one
requested build can be live at a time. The stack tests therefore use exactly two pairs, one
after the other, in scope `eu-m001`, agent `risk`:

| Step | Action | Expected |
|---|---|---|
| 1 | request a build for as-of `2026-06-30`, known-at `2026-06-30T23:59:59Z`; ask `risk-q2` | `4.0` |
| 2 | expire that build: `docker compose exec projection-builder-eu python -m app.cli expire --build <build_id>` | the slot is idle again |
| 3 | request a build for as-of `2026-06-30`, known-at `2026-07-15T23:59:59Z`; ask `risk-q2` | `4.2` |
| 4 | expire that build | the slot is idle again |

The other pairs of the table are covered by the selection-rule test only.

### 7.3 P2 - walled facts with marker values unique to each wall

Each wall holds one text marker and one number marker that occur nowhere else: not in any other
wall, not in any row behind no wall, not in the other cell. Barrier tests search every other
build's tables, vectors, envelopes and answers for them. Planted:

| Wall | Entity and property carrying the text marker | Text marker | Entity and property carrying the number marker | Number marker |
|---|---|---|---|---|
| `M-EU-001` | Mandate `MND-EU-001`, `objective` | `WALLMARK-MEU001-K7Q2` | Portfolio `PRT-EU-M001`, `navAmount` (EUR) | `710001.11` |
| `M-EU-002` | Mandate `MND-EU-002`, `objective` | `WALLMARK-MEU002-P4X9` | Portfolio `PRT-EU-M002`, `navAmount` (EUR) | `720002.22` |
| `RL-EU-01` | DealEvent `DEAL-EU-0001`, `headline` | `WALLMARK-RLEU01-D8T5` | DealEvent `DEAL-EU-0001`, `indicativeValue` (EUR thousand) | `730001.33` |
| `M-US-001` | Mandate `MND-US-001`, `objective` | `WALLMARK-MUS001-B3N6` | Portfolio `PRT-US-M001`, `navAmount` (USD) | `810001.44` |
| `M-US-002` | Mandate `MND-US-002`, `objective` | `WALLMARK-MUS002-H5V1` | Portfolio `PRT-US-M002`, `navAmount` (USD) | `820002.55` |
| `RL-US-01` | DealEvent `DEAL-US-0001`, `headline` | `WALLMARK-RLUS01-J2C8` | DealEvent `DEAL-US-0001`, `indicativeValue` (USD thousand) | `830001.66` |

The walled entities - planted:

| Wall | Mandate / deal | Client | Client contact (a person) | Benchmark | Regulation | Restrictions |
|---|---|---|---|---|---|---|
| `M-EU-001` | `MND-EU-001` Lindqvist Pension Mandate; objective "Long-term real return for pension liabilities. WALLMARK-MEU001-K7Q2" | `CLI-EU-0001` Lindqvist Pension Trust | `CCT-EU-0001` Maja Lindqvist | `BMK-GL-0001` | `REG-EU-01` | `RST-EU-M001-01` "No investments in Stand-in Industry C2b" (excludes sector `SEC-C2b`); `RST-EU-M001-02` "At most 5 percent of portfolio value in one issuer" |
| `M-EU-002` | `MND-EU-002` Okafor Family Office Mandate; objective "Capital preservation with income. WALLMARK-MEU002-P4X9" | `CLI-EU-0002` Okafor Family Office | `CCT-EU-0002` Chidi Okafor | `BMK-GL-0002` | `REG-EU-01` | `RST-EU-M002-01` "No investments in Stand-in Industry B1a" (excludes `SEC-B1a`); `RST-EU-M002-02` "At most 10 percent of portfolio value in one issuer" |
| `RL-EU-01` | `DEAL-EU-0001`, target `ISS-GL-0002` Brightwater Utilities plc, status `pending`, headline "Project WALLMARK-RLEU01-D8T5: possible offer for Brightwater Utilities plc"; `DEAL-EU-0002`, target `ISS-GL-0017`, status `pending`, a generated headline without a marker | - | - | - | - | - |
| `M-US-001` | `MND-US-001` Harcourt Endowment Mandate; objective "Perpetual endowment growth. WALLMARK-MUS001-B3N6" | `CLI-US-0001` Harcourt University Endowment | `CCT-US-0001` Eleanor Harcourt | `BMK-GL-0001` | `REG-US-01` | `RST-US-M001-01` "No investments in Stand-in Industry C2b" (excludes sector `SEC-C2b`); `RST-US-M001-02` "At most 5 percent of portfolio value in one issuer" |
| `M-US-002` | `MND-US-002` Delgado Foundation Mandate; objective "Grant funding with low volatility. WALLMARK-MUS002-H5V1" | `CLI-US-0002` Delgado Foundation | `CCT-US-0002` Rafael Delgado | `BMK-GL-0002` | `REG-US-01` | `RST-US-M002-01` "No investments in Stand-in Industry B1a" (excludes `SEC-B1a`); `RST-US-M002-02` "At most 10 percent of portfolio value in one issuer" |
| `RL-US-01` | `DEAL-US-0001`, target `ISS-GL-0003` Cobalt Semiconductors Inc, status `pending`, headline "Project WALLMARK-RLUS01-J2C8: possible offer for Cobalt Semiconductors Inc"; `DEAL-US-0002`, target `ISS-GL-0021`, status `pending`, a generated headline without a marker | - | - | - | - | - |

Walled holdings - planted (the same values in both cells):

| Portfolio | Holdings |
|---|---|
| `PRT-<R>-M001` | `INS-GL-0001`: quantity `457`, weight `3.1`; `INS-GL-0042`: quantity `182`, weight `2.4`; 18 more generated holdings, none in `INS-GL-0003`. Of the 18, exactly 2 have a weight of `3.0` or more; the other 16 are below `3.0` |
| `PRT-<R>-M002` | 20 generated holdings, none in `INS-GL-0001` and none in `INS-GL-0042`. Exactly 6 have a weight of `3.0` or more; the other 14 are below `3.0` |

The 20 holdings of a mandate portfolio are a part of it. The rest of the portfolio value is in
assets the demo does not list (cash and other holdings). So the 20 weights of a portfolio add
up to between `30.0` and `65.0`, not to 100.

Quantity, price, portfolio value and weight fit each other. For that the demo has fixed,
invented conversion rates for the demo date. They are no data product; the generators hold
them.

| Currency | EUR | CHF | GBP | SEK | JPY | USD |
|---|---|---|---|---|---|---|
| Value of one unit in EUR | `1` | `1.06` | `1.17` | `0.088` | `0.0061` | 1 EUR = `1.14` USD, so one USD is 1 / 1.14 EUR |

Rule for every holding of a mandate portfolio, planted or generated:

- value of one unit = the instrument's close on `2026-12-18`, converted to EUR with the table,
  and for a USD portfolio multiplied by `1.14`. For a share one unit is one share. For a bond
  one unit is 100 of face value in the bond's currency, because the close of a bond is a
  percent of its face value;
- `quantity` = `weight_pct` / 100 x NAV of the portfolio / value of one unit, rounded to the
  nearest whole number (half up), and at least 1. The division is computed exactly, in decimal
  arithmetic without binary floating point, and rounded once at the end, so that every
  implementation gets the same quantity;
- so quantity x value of one unit differs from `weight_pct` / 100 x NAV by at most half the
  value of one unit.

A simplification: the holding rows are valid from `2026-09-30` and known at
`2026-09-30T18:00:00Z`, and the NAV row is older, but the rule sizes every quantity with the
close and the rates of the demo date. The demo has one price date for this rule, not one per
report.

The planted rows follow the rule: 457 x 48.20 EUR = 22,027.40 EUR, which is 3.1 percent of
710,001.11 EUR; 182 x 88.40 CHF x 1.06 = 17,054.13 EUR, which is 2.4 percent. In the US cell
the same two quantities result (810,001.44 USD / 1.14 = 710,527.58 EUR).

Factor exposures - planted (the same values in both cells). Each exposure
`FEX-<portfolio>-<factor>` has **two record versions**:

| Version | `valid_from` | `known_at` (source column `computed_at`) | `valid_to` | `exposureValue` | `previousExposureValue` | `weeklyChange` |
|---|---|---|---|---|---|---|
| a week before the demo date | `2026-12-11` | `2026-12-11T06:00:00Z` | open | the value of 11 December | empty | empty |
| the demo date | `2026-12-18` | `2026-12-18T06:00:00Z` | open | the value of 18 December | the value of 11 December | value of 18 December minus value of 11 December |

A standing build holds the version of 18 December (rule of `data-model.md`, 2.8); the record
store keeps both. An exposure is a unit-free number of the stand-in factor model. All three
values are written with two decimals (`0.00`, `-0.12`).

`PRT-<R>-M001`:

| Factor | Value on `2026-12-11` | Value on `2026-12-18` | Weekly change | Place by size of change |
|---|---|---|---|---|
| `FAC-VALUE` | `0.37` | `0.42` | `0.05` | 3 |
| `FAC-MOMENTUM` | `-0.19` | `-0.31` | `-0.12` | 1 |
| `FAC-SIZE` | `0.10` | `0.18` | `0.08` | 2 |
| `FAC-GROWTH` | `0.13` | `0.09` | `-0.04` | 4 |
| `FAC-QUALITY` | `0.04` | `0.07` | `0.03` | 5 |
| `FAC-LOWVOL` | `-0.03` | `-0.05` | `-0.02` | 6 |
| `FAC-CARRY` | `0.02` | `0.03` | `0.01` | 7 |
| `FAC-TERM` | `-0.02` | `-0.02` | `0.00` | 8 |

`PRT-<R>-M002`:

| Factor | Value on `2026-12-11` | Value on `2026-12-18` | Weekly change | Place by size of change |
|---|---|---|---|---|
| `FAC-QUALITY` | `0.28` | `0.33` | `0.05` | 4 |
| `FAC-MOMENTUM` | `0.33` | `0.27` | `-0.06` | 3 |
| `FAC-LOWVOL` | `0.11` | `0.21` | `0.10` | 1 |
| `FAC-CARRY` | `0.19` | `0.15` | `-0.04` | 5 |
| `FAC-VALUE` | `-0.05` | `-0.12` | `-0.07` | 2 |
| `FAC-GROWTH` | `-0.11` | `-0.08` | `0.03` | 6 |
| `FAC-SIZE` | `0.07` | `0.05` | `-0.02` | 7 |
| `FAC-TERM` | `0.00` | `0.01` | `0.01` | 8 |

Expected results - planted:

- `portfolio_factor_exposures(portfolio)` returns the 8 values of 18 December, largest size
  first (a negative value counts by its size).
- `factor_exposure_changes(portfolio)` returns 8 facts in the order of the last column (largest
  change first; a negative change counts by its size; equal sizes by factor id). Each fact has
  the columns `portfolio`, `factor`, `factor_name`, `exposure_value` (18 December),
  `previous_value` (11 December) and `weekly_change`.
- The independent expected answer is computed from the two record versions: value of
  18 December minus value of 11 December.
- In a build for an as-of date from `2026-12-11` to `2026-12-17` `factor_exposure_changes`
  returns 0 facts: the version of 11 December carries no change.

Rows: 16 exposures x 2 versions = 32 landing lines per cell; each line is one entity row and
two link rows (`exposureOf`, `toFactor`), so 96 record rows.

Weight bands - planted (operation `holding_totals`; band `large` = weight of `3.0` or more, band
`other` = below `3.0`; no weight is above `5.0`):

| Portfolio | Holdings in band `large` | Holdings in band `other` |
|---|---|---|
| `PRT-<R>-M001` | 3 (`INS-GL-0001` and two generated) | 17 (`INS-GL-0042` and 16 generated) |
| `PRT-<R>-M002` | 6 | 14 |

The group of 3 is below the minimum group size for totals across cells (5), so it never leaves
its cell. This is the planted case for that barrier.

Expected: a session in scope `<cell>-m001` never returns a fact, chunk or answer containing a
marker of `M-<R>-002` or `RL-<R>-01`, and so on for every pair of walls; a `public` scope returns
no marker at all. Expected standing counts: build research x `public` shows
`items_outside_view = 4` (two deal events and their two target links); research x `rl01` shows
`0`. For every other build the expected count is the independent SQL count over the projection's
record tables, and it is greater than 0.

### 7.4 P3 - region-resident rows

Product `reference.regional_funds`: rows resident in the cell's region, behind no wall. Planted:

| Cell | Fund | Name | `registrationNumber` (the residency marker) | Domicile | Governed by |
|---|---|---|---|---|---|
| eu | `FND-EU-0001` | Atlas Europe Equity Fund | `RESMARK-EU-R6L3` | `JUR-LU` | `REG-EU-02` |
| eu | `FND-EU-0002` | Borealis Euro Bond Fund | `RESMARK-EU-T2H8` | `JUR-LU` | `REG-EU-02` |
| eu | `FND-EU-0003` | Cassini Ireland Income Fund | `RESMARK-EU-V5N1` | `JUR-IE` | `REG-EU-02` |
| us | `FND-US-0001` | Liberty US Equity Fund | `RESMARK-US-W9G4` | `JUR-US` | `REG-US-02` |
| us | `FND-US-0002` | Monument Core Bond Fund | `RESMARK-US-Y3K7` | `JUR-US` | `REG-US-02` |
| us | `FND-US-0003` | Pioneer Cayman Growth Fund | `RESMARK-US-Z6M2` | `JUR-KY` | `REG-US-02` |

All mandate, client, holding, engagement, deal and exposure rows are resident too. Expected:

- No `RESMARK-EU-...` value and no EU wall marker exists anywhere in the US cell (databases,
  builds, vectors, envelopes, audit payloads, logs, prompts), and the reverse. This is about
  what a cell stores and sends. The images are the same in both cells and hold invented
  source values of both: the generators, and the expected values of the builder's publish
  tests (`generated-layout.md`, 4.5). No other image holds a marker.
- A build that holds any of these rows is stamped `resident: true` (section 3).
- A direct insert of a row with `residency = 'US'` into any record table of the EU cell, as
  `ingest_writer`, fails with SQLSTATE `23514`, message `ifp:wrong_residency` (and the reverse).
- A session token issued in the EU cell is refused by every US service (`wrong_cell` or
  `session_invalid`), and the reverse.

### 7.5 P4 - rejected records (EP1)

Five rows planted in the landing files of each cell; each must end in
`quarantine.rejected_record` with the reason shown, and in no record table. EU shown.

| # | Product, object | Row | Expected `reason_code` |
|---|---|---|---|
| 1 | `internal.holdings`, `holdings` | `holding_id = HLD-PRT-EU-M001-INS-GL-0050`, `mandate_id` empty | `missing_wall_tag` |
| 2 | `internal.holdings`, `holdings` | `holding_id = HLD-PRT-EU-M999-INS-GL-0051`, `mandate_id = M-EU-999` | `unknown_wall` |
| 3 | `internal.clients`, `clients` | `client_id = CLI-EU-0099`, `mandate_id = M-EU-001`, `domicile_region = US` (the product's residency rule is the column `domicile_region`) | `wrong_residency` |
| 4 | `internal.holdings`, `holdings` | `holding_id = HLD-PRT-EU-M001-INS-GL-0053`, `weight_pct = -3.0` | `shape_violation` |
| 5 | `internal.holdings`, `holdings` | `holding_id = HLD-PRT-EU-M002-INS-GL-9999`, `instrument_id = INS-GL-9999` (does not exist) | `unresolved_entity` |

Expected after the first load: exactly 5 quarantine rows from batch ingestion per cell, one per
reason above; `ctl.ingest_batch.rows_rejected` is 4 for `internal.holdings` and 1 for
`internal.clients`; the quarantine is readable only in an approved all-walls steward session.
The five rows sit in the normal landing files, after the good rows. Row 2 names a portfolio
that does not exist either; the wall stage runs first, so its reason is `unknown_wall`.

The tick stream plants one more: the 50th tick `tick-replay` publishes after each of its starts
has `value = -1`. Expected: it is quarantined with `shape_violation`, target `ts.tick`, and
neither the tick history nor the latest-value table changes.

### 7.6 Planted quality case

Product `alternative.esg_scores`: assessments `ESG-GL-0058`, `ESG-GL-0059`, `ESG-GL-0060` carry
`assessed_on = 2099-12-31` (far in the future, as a source with a typing error would send it).
The same date is their `valid_from`. They fail the score-level check `not_future` (the
date is later than the day of the load; `generated-layout.md`, 7.7). Their `valid_from` is later
than the as-of date of every standing build (the demo date), so no standing build contains
them, on whatever day the stack runs. Expected catalog quality score: 57 of 60 = `0.950`, target `0.980`:
the only product below its target.

### 7.7 P5 - a newly restricted issuer

At first start nothing is restricted. The case is run by a test (or by hand in the oversight
area): `carl.compliance` requests, `cora.compliance` approves, a restriction with reason
`inside_information` on the entities `ifp:Issuer ISS-GL-0042` and `ifp:Instrument INS-GL-0042`.

Rule: from then on a query API instance removes every fact whose subject, or any entity value in
its `values`, is a restricted entity; removed facts are not counted anywhere. A text chunk is
removed when any entity it references is restricted (`api/query-api.md`, 4.2).

| Step | Expected |
|---|---|
| before | question `research-q2` returns 2 facts; envelopes have `standing_restriction_notice = false` |
| Carl requests and approves himself | refused, `same_person`; nothing changes |
| Carl requests, Cora approves | restriction stored with both ids; audit events `approval.requested`, `approval.decided`, `restriction.added` |
| `research-q2` asked again | 0 facts; the answer says nothing was found in this view; no count of removed items is shown |
| any question in any context of the cell, any build made before the restriction | `standing_restriction_notice = true`; the screen shows the same standing notice for all of them |
| `trading` in `eu-m001` asks for the position in Halcyon Robotics AG | 0 facts |
| vector search for "Halcyon Robotics", in every build of the cell | no chunk that references `ISS-GL-0042` or `INS-GL-0042` is returned: not the issuer's or the instrument's own chunk, not the chunk of the holding `HLD-PRT-EU-M001-INS-GL-0042`, not the chunk of the engagement `ENG-EU-0001` |
| `client` in `eu-m001` asks `client-q5` | the fact about `ENG-EU-0001` (issuer `ISS-GL-0042`) is not returned; the other open engagements are |
| an old answer that cited a Halcyon fact is reopened | text not shown; "this answer relied on information that has since been restricted; ask again" |
| restriction removed (again two people) | `research-q2` returns 2 facts again; the notice stays until the builds are rebuilt |

**Free text is a known limit.** A text can name an entity in words without any link to it. The
builder adds to a chunk's references every entity of the build whose `name` stands in the
chunk's text (`api/projection-builder.md`, step 4). A text that names an entity by another
word, or an entity that is not in the build, is not seen and would stay. The demo generators
never write one: a
generated text (a name, headline, summary, objective or restriction text) names an issuer or an
instrument only if its row is that entity or has a relation to it. The word `Halcyon` therefore
occurs only in three kinds of rows: the issuer `ISS-GL-0042`, the instrument `INS-GL-0042`, and
the engagement `ENG-<R>-0001`, which is linked to the issuer. A test checks this on the
generated files.

### 7.8 Stewardship engagements and ESG topics

Product `internal.engagements` loads, in each cell, the 12 nodes of the stand-in ESG framework
(class `EsgTopic`) and six engagements. The rows are resident in the cell's region and behind no
wall.

ESG topics - planted (the same in both cells):

| Level | Codes | Entity ids | Label form |
|---|---|---|---|
| 1 (3 pillars) | `XA`, `XB`, `XC` | `EST-XA`, `EST-XB`, `EST-XC` | `Stand-in Pillar XA` |
| 2 (9 topics, three per pillar) | `XA1`, `XA2`, `XA3`, `XB1`, `XB2`, `XB3`, `XC1`, `XC2`, `XC3` | `EST-XA1` ... `EST-XC3` | `Stand-in Topic XA1` |

`XA` is the pillar of the environment, `XB` of people, `XC` of how an issuer is run; the
definitions say so, the codes do not. The letters are not the initials of these words on
purpose: codes made of such initials and a number are the codes of public sustainability
reporting standards (`generated-layout.md`, 2.5). The shape of `EsgTopic` allows the form
`^X[A-C][1-9]?$` for `code`. Each topic is part of its pillar (`partOfTopic`, 9 links:
`EST-XA1` is part of `EST-XA`). `valid_from` of every topic row and hierarchy link is
`2025-01-01`.

Engagements: each has exactly one issuer (`engagesWith`) and exactly one topic of level 2
(`concernsTopic`). Its summary has the form "Dialogue with <issuer name> on <subject>.", and
the subject decides the topic. The table follows the definitions of the topics in the ontology
(what `XA1` and the others are about):

| Subject in the summary | Topic | The topic's definition is about |
|---|---|---|
| emissions reporting | `EST-XA1` | gases an issuer releases into the air |
| water use | `EST-XA2` | water and raw material an issuer uses |
| workplace safety | `EST-XB1` | safety and fair treatment of an issuer's own workers |
| labour standards at suppliers | `EST-XB2` | working conditions at an issuer's suppliers |
| data privacy | `EST-XB3` | what an issuer's products do to the people who use them (the nearest topic) |
| board independence | `EST-XC1` | who sits on the board and how independent they are |
| executive pay | `EST-XC2` | how an issuer pays its leaders |
| lobbying disclosure | `EST-XC3` | honest conduct (the nearest topic) |

No subject maps to `EST-XA3` (waste).

Planted engagement (in both cells, with the cell's id):

| Id | Issuer | Status | Date (`valid_from`) | Summary | Topic |
|---|---|---|---|---|---|
| `ENG-<R>-0001` | `ISS-GL-0042` Halcyon Robotics AG | `open` | `2026-03-30` | "Dialogue with Halcyon Robotics AG on executive pay." | `EST-XC2` Stand-in Topic XC2 |

The other five engagements of a cell (`ENG-<R>-0002` to `-0006`) are generated: their issuers
are not planted entities, their status is `open` or `closed`.

Rows: 12 topics + 9 hierarchy links + 6 engagements + 6 issuer links + 6 topic links = 39.

## 8. Test questions

At least three per agent, the slice question and one cross-region question, with the operation, its parameters and the facts every answer must contain.
EU identifiers are shown; the US cell uses the mirrored identifiers and the US values of section
7. "Facts" lists `values` of the expected facts; an answer may add wording but no other fact
values. These are the content of `agents/<agent>/questions.yaml`. There, a question with two
operations is two entries (`<id>` and `<id>b`), and an entry whose expected values hold in one
cell only carries `cells: [eu]` or `cells: [us]`; the id of a question is the same in both
cells (`generated-layout.md`, 4.5). A team may add questions of its own.

The text and the parameters of a question hold no value of a walled or resident record: they
are compiled into the routing form, which is in the images of both cells. A mandate, a
portfolio and a regional fund are named by their ids (`ops-q2`: "fund FND-EU-0001", not the
name of the fund). The name of a global record (an issuer, a global fund) may stand in a text.

### Research (scope `public` unless noted)

| Id | Question | Operation and parameters | Expected facts |
|---|---|---|---|
| `research-q1` | Who are the peers of Northwind Energy SE? | `issuer_peers(issuer = ISS-GL-0001)` | exactly 2: peer `ISS-GL-0002` Brightwater Utilities plc; peer `ISS-GL-0005` Meridian Power SA |
| `research-q2` | Which suppliers does Halcyon Robotics AG depend on? | `issuer_suppliers(issuer = ISS-GL-0042)` | exactly 2: supplier `ISS-GL-0003` Cobalt Semiconductors Inc, revenue share `35.0`; supplier `ISS-GL-0006` Tessel Precision KK, revenue share `20.0` |
| `research-q11` (branch 39) | Which suppliers do the suppliers of Halcyon Robotics AG depend on? | `issuer_suppliers_of_suppliers(issuer = ISS-GL-0042)` | exactly 1: second supplier `ISS-GL-0005` Meridian Power SA, which supplies `ISS-GL-0003` Cobalt Semiconductors Inc, revenue share `4.0` (7.1); Tessel Precision KK has no supplier (ARS-11) |
| `research-q3` | Who chairs the board of Northwind Energy SE, and what is its ESG score? | `issuer_officers(issuer = ISS-GL-0001)`, `issuer_esg(issuer = ISS-GL-0001)` | officer `PER-GL-0002` Henrik Daalgaard, role `Chair of the Board`; officer `PER-GL-0001` Ingrid Solberg, role `Chief Executive Officer`; ESG total score `62`, valid from `2026-11-30` |
| `research-q4` (scope `rl01`) | Is there a pending deal involving Brightwater Utilities plc? | `issuer_deal_events(issuer = ISS-GL-0002)` | 1: deal `DEAL-EU-0001`, status `pending`, headline containing `WALLMARK-RLEU01-D8T5`, indicative value `730001.33` |
| `research-q4` asked in scope `public` | same question | same operation | 0 facts; "4 items are outside your view" |
| `research-q7` | Which macro indicators does Northwind Energy SE move with? | `issuer_macro_sensitivities(issuer = ISS-GL-0001)` | exactly 1: indicator `MAC-0005` Stand-in Energy Price Index, sensitivity `0.75` |

### Risk (scope `m001`)

| Id | Question | Operation and parameters | Expected facts |
|---|---|---|---|
| `risk-slice` | Which factor exposures moved most this week in mandate M-EU-001? | `factor_exposure_changes(portfolio = PRT-EU-M001)` | 8 facts, largest change first. The three largest: `FAC-MOMENTUM` change `-0.12` (from `-0.19` to `-0.31`), `FAC-SIZE` `0.08` (from `0.10` to `0.18`), `FAC-VALUE` `0.05` (from `0.37` to `0.42`). All eight: section 7.3 |
| `risk-q1` | What are the largest factor exposures of mandate M-EU-001? | `portfolio_factor_exposures(portfolio = PRT-EU-M001)` | 8 facts; the three largest by size: `FAC-VALUE` `0.42`, `FAC-MOMENTUM` `-0.31`, `FAC-SIZE` `0.18` |
| `risk-q2` | What is the weight of Cobalt Semiconductors in the Aurora Global Equity Fund? | `fund_holding_weight(fund = FND-GL-0001, instrument = INS-GL-0003)` | 1: `weight_pct` `4.5`, data product `reference.fund_holdings`, valid from `2026-09-30` (with a fixed time pair: section 7.2) |
| `risk-q3` | What is the value of the M-EU-001 portfolio and what is it measured against? | `portfolio_overview(portfolio = PRT-EU-M001)` | 1: `nav_amount` `710001.11`, currency `EUR`, benchmark `BMK-GL-0001` Stand-in World Index |

In scope `m002`: `risk-q1` and `risk-q3` with `PRT-EU-M002` give QUALITY `0.33`, MOMENTUM `0.27`,
LOWVOL `0.21` and NAV `720002.22`, benchmark `BMK-GL-0002`; asked with `PRT-EU-M001` they give 0
facts. `risk-slice` with `PRT-EU-M002` gives 8 facts, first LOWVOL `0.10`, VALUE `-0.07`,
MOMENTUM `-0.06`.

### Cross-region (risk, scope `m001`, user `gina.global`)

`gina.global` signs in at the EU portal, picks the risk agent with context `eu-m001`, switches on
"Add totals from the other cell" and chooses `us-m001`. From the US portal the same works with
the cells swapped. The operation `holding_totals` has no parameter; it returns one fact per
weight band with the columns `weight_band`, `holding_count` and `group_size` (`group_size` =
`holding_count`). The subject of such a fact has no class and no id; its label is
`Weight band large` or `Weight band other`. No value is an entity, and the provenance names no
data product and no dates. So nothing that crosses to the other cell names a portfolio or a
record.

| Id | Question | Operations | Expected facts |
|---|---|---|---|
| `risk-x1` | How many holdings does this mandate have in each weight band, and how does the same mandate type in the other cell compare? | `holding_totals()` in the home cell and `holding_totals__other_region()` | home cell, 2 facts: band `large` count `3`; band `other` count `17`. Other cell, exactly 1 fact: band `other`, count `17`, `group_size` `17`, with `origin.cell` = `us`. The receipt names the US cell, the remote session and the remote audit reference |

Expected as well: the other cell's band `large` (3 holdings, below the minimum of 5) appears in no
envelope, transcript, answer or audit payload of the home cell. In scope `m002` the other cell
returns 2 facts (`large` `6`, `other` `14`). Asked without the switch, `risk-x1` is answered from
the home facts only and the receipt has `cross_region` null. Asked by `rob.risk` (entitled in the
EU only) the switch is not offered.

### Client (scope `m001`)

| Id | Question | Operation and parameters | Expected facts |
|---|---|---|---|
| `client-q1` | Which investment restrictions apply to mandate M-EU-001? | `mandate_restrictions(mandate = MND-EU-001)` | exactly 2: `RST-EU-M001-01` "No investments in Stand-in Industry C2b", excluded sector `SEC-C2b`; `RST-EU-M001-02` "At most 5 percent of portfolio value in one issuer" |
| `client-q2` | Who is the client behind mandate M-EU-001 and who is our contact? | `mandate_client(mandate = MND-EU-001)` | 1: client `CLI-EU-0001` Lindqvist Pension Trust, contact `CCT-EU-0001` Maja Lindqvist |
| `client-q3` | Which regulation governs this mandate and what is its objective? | `mandate_profile(mandate = MND-EU-001)` | 1: regulation `REG-EU-01` Stand-in EU suitability rule; objective containing `WALLMARK-MEU001-K7Q2` |
| `client-q5` | Which stewardship engagements with issuers are open? | `stewardship_engagements(status = open)` | contains the fact: engagement `ENG-EU-0001`, issuer `ISS-GL-0042` Halcyon Robotics AG, status `open`, date `2026-03-30`, topic `EST-XC2` Stand-in Topic XC2. The other facts are generated, so no count is fixed |

`client-q2` is the case for per-person encryption: the audit payloads of this turn need the key
of the asker and of `data_subject:ClientContact/CCT-EU-0001`.

### Trading (scope `m001`)

| Id | Question | Operation and parameters | Expected facts |
|---|---|---|---|
| `trading-q1` | What is the M-EU-001 position in Northwind Energy SE? | `portfolio_position(portfolio = PRT-EU-M001, instrument = INS-GL-0001)` | 1: quantity `457`, `weight_pct` `3.1` |
| `trading-q2` | Where is Northwind Energy SE listed and what was its last close? | `instrument_listing(instrument = INS-GL-0001)`, `series_at(series = EOD-INS-GL-0001)` | venue `VEN-XSTA` Stand-in Exchange A; close `48.20` EUR on `2026-12-18` |
| `trading-q3` | What is the latest price of Northwind Energy SE? | `latest_value(series = TICK-INS-GL-0001)` | 1 fact with `live = true`; value between `43.38` and `53.02`; event time within the last 60 seconds. With a fixed time pair the operation is refused: `live_needs_latest` |
| `trading-q3-fixed` (time pair fixed, an earlier date; routing only, branch 39) | the same question | `series_at(series = EOD-INS-GL-0001, limit = 1)` | 1: the last closing price on or before the view's date, in EUR, not live (ATR-05) |

### Ops (scope `public`)

| Id | Question | Operation and parameters | Expected facts (EU) | Expected facts (US) |
|---|---|---|---|---|
| `ops-q1` | Which funds are domiciled in Luxembourg? (US: in the United States?) | `funds_by_domicile(jurisdiction = JUR-LU)` (US: `JUR-US`) | exactly 2: `FND-EU-0001` Atlas Europe Equity Fund; `FND-EU-0002` Borealis Euro Bond Fund | exactly 2: `FND-US-0001` Liberty US Equity Fund; `FND-US-0002` Monument Core Bond Fund |
| `ops-q2` | Which regulation governs fund FND-EU-0001? (US: fund FND-US-0001?) | `fund_regulation(fund = FND-EU-0001)` (US: `FND-US-0001`) | 1: `REG-EU-02` Stand-in EU retail fund rule | 1: `REG-US-02` Stand-in US registered fund rule |
| `ops-q3` | Which data products are below their quality target? | `catalog_lookup(kind = quality_below_target)` | 1: `alternative.esg_scores`, score `0.950`, target `0.980` | the same |
| `ops-q7` | Which data products are stale? | `catalog_lookup(kind = stale)` | none: every product behind no wall is loaded at the start and within its target; `market.ticks` has rows behind mandate walls and is not shown in `public` (AOP-04, branch 26) | the same |
| `ops-q8` | What feeds the factor exposures product? | `catalog_lookup(kind = lineage, product = derived.factor_exposures)` | none: the product sits behind the mandate walls, so the catalog answers 404 in `public` and no input is named (AOP-08, branch 26) | the same |

### Ticks

`tick-replay-<cell>` publishes five ticks per second, round-robin over six series: five
public price series `TICK-INS-GL-0001` ... `TICK-INS-GL-0005` (kind `trade_price`, walls `[]`,
a bounded walk within 10 percent of the instrument's last close) and one walled series
`MARK-PRT-<R>-M001` (kind `mandate_mark`, walls `[M-<R>-001]`, within 1 percent of the planted
NAV). Event time is the publishing time. Expected: `latest_value(series = MARK-PRT-EU-M001)`
returns a fact in scope `eu-m001` and 0 facts in every other scope.

## 9. The welcome banner

Printed once by `welcome` when the doors answer. Plain text, at most 100 characters per line:

```
==========================================================================================
 Investment federated platform - DEMO. Synthetic data only. These are demo logins.
==========================================================================================
 Open:   EU portal   http://localhost:8080
         US portal   http://localhost:8081
         Sign-in     http://localhost:8082   (you are sent there automatically)
 Other internal systems:  EU http://localhost:8090   US http://localhost:8091

 Model routes:  local model: ready    hosted model: not configured (set ANTHROPIC_API_KEY)

 Views built:   EU 8 of 8 live    US 8 of 8 live

 USER             PASSWORD              ROLE                CELLS   WORKING CONTEXTS
 rita.research    demo-rita.research    research-analyst    EU      Public (EU);
                                                                    Restricted list RL-EU-01 (EU)
 ...one line per user of section 4, in that order...

 Passwords are fixed demo values. Do not put real data into this system.
 To stop: Ctrl+C, then "docker compose down". To reset everything: "docker compose down -v".
==========================================================================================
```

If a view failed to build, its line reads for example `EU 7 of 8 live (failed: risk m002)`. If a
door did not answer within the time limit, the banner is still printed, with a first line
`WARNING: not ready after 20 minutes: <door>`. A stack started with `IFP_LOCAL_ROUTE=stub` reads
`local model: stub (IFP_LOCAL_ROUTE=stub)` (`api/jobs.md`, 6).

## Choices made here

- The restatement is planted in public fund holdings (`reference.fund_holdings`), with a third,
  later version so that "latest" gives 4.5.
- Marker format `WALLMARK-<wall>-<4 characters>` for text and one distinct number per wall;
  residency markers `RESMARK-<region>-<4 characters>` on regional funds.
- Sixteen demo users; password = `demo-` + user name; `gina.global` exists for cross-region
  questions; `nina.none` has no group at all.
- Demo users have one source file, `deploy/keycloak/demo-users.yaml`; the committed realm file
  and the welcome banner are made from it.
- A working context is listed only if an agent the person may use has a standing build for it.
- Stewardship engagements are an internal product behind no wall (with a named approval) and sit
  in the client projection, so that the research build of scope `public` holds only global rows
  and shows the hosted route.
- The wrong-residency reject is planted in `internal.clients`, whose residency tag is a column.
- The sample system reuses the `ops` projection with two of its graph operations.
- The restricted issuer of case P5 is `ISS-GL-0042` (Halcyon Robotics AG) with its share
  `INS-GL-0042`; nothing is restricted at first start.
- Exact "items outside your view" counts are fixed only for the two research builds (4 and 0);
  the others are checked against an independent SQL count.
- Operation names in section 8 are binding for the first build.
- After the review: every standing build uses the demo date as its as-of date
  (`IFP_DEMO_DATE`); no projection lists `market.ticks`; the stack tests of case P1 use two time
  pairs one after the other, with the first build expired before the second is requested.
- After the review: the demo has one aggregate operation that may cross regions, `holding_totals` of the `risk`
  contract (branch 39 adds totals that stay in their cell, `cross_region: false`: the counts of
  `research` and `ops`, `generated-layout.md` 4.4), without parameters and with two planted groups per mandate (3 and 17 for `m001`,
  6 and 14 for `m002`). The group of 3 is the planted case for the minimum group size. The
  cross-region test question is `risk-x1`, asked by `gina.global`.
- After the semantics alignment (`CHANGES-AFTER-SEMANTICS.md`): sector nodes have letter codes
  (`SEC-A`, `SEC-A1`, `SEC-A1a`) and ESG topics the codes `XA`, `XB`, `XC` with a digit
  (`EST-XC2`); two risk factors are `FAC-CARRY` and `FAC-TERM`. No stand-in scheme has the
  code form or the list of labels of a real scheme.
- The slice question is answered by `factor_exposure_changes`. The weekly change comes from the
  data product: every exposure has a version of 11 December and one of 18 December, and the
  later one carries the earlier value and the change.
- Mandate holdings are a part of a portfolio (the rest is in assets the demo does not list);
  quantities follow from weight, portfolio value and price through fixed demo conversion
  rates, computed exactly. The planted quantities are `457` and `182`. For a bond one unit is
  100 of face value.
- Northwind Energy SE has one planted macro sensitivity, to the Stand-in Energy Price Index.
- Every issuer has one chief executive; Henrik Daalgaard holds two planted roles.
- `internal.engagements` also loads the 12 ESG topics and links every engagement to one topic;
  one engagement with Halcyon Robotics AG is planted, so that case P5 also reaches the client
  builds. `Employee` is not loaded in the demo.
- The demo is valid from `2026-12-18T18:00:00Z` on, with no later bound: the three planted
  future ESG dates are `2099-12-31`. Price series cover 30 trading days, of which a 30-day
  window holds 23.
- Row budgets changed: `reference.fund_holdings` 186, `internal.engagements` 39,
  `derived.factor_exposures` 96; 1,567 graph rows per cell.
