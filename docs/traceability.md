# Traceability - from the reference slide to services, stores, data and tests

The project started from one reference slide: a stack of **seven layers** with a side panel of **six
infrastructure promises**. This page shows, for each of them, which service delivers it, which store holds
it, which demo data product feeds it and which test proves it.

How to read it:

- The original slide is not in the repository. The layers and promises are read from drawing 01
  (`architecture/01-logical-architecture`), which redraws the slide. The numbering of the layers, bottom to
  top, is ours*.
- Service and store names are written without the cell suffix (`query-api` means `query-api-eu` and
  `query-api-us`). Design sections refer to `docs/design/design.md`.
- Test ids refer to the plans in `docs/test-plans/` (for example QRY-15 is in `query-api.md`). "Fix" refers to
  `docs/design/reviews.md`.
- Data-product names are those of `data-products/` (21 products; `docs/contracts/demo-world.md`, section 6).
- **Tailored embeddings = per-agent chunk text over one shared embedding model.** Each agent's projection spec
  says which text is cut into chunks and how; all chunks are embedded by the same model
  (`BAAI/bge-small-en-v1.5`), so a build and a later search always match. A separate embedding model per agent
  is left out of this build (`docs/design/left-out.md`).

## 1. The one table

| Slide item | What it is here | Service | Store | Demo data product | Test that proves it |
|---|---|---|---|---|---|
| **Layer 1 - Investment data mesh** (federated domain ownership, published as data products) | Five families of synthetic data products, each with a contract, an owner, a wall rule, a residency tag and a generator | `ref-publish`, `seed-data` (generators) | Volumes `global-ref`, `<cell>-landing` | All products of section 2 | DPR-01, DPR-06, DPR-13 (`data-products.md`) |
| **Layer 2 - Unified catalog of investment data assets** (lineage, quality, freshness, glossary, ownership and data contracts) | A thin catalog service storing open formats, filtered by wall | `catalog-api` | `platform-db`, database `catalog` | Every product's contract; the quality score and freshness ingestion computes for each product | CAT-01, CAT-04, CAT-06, CAT-07 (`catalog-api.md`); AOP-04 (`agent-ops.md`) |
| **Layer 3 - Ingestion and labeling** (batch loader, streaming ingest, map and validate, entity resolution) | Batch ingestion and a tick consumer; every row tagged with walls, residency and both dates; rows that fail go to the quarantine | `ingest-batch`, `tick-replay`, `tick-ingest`, `kafka` | `record-db` (schemas `rec`, `ts`, quarantine), `live-db` | `reference.security_master` (entity resolution by platform id), `market.ticks`, and every other product | ING-01, ING-04, ING-05, ING-09, ING-13 (`ingest.md`); TIN-01, TIN-03 (`tick-ingest.md`) |
| **Layer 4 - Core common investment graphs** (eight named graphs) with the **investment ontology** (eight domains) | Named groups of record tables, not separate stores; a lean ontology with a FIBO link per class; a compiler that derives tables, mappings, API documents and checks | the schema compiler (build time); `ingest-batch` | `record-db`; `ontology/`, `generated/` in the repository | Section 3 lists the products per core graph | OLG-02, OLG-05, OLG-06 (`ontology.md`); CMP-01, CMP-04, CMP-12 (`schema-compiler.md`) |
| **Layer 5 - Investment knowledge graph** | A **virtual** graph: append-only bitemporal node and edge tables in PostgreSQL, read in ontology terms through Ontop (until branch 54). No graph database (decision D3, replaced on 2026-12-25: decisions 4a). From drawing 07 the record stays relational and is the knowledge graph; it is copied into Neo4j only for the two steward copies (branch 53) | Ontop slots and steward endpoints (translation; until branch 54); `ingest-batch` (writes); the steward loaders and the four Neo4j steward instances (from branch 53) | `record-db`; the steward copy volumes and the steward instances' data volumes | All products, as rows of one graph | ONT-10, ONT-18 (`ontop-supervisor.md`, until branch 54); ONT-18 Neo4j form, the steward cases and the hostile steward cases (`neo4j-supervisor.md`); STL-01 onwards (`steward-loader.md`); NW-13, NW-14 (`tests/wall/TESTPLAN.md`); DBR-06 to DBR-11, DBR-15 (`db-record.md`); QRY-01 (`query-api.md`) |
| **Layer 6 - Runtime graph projections** (one per agent; tailored embeddings and relationship weighting) with the **projection build service** | One frozen build per agent, wall scope, region and time pair: copied tables, weights, derived edges, per-agent chunk text embedded by the shared model; 8 live builds per cell. From drawing 07 each live build is also loaded into its own Neo4j slot (GDS Community; FastRP written at load) and answers traversals and graph algorithms at question time; the staging schema in `serving-db` stays the load source | `projection-builder`, `registry-api`, `embedding`, `first-builds`, Ontop slots (until branch 54), Neo4j slots and their supervisors (from branch 44; agent by agent from 47) | `serving-db` (one schema and one user per build, pgvector table inside); one Neo4j data volume per slot; the membership record in `platform-db` | Per agent, the main products: Research - `reference.issuers`, `reference.sector_classification`, `reference.officers`, `alternative.supply_chain`, `alternative.esg_scores`, `alternative.macro_linkages`, `internal.deal_events`; Risk - `internal.holdings`, `internal.mandates`, `reference.fund_holdings`, `derived.factor_exposures`, `reference.risk_factors`, `market.factor_returns`; Client - `internal.clients`, `internal.mandates`, `internal.engagements`, `reference.funds`; Trading - `internal.holdings`, `reference.security_master`, `market.eod_prices`, `market.ticks`; Ops - `reference.funds`, `reference.regional_funds`, `reference.fund_holdings` | BLD-01, BLD-02, BLD-08, BLD-12, BLD-25 (`projection-builder.md`); DBS-06, DBS-11 (`db-serving.md`); EMB-11 (`embedding-model.md`); JFB-06 (`job-first-builds.md`); ONT-10 Neo4j form and the load cases from ONT-26 (`neo4j-supervisor.md`); PAR-01 onwards (`tests/parity/TESTPLAN.md`); PAR-08 (two loads, equal embeddings and partitions) |
| **Layer 7 - Specialised agents** (Research, Risk, Client, Trading, Ops) reached through the **agent access layer** | Five agents in eight containers per cell (one per agent and wall scope); the only ways in are the query API and the LLM gateway; people come through the portal and the ask service | agent containers, `ask-service`, `session-service`, `opa`, `query-api`, `llm-gateway`, `portal`, `edge` | none of their own (answers are stored once, in `audit-db`) | The test questions of each agent's contract | ARK-03, ARK-04, ARS-03, ACL-03, ATR-03, AOP-03 (the five agent plans); ART-30 to ART-45 (`agent-runtime.md`); WEB-12 (`web-app.md`) |
| **Promise 1 - Low-latency market data ingestion** | A replayed tick stream through a broker and a consumer. Ordering and time rules are proven; **latency is not** | `tick-replay`, `kafka`, `tick-ingest` | `record-db` schema `ts`; `live-db` | `market.ticks` | TRP-01, TIN-01, TIN-13, ATR-04. Not proven: speed (`docs/design/left-out.md`) |
| **Promise 2 - Time-series point-in-time storage** | Append-only series with as-of and known-at on every value; each build pinned to one time pair; a restatement is a new row | `ingest-batch`, `tick-ingest`, `projection-builder`, `query-api` (`series_at`, `latest_value`) | `record-db` schema `ts`; the tick slice in each build; `live-db` | `market.eod_prices`, `market.macro_series`, `market.factor_returns`; the restated figure (4.0% then 4.2%) in `reference.fund_holdings`; the two dated versions of `derived.factor_exposures` | DBR-15, ING-10, BLD-07, ATR-05, ATR-08, QRY-16, ARK-08 |
| **Promise 3 - Information barriers between mandates** | Wall tags as sets on every row; four enforcement points; one build, one database user, one Ontop slot (until branch 54; then one Neo4j slot) and one agent container per wall scope; a count of what is withheld, never its content. With Neo4j: the deny list applied to every node a traversal or algorithm touches, embedding answers withheld on builds holding a restricted entity, data stewards never see restricted entities | EP1 `ingest-batch`; EP2 `projection-builder`; EP3 `session-service`, `opa`, `query-api`, Ontop supervisor (until branch 54), Neo4j slot supervisor, the compiler's Cypher checker; EP4 `llm-gateway`; `oversight-service`; `steward-query` (the steward result rule) | `record-db` (row-level security), `serving-db` (user per build), `live-db` (row-level security); the Neo4j slots (one build each, rechecked at publish) | `internal.mandates`, `internal.holdings`, `internal.clients`, `internal.deal_events` (the restricted list), `derived.factor_exposures`, the walled series of `market.ticks`; one marker value per wall. A row with two walls is not in the demo data: ING-07 uses a fixture | ING-05, BLD-02, BLD-04, DBS-17, DBS-18, SES-02, POL-07, ONT-02, QRY-15, LLM-05, ARK-05, ARS-04, ART-45, CPS-10; with Neo4j: ONT-02 and the admission cases (`neo4j-supervisor.md`), the checker's hostile cases (`schema-compiler.md`), NW-10 to NW-12, NW-21 (`tests/wall/TESTPLAN.md`) |
| **Promise 4 - Multi-jurisdiction data residency** | Two cells, EU and US: separate databases, networks, keys and audit trails; a residency tag checked by the database; walled or resident data only to the local model in its cell; only totals cross | everything, twice; `xregion-broker` for totals; `llm-gateway` for the model rule | every store, once per cell | Regional packs of each cell; the one row with the wrong residency | ING-04, DBR-08, TIN-06, SES-17, JKI-07, CPS-12, CPS-26, LLM-10, LLM-28, ACL-06, XRB-04, XRB-11 |
| **Promise 5 - Tamper-evident audit trail** | A chain of events with keyed hashes, one writer, an anchor outside the audit database; work refused when it cannot be recorded; text encrypted per person, erasable by destroying a key | `audit-service` (with its command `verify`), `audit-anchor` | `audit-db`; volume `<cell>-audit-anchor` | Every question and answer of the demo | AUD-01, AUD-02, AUD-03, AUD-10, AUD-12, AUD-15, DBA-07, ASK-06, QRY-11, LLM-08 |
| **Promise 6 - Auto-scaling: batch versus real-time** | **Not delivered by this build.** Batch work (ingestion, builds) and real-time work (ticks, queries) run in separate containers with fixed limits; nothing scales in Docker Compose | `projection-builder`, `ingest-batch` (batch) apart from `tick-ingest`, `query-api` (real-time) | separate servers: `record-db`, `serving-db`, `live-db` | - | CPS-13 shows the limits; BLD-17 shows queries are served during a rebuild. Scaling itself is listed as not proven (`docs/design/left-out.md`); it arrives with Kubernetes on-premises |

