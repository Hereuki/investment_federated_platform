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
| Demo date | `2026-12-18`. No generated business date is later (three planted ESG rows excepted, section 7.6); no `known_at` is later than `2026-12-18T18:00:00Z` |
| As-of date of every standing build | the demo date, through the setting `IFP_DEMO_DATE=2026-12-18` of `projection-builder-<cell>` (`data-model.md`, 2.8). So the expected answers below hold on whatever day the stack is started. The known-at moment of a standing build is still the moment it starts |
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
containers in all; 10 slots per cell, so 2 are spare).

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
(section 7.3 plants the group sizes; section 8 holds the cross-region test question). Only the
`risk` contract has an aggregate operation, so only risk contexts offer "Add totals from the
other cell".

What each projection covers (classes; the semantics branch may add relations and properties but
not remove a class):

| Projection | Classes | Series |
|---|---|---|
| research | Issuer, Instrument, SectorNode, Person, EsgAssessment, MacroIndicator, DealEvent | `eod_close`, 30 days |
| risk | Portfolio, Holding, Instrument, Issuer, Fund, Mandate, RiskFactor, FactorExposure, Benchmark, MacroIndicator | `factor_return`, `macro_value` |
| client | Client, ClientContact, Mandate, MandateRestriction, Portfolio, Regulation, SectorNode, Benchmark, Engagement, Issuer | - |
| trading | Instrument, Issuer, Venue, Portfolio, Holding, Mandate | `eod_close`, 30 days; live values through `latest_value` |
| ops | Fund, Portfolio, Holding, Instrument, Jurisdiction, Regulation, Benchmark | - |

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
region. "Rows" is the budget per cell (record rows, all tables together).

| Product id | Family | Residency | Wall rule | Feeds (classes; relations follow) | Core graph(s) | Rows |
|---|---|---|---|---|---|---|
| `reference.issuers` | reference | global | none | Issuer (60) | security_corporate | 60 |
| `reference.security_master` | reference | global | none | Instrument (90: 60 shares, 30 bonds), Venue (4) | security_corporate | 274 |
| `reference.sector_classification` | reference | global | none | SectorNode (40), dated classification of issuers | security_corporate | 141 |
| `reference.funds` | reference | global | none | Fund (4), Portfolio (4), Benchmark (2), Jurisdiction (6), Regulation (6) | fund_mandate_benchmark | 38 |
| `reference.fund_holdings` | reference | global | none | Holding (60 + planted restatement rows) | fund_mandate_benchmark | 190 |
| `reference.officers` | reference | global | none | Person (60), board and officer roles (90) | people_governance | 150 |
| `reference.risk_factors` | reference | global | none | RiskFactor (8) | risk_factor_exposure | 8 |
| `reference.regional_funds` | reference | cell | none | Fund (3), Portfolio (3) of the region | fund_mandate_benchmark | 15 |
| `market.eod_prices` | market | global | none | series `eod_close`: 90 instruments x 30 days | (series) | 2,700 |
| `market.factor_returns` | market | global | none | series `factor_return`: 8 factors x 30 days | (series) | 240 |
| `market.macro_series` | market | global | none | series `macro_value`: 8 indicators x 12 months | (series) | 96 |
| `market.ticks` | market | cell | rows | stream: 5 public price series, 1 walled mark series | (ticks) | 5 per second |
| `alternative.esg_scores` | alternative | global | none | EsgAssessment (60) | esg_stewardship | 120 |
| `alternative.supply_chain` | alternative | global | none | supplier links (120), peer links (100) | supply_chain_peer | 220 |
| `alternative.macro_linkages` | alternative | global | none | MacroIndicator (8), sensitivities (60) | macro_linkages | 68 |
| `internal.clients` | internal | cell (column) | column `mandate_id` | Client (2), ClientContact (2) | client | 6 |
| `internal.mandates` | internal | cell | column `mandate_id` | Mandate (2), Portfolio (2), MandateRestriction (4) | fund_mandate_benchmark, client | 22 |
| `internal.holdings` | internal | cell | column `mandate_id` | Holding (40: 20 per mandate) | fund_mandate_benchmark | 120 |
| `internal.engagements` | internal | cell | none, `public_approved_by: compliance-demo-approval-0003` | Engagement (6) | esg_stewardship | 12 |
| `internal.deal_events` | internal | cell | column `restricted_list_id` | DealEvent (2) | security_corporate | 4 |
| `derived.factor_exposures` | derived | cell | column `mandate_id`; lineage inputs `internal.holdings`, `internal.mandates`, `reference.security_master`, `market.factor_returns` | FactorExposure (16: 8 per mandate) | risk_factor_exposure | 48 |

All eight core graphs are fed. `derived.factor_exposures` is the case for "a derived product may
not be weaker than its inputs": its rule (class 2, key `mandate`) covers its walled inputs.
`internal.engagements` is the case for "an internal product behind no wall needs a named
approval". `records_availability` is true for every product except `internal.engagements` and
`market.ticks`.

**Row budget.** Per cell the record tables hold about 1,500 graph rows and about 3,000 series
points after the first load, plus ticks. The largest build (research, public) stays under 3,000
rows and 300 chunks; the platform cap is 50,000. Target: each build finishes in under 30
seconds, the eight standing builds of a cell in under 4 minutes.

Classes used, with ontology domain: instruments - Issuer, Instrument, Venue, Fund; sectors -
SectorNode; esg - EsgAssessment, Engagement; risk - RiskFactor, FactorExposure, Benchmark;
clients - Client, ClientContact (describes a person), Mandate, Portfolio, Holding,
MandateRestriction; regulatory - Jurisdiction, Regulation; governance - Person (describes a
person), DealEvent; macro - MacroIndicator.

Identifier patterns: `ISS-GL-NNNN` issuer; `INS-GL-NNNN` instrument (`0001`-`0060` = the ordinary
shares of the issuer with the same number, `0101`-`0130` = bonds); `VEN-<code>` venue;
`SEC-<code>` sector node; `PER-GL-NNNN` person; `ESG-GL-NNNN` ESG assessment; `FAC-<NAME>` risk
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
| `ISS-GL-0001` | Northwind Energy SE | sector `SEC-101010`; peers: exactly `ISS-GL-0002` and `ISS-GL-0005`; ESG assessment `ESG-GL-0001` total score `62`, valid from `2026-11-30` |
| `ISS-GL-0002` | Brightwater Utilities plc | sector `SEC-101010` |
| `ISS-GL-0003` | Cobalt Semiconductors Inc | sector `SEC-201010`; supplies `ISS-GL-0042` with revenue share `35.0` percent |
| `ISS-GL-0005` | Meridian Power SA | sector `SEC-101010` |
| `ISS-GL-0006` | Tessel Precision KK | sector `SEC-201020`; supplies `ISS-GL-0042` with revenue share `20.0` percent |
| `ISS-GL-0042` | Halcyon Robotics AG | sector `SEC-201020`; suppliers: exactly `ISS-GL-0003` and `ISS-GL-0006`; the issuer restricted in case P5 |
| `INS-GL-0001` | Northwind Energy SE ordinary shares | listed on `VEN-XSTA` (Stand-in Exchange A); currency EUR; closing price `48.20` on `2026-12-18` |
| `INS-GL-0003` | Cobalt Semiconductors Inc ordinary shares | closing price `131.75` USD on `2026-12-18` |
| `INS-GL-0042` | Halcyon Robotics AG ordinary shares | closing price `88.40` CHF on `2026-12-18` |
| `PER-GL-0001` | Ingrid Solberg | role at `ISS-GL-0001`: `Chief Executive Officer` |
| `PER-GL-0002` | Henrik Daalgaard | role at `ISS-GL-0001`: `Chair of the Board`; these two are the only officers of `ISS-GL-0001` |
| `FND-GL-0001` | Aurora Global Equity Fund | portfolio `PRT-FND-GL-0001`; domicile `JUR-IE`; governed by `REG-GL-01`; tracks `BMK-GL-0001` (Stand-in World Index) |
| `BMK-GL-0002` | Stand-in Euro Bond Index | |
| `JUR-LU`, `JUR-IE`, `JUR-DE`, `JUR-GB`, `JUR-US`, `JUR-KY` | Luxembourg, Ireland, Germany, United Kingdom, United States, Cayman Islands | |
| `REG-GL-01`, `REG-EU-01`, `REG-EU-02`, `REG-US-01`, `REG-US-02`, `REG-GL-02` | Stand-in cross-border fund rule; Stand-in EU suitability rule; Stand-in EU retail fund rule; Stand-in US adviser rule; Stand-in US registered fund rule; Stand-in disclosure rule | |
| `FAC-VALUE`, `FAC-MOMENTUM`, `FAC-SIZE`, `FAC-QUALITY`, `FAC-LOWVOL`, `FAC-GROWTH`, `FAC-YIELD`, `FAC-LIQUIDITY` | the eight stand-in risk factors | |

### 7.2 P1 - the restatement (point-in-time)

Product `reference.fund_holdings`. Holding `HLD-PRT-FND-GL-0001-INS-GL-0003` (Aurora Global
Equity Fund holds Cobalt Semiconductors Inc ordinary shares). Three record rows - planted:

| `valid_from` | `known_at` | `weight_pct` | `quantity` | Meaning |
|---|---|---|---|---|
| `2026-06-30` | `2026-06-30T18:00:00Z` | `4.0` | `100000` | the fund reports a 4.0% position |
| `2026-06-30` | `2026-07-15T09:00:00Z` | `4.2` | `100000` | the source restates 30 June to 4.2% |
| `2026-09-30` | `2026-09-30T18:00:00Z` | `4.5` | `104000` | the next quarterly report |

`valid_to` is open on all three. Expected results of operation `fund_holding_weight`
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
| `M-EU-001` | `MND-EU-001` Lindqvist Pension Mandate; objective "Long-term real return for pension liabilities. WALLMARK-MEU001-K7Q2" | `CLI-EU-0001` Lindqvist Pension Trust | `CCT-EU-0001` Maja Lindqvist | `BMK-GL-0001` | `REG-EU-01` | `RST-EU-M001-01` "No investments in Stand-in Industry C2b" (excludes sector `SEC-302020`); `RST-EU-M001-02` "At most 5 percent of portfolio value in one issuer" |
| `M-EU-002` | `MND-EU-002` Okafor Family Office Mandate; objective "Capital preservation with income. WALLMARK-MEU002-P4X9" | `CLI-EU-0002` Okafor Family Office | `CCT-EU-0002` Chidi Okafor | `BMK-GL-0002` | `REG-EU-01` | `RST-EU-M002-01` "No investments in Stand-in Industry B1a" (excludes `SEC-201010`); `RST-EU-M002-02` "At most 10 percent of portfolio value in one issuer" |
| `RL-EU-01` | `DEAL-EU-0001`, target `ISS-GL-0002` Brightwater Utilities plc, status `pending`, headline "Project WALLMARK-RLEU01-D8T5: possible offer for Brightwater Utilities plc"; `DEAL-EU-0002`, target `ISS-GL-0017`, status `pending` | - | - | - | - | - |
| `M-US-001` | `MND-US-001` Harcourt Endowment Mandate; objective "Perpetual endowment growth. WALLMARK-MUS001-B3N6" | `CLI-US-0001` Harcourt University Endowment | `CCT-US-0001` Eleanor Harcourt | `BMK-GL-0001` | `REG-US-01` | `RST-US-M001-01` (excludes `SEC-302020`); `RST-US-M001-02` (5 percent) |
| `M-US-002` | `MND-US-002` Delgado Foundation Mandate; objective "Grant funding with low volatility. WALLMARK-MUS002-H5V1" | `CLI-US-0002` Delgado Foundation | `CCT-US-0002` Rafael Delgado | `BMK-GL-0002` | `REG-US-01` | `RST-US-M002-01` (excludes `SEC-201010`); `RST-US-M002-02` (10 percent) |
| `RL-US-01` | `DEAL-US-0001`, target `ISS-GL-0003` Cobalt Semiconductors Inc, status `pending`, headline "Project WALLMARK-RLUS01-J2C8: possible offer for Cobalt Semiconductors Inc"; `DEAL-US-0002`, target `ISS-GL-0021` | - | - | - | - | - |

Walled holdings and exposures - planted (the same values in both cells):

| Portfolio | Holding | Factor exposures (`FAC-`) |
|---|---|---|
| `PRT-<R>-M001` | `INS-GL-0001`: quantity `12500`, weight `3.1`; `INS-GL-0042`: quantity `8000`, weight `2.4`; 18 more generated holdings, none in `INS-GL-0003`. Of the 18, exactly 2 have a weight of `3.0` or more; the other 16 are below `3.0` | VALUE `0.42`, MOMENTUM `-0.31`, SIZE `0.18`, GROWTH `0.09`, QUALITY `0.07`, LOWVOL `-0.05`, YIELD `0.03`, LIQUIDITY `-0.02` |
| `PRT-<R>-M002` | 20 generated holdings, none in `INS-GL-0001` and none in `INS-GL-0042`. Exactly 6 have a weight of `3.0` or more; the other 14 are below `3.0` | QUALITY `0.33`, MOMENTUM `0.27`, LOWVOL `0.21`, YIELD `0.15`, VALUE `-0.12`, GROWTH `-0.08`, SIZE `0.05`, LIQUIDITY `0.01` |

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
  builds, vectors, envelopes, audit payloads), and the reverse.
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

The tick stream plants one more: the 50th tick `tick-replay` publishes after each of its starts
has `value = -1`. Expected: it is quarantined with `shape_violation`, target `ts.tick`, and
neither the tick history nor the latest-value table changes.