## 2. The synthetic data products, per data-mesh family

All are invented. "Resident" means the product is generated per cell and may not leave it. The wall rule is
what ingestion (EP1) applies to each row. The source of this table is `docs/contracts/demo-world.md`,
section 6.

| Family (drawing 01) | Product | What it holds | Residency | Wall rule |
|---|---|---|---|---|
| **Reference data** | `reference.issuers` | issuers | global | no wall |
| | `reference.security_master` | instruments (shares and bonds) and venues | global | no wall |
| | `reference.sector_classification` | the stand-in sector hierarchy (three levels) with the dated classification of issuers | global | no wall |
| | `reference.funds` | global funds with their portfolios, benchmarks, jurisdictions and the stand-in regulations | global | no wall |
| | `reference.fund_holdings` | holdings of the global funds, with the restated figure | global | no wall |
| | `reference.officers` | persons and their roles (chief executives, board seats) | global | no wall |
| | `reference.risk_factors` | the stand-in risk-factor scheme | global | no wall |
| | `reference.regional_funds` | funds and portfolios of the region | resident | no wall |
| **Market data** | `market.eod_prices` | end-of-day close per instrument | global | no wall |
| | `market.factor_returns` | daily return per stand-in factor | global | no wall |
| | `market.macro_series` | monthly value per stand-in macro indicator | global | no wall |
| | `market.ticks` | the replayed tick stream: five public price series and one walled mark series, with one planted bad tick | resident | per series: no wall, or the mandate |
| **Alternative data** | `alternative.esg_scores` | ESG assessments of issuers | global | no wall |
| | `alternative.supply_chain` | supplier links with their revenue share; peer links | global | no wall |
| | `alternative.macro_linkages` | the stand-in macro indicators and the sensitivities of issuers to them | global | no wall |
| **Internal data** | `internal.clients` | clients and client contacts (people) | resident | the mandate |
| | `internal.mandates` | mandates, their portfolios and investment restrictions | resident | the mandate |
| | `internal.holdings` | positions per mandate | resident | the mandate |
| | `internal.engagements` | the stand-in ESG topics; stewardship engagements with issuers | resident | no wall, with a named approver |
| | `internal.deal_events` | deal events about issuers on a restricted list | resident | the restricted list |
| **Derived data** | `derived.factor_exposures` | factor exposures per mandate portfolio, in two dated versions, derived from `internal.holdings` | resident | the walls of its inputs |