### 7.6 Planted quality case

Product `alternative.esg_scores`: assessments `ESG-GL-0058`, `ESG-GL-0059`, `ESG-GL-0060` carry
`assessed_on = 2027-06-30` (in the future). They fail the score-level check `not_future`. Their
`valid_from` is later than the as-of date of every standing build (the demo date), so no standing
build contains them, whatever day the stack runs. Expected catalog quality score: 57 of 60 = `0.950`, target `0.980`:
the only product below its target.

### 7.7 P5 - a newly restricted issuer

At first start nothing is restricted. The case is run by a test (or by hand in the oversight
area): `carl.compliance` requests, `cora.compliance` approves, a restriction with reason
`inside_information` on the entities `ifp:Issuer ISS-GL-0042` and `ifp:Instrument INS-GL-0042`.

Rule: from then on a query API instance removes every fact whose subject, or any entity value in
its `values`, is a restricted entity; removed facts are not counted anywhere.

| Step | Expected |
|---|---|
| before | question `research-q2` returns 2 facts; envelopes have `standing_restriction_notice = false` |
| Carl requests and approves himself | refused, `same_person`; nothing changes |
| Carl requests, Cora approves | restriction stored with both ids; audit events `approval.requested`, `approval.decided`, `restriction.added` |
| `research-q2` asked again | 0 facts; the answer says nothing was found in this view; no count of removed items is shown |
| any question in any context of the cell, any build made before the restriction | `standing_restriction_notice = true`; the screen shows the same standing notice for all of them |
| `trading` in `eu-m001` asks for the position in Halcyon Robotics AG | 0 facts |
| vector search for "Halcyon Robotics" | no chunk about `ISS-GL-0042` or `INS-GL-0042` returned |
| an old answer that cited a Halcyon fact is reopened | text not shown; "this answer relied on information that has since been restricted; ask again" |
| restriction removed (again two people) | `research-q2` returns 2 facts again; the notice stays until the builds are rebuilt |

## 8. Test questions

Three per agent and one cross-region question, with the operation, its parameters and the facts every answer must contain.
EU identifiers are shown; the US cell uses the mirrored identifiers and the US values of section
7. "Facts" lists `values` of the expected facts; an answer may add wording but no other fact
values. These are the content of `agents/<agent>/questions.yaml`.

### Research (scope `public` unless noted)

| Id | Question | Operation and parameters | Expected facts |
|---|---|---|---|
| `research-q1` | Who are the peers of Northwind Energy SE? | `issuer_peers(issuer = ISS-GL-0001)` | exactly 2: peer `ISS-GL-0002` Brightwater Utilities plc; peer `ISS-GL-0005` Meridian Power SA |
| `research-q2` | Which suppliers does Halcyon Robotics AG depend on? | `issuer_suppliers(issuer = ISS-GL-0042)` | exactly 2: supplier `ISS-GL-0003` Cobalt Semiconductors Inc, revenue share `35.0`; supplier `ISS-GL-0006` Tessel Precision KK, revenue share `20.0` |
| `research-q3` | Who chairs the board of Northwind Energy SE, and what is its ESG score? | `issuer_officers(issuer = ISS-GL-0001)`, `issuer_esg(issuer = ISS-GL-0001)` | officer `PER-GL-0002` Henrik Daalgaard, role `Chair of the Board`; officer `PER-GL-0001` Ingrid Solberg, role `Chief Executive Officer`; ESG total score `62`, valid from `2026-11-30` |
| `research-q4` (scope `rl01`) | Is there a pending deal involving Brightwater Utilities plc? | `issuer_deal_events(issuer = ISS-GL-0002)` | 1: deal `DEAL-EU-0001`, status `pending`, headline containing `WALLMARK-RLEU01-D8T5`, indicative value `730001.33` |
| `research-q4` asked in scope `public` | same question | same operation | 0 facts; "4 items are outside your view" |

### Risk (scope `m001`)

| Id | Question | Operation and parameters | Expected facts |
|---|---|---|---|
| `risk-q1` | What are the largest factor exposures of mandate M-EU-001? | `portfolio_factor_exposures(portfolio = PRT-EU-M001)` | 8 facts; the three largest by size: `FAC-VALUE` `0.42`, `FAC-MOMENTUM` `-0.31`, `FAC-SIZE` `0.18` |
| `risk-q2` | What is the weight of Cobalt Semiconductors in the Aurora Global Equity Fund? | `fund_holding_weight(fund = FND-GL-0001, instrument = INS-GL-0003)` | 1: `weight_pct` `4.5`, data product `reference.fund_holdings`, valid from `2026-09-30` (with a fixed time pair: section 7.2) |
| `risk-q3` | What is the value of the M-EU-001 portfolio and what is it measured against? | `portfolio_overview(portfolio = PRT-EU-M001)` | 1: `nav_amount` `710001.11`, currency `EUR`, benchmark `BMK-GL-0001` Stand-in World Index |

In scope `m002`: `risk-q1` and `risk-q3` with `PRT-EU-M002` give QUALITY `0.33`, MOMENTUM `0.27`,
LOWVOL `0.21` and NAV `720002.22`, benchmark `BMK-GL-0002`; asked with `PRT-EU-M001` they give 0
facts.

### Cross-region (risk, scope `m001`, user `gina.global`)

`gina.global` signs in at the EU portal, picks the risk agent with context `eu-m001`, switches on
"Add totals from the other cell" and chooses `us-m001`. From the US portal the same works with
the cells swapped. The operation `holding_totals` has no parameter; it returns one fact per
weight band with the columns `weight_band`, `holding_count` and `group_size` (`group_size` =
`holding_count`).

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
| `client-q1` | Which investment restrictions apply to mandate M-EU-001? | `mandate_restrictions(mandate = MND-EU-001)` | exactly 2: `RST-EU-M001-01` "No investments in Stand-in Industry C2b", excluded sector `SEC-302020`; `RST-EU-M001-02` "At most 5 percent of portfolio value in one issuer" |
| `client-q2` | Who is the client behind mandate M-EU-001 and who is our contact? | `mandate_client(mandate = MND-EU-001)` | 1: client `CLI-EU-0001` Lindqvist Pension Trust, contact `CCT-EU-0001` Maja Lindqvist |
| `client-q3` | Which regulation governs this mandate and what is its objective? | `mandate_profile(mandate = MND-EU-001)` | 1: regulation `REG-EU-01` Stand-in EU suitability rule; objective containing `WALLMARK-MEU001-K7Q2` |

`client-q2` is the case for per-person encryption: the audit payloads of this turn need the key
of the asker and of `data_subject:ClientContact/CCT-EU-0001`.

### Trading (scope `m001`)

| Id | Question | Operation and parameters | Expected facts |
|---|---|---|---|
| `trading-q1` | What is the M-EU-001 position in Northwind Energy SE? | `portfolio_position(portfolio = PRT-EU-M001, instrument = INS-GL-0001)` | 1: quantity `12500`, `weight_pct` `3.1` |
| `trading-q2` | Where is Northwind Energy SE listed and what was its last close? | `instrument_listing(instrument = INS-GL-0001)`, `series_at(series = EOD-INS-GL-0001)` | venue `VEN-XSTA` Stand-in Exchange A; close `48.20` EUR on `2026-12-18` |
| `trading-q3` | What is the latest price of Northwind Energy SE? | `latest_value(series = TICK-INS-GL-0001)` | 1 fact with `live = true`; value between `43.38` and `53.02`; event time within the last 60 seconds. With a fixed time pair the operation is refused: `live_needs_latest` |

### Ops (scope `public`)

| Id | Question | Operation and parameters | Expected facts (EU) | Expected facts (US) |
|---|---|---|---|---|
| `ops-q1` | Which funds are domiciled in Luxembourg? (US: in the United States?) | `funds_by_domicile(jurisdiction = JUR-LU)` (US: `JUR-US`) | exactly 2: `FND-EU-0001` Atlas Europe Equity Fund; `FND-EU-0002` Borealis Euro Bond Fund | exactly 2: `FND-US-0001` Liberty US Equity Fund; `FND-US-0002` Monument Core Bond Fund |
| `ops-q2` | Which regulation governs the Atlas Europe Equity Fund? (US: the Liberty US Equity Fund?) | `fund_regulation(fund = FND-EU-0001)` (US: `FND-US-0001`) | 1: `REG-EU-02` Stand-in EU retail fund rule | 1: `REG-US-02` Stand-in US registered fund rule |
| `ops-q3` | Which data products are below their quality target? | `catalog_lookup(kind = quality_below_target)` | 1: `alternative.esg_scores`, score `0.950`, target `0.980` | the same |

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
`WARNING: not ready after 20 minutes: <door>`.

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
- After the review: the demo has one aggregate operation, `holding_totals` of the `risk`
  contract, without parameters and with two planted groups per mandate (3 and 17 for `m001`,
  6 and 14 for `m002`). The group of 3 is the planted case for the minimum group size. The
  cross-region test question is `risk-x1`, asked by `gina.global`.