Not in the demo data: orders and executions, research notes, news items, corporate actions, totals across
mandates, a product of data-quality metrics.

## 3. The synthetic data products, per core graph

The eight core graphs are named groups of record tables (design 3.1), not separate stores.

| Core graph (drawing 01) | Kind | Fed by | Used most by |
|---|---|---|---|
| Security and corporate structure | entity | `reference.issuers`, `reference.security_master`, `reference.sector_classification`, `internal.deal_events` | Research, Trading |
| Fund / mandate / benchmark | entity | `reference.funds`, `reference.fund_holdings`, `reference.regional_funds`, `internal.mandates`, `internal.holdings` | Risk, Client, Trading, Ops |
| People and governance | entity | `reference.officers` | Research |
| Client | entity | `internal.clients`, `internal.mandates` | Client |
| Risk factor and exposure | analytical | `reference.risk_factors`, `derived.factor_exposures` | Risk |
| ESG and stewardship | analytical | `alternative.esg_scores`, `internal.engagements` | Research, Client |
| Supply chain and peer | analytical | `alternative.supply_chain` | Research |
| Macro linkages | analytical | `alternative.macro_linkages` | Research, Risk |

Outside the eight graphs, by design: series (`market.eod_prices`, `market.factor_returns`,
`market.macro_series`, `market.ticks`) live in the series tables and are read by separate operations; chunk
text and vectors are made inside each build from entity rows (the demo has no document product); quality
and freshness figures are computed at ingestion and kept by the catalog.

## 4. The eight ontology domains

| Ontology domain (drawing 01) | Folder and stand-in content in `ontology/` | Products that use it |
|---|---|---|
| Security and instruments | `instruments/`: issuer, instrument, venue, fund | `reference.issuers`, `reference.security_master`, `reference.funds`, `reference.regional_funds` |
| Sector hierarchy | `sectors/`, `taxonomies/sector-standin.ttl`: an invented sector scheme of three levels with dated membership | `reference.sector_classification` |
| ESG framework | `esg/`, `taxonomies/esg-standin.ttl`: assessments, engagements, invented topics in three pillars | `alternative.esg_scores`, `internal.engagements` |
| Risk factor taxonomy | `risk/`, `taxonomies/riskfactor-standin.ttl`: an invented factor scheme, factor exposures, benchmarks | `reference.risk_factors`, `market.factor_returns`, `derived.factor_exposures`, `reference.funds` (benchmarks) |
| Client and mandate taxonomy | `clients/`: clients, contacts, mandates, restrictions, portfolios, holdings | `internal.clients`, `internal.mandates`, `internal.holdings`, `reference.fund_holdings`; the portfolios of `reference.funds` and `reference.regional_funds` |
| Regulatory | `regulatory/`, `taxonomies/regulation-standin.ttl`: jurisdictions and an invented set of rules | `reference.funds` |
| Corporate governance taxonomy | `governance/`: persons and roles, deal events; employees (marked, not loaded in the demo) | `reference.officers`, `internal.deal_events` |
| Macro indicator taxonomy | `macro/`, `taxonomies/macro-standin.ttl`: invented indicators | `alternative.macro_linkages`, `market.macro_series` |

## 5. The four enforcement points, for reference

| Point | Service | Independent second barrier | Plans |
|---|---|---|---|
| EP1 ingestion | `ingest-batch`, `tick-ingest` | constraints and triggers in `record-db`; the lineage check on derived products | `ingest.md`, `tick-ingest.md`, `db-record.md` |
| EP2 projection build | `projection-builder` | row-level security on the builder's reads; "walls within scope" verified by another database user | `projection-builder.md`, `db-serving.md` |
| EP3 query API | `session-service`, `opa`, `query-api` | the Ontop supervisor's admission check (until branch 54), then the Neo4j slot supervisor's (one instance per build, compiled templates by id, `:Build` in every query); one database user per build; the identity probe; the compiler's Cypher checker for the deny filter | `query-api.md`, `session-service.md`, `policy-bundle.md`, `ontop-supervisor.md` (until branch 54), `neo4j-supervisor.md`, `schema-compiler.md` |
| EP4 LLM gateway | `llm-gateway` | the gateway owns the transcript; the answer of record is its own; the model proxy allows one host | `llm-gateway.md`, `agent-runtime.md` |
