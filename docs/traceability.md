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
- Data-product names are proposals*: the branch that writes `data-products/` fixes them and corrects this page.
- **Tailored embeddings = per-agent chunk text over one shared embedding model.** Each agent's projection spec
  says which text is cut into chunks and how; all chunks are embedded by the same model
  (`BAAI/bge-small-en-v1.5`), so a build and a later search always match. A separate embedding model per agent
  is left out of this build (`docs/design/left-out.md`).

## 1. The one table

| Slide item | What it is here | Service | Store | Demo data product | Test that proves it |
|---|---|---|---|---|---|
| **Layer 1 - Investment data mesh** (federated domain ownership, published as data products) | Five families of synthetic data products, each with a contract, an owner, a wall rule, a residency tag and a generator | `ref-publish`, `seed-data` (generators) | Volumes `global-ref`, `<cell>-landing` | All products of section 2 | DPR-01, DPR-06, DPR-13 (`data-products.md`) |
| **Layer 2 - Unified catalog of investment data assets** (lineage, quality, freshness, glossary, ownership and data contracts) | A thin catalog service storing open formats, filtered by wall | `catalog-api` | `platform-db`, database `catalog` | Every product's contract; `data-quality-metrics` | CAT-01, CAT-04, CAT-06, CAT-07 (`catalog-api.md`); AOP-04 (`agent-ops.md`) |
| **Layer 3 - Ingestion and labeling** (batch loader, streaming ingest, map and validate, entity resolution) | Batch ingestion and a tick consumer; every row tagged with walls, residency and both dates; rows that fail go to the quarantine | `ingest-batch`, `tick-replay`, `tick-ingest`, `kafka` | `record-db` (schemas `rec`, `ts`, quarantine), `live-db` | `security-master` (identifier crosswalk), `tick-quotes`, and every other product | ING-01, ING-04, ING-05, ING-09, ING-13 (`ingest.md`); TIN-01, TIN-03 (`tick-ingest.md`) |
| **Layer 4 - Core common investment graphs** (eight named graphs) with the **investment ontology** (eight domains) | Named groups of record tables, not separate stores; a lean ontology with a FIBO link per class; a compiler that derives tables, mappings, API documents and checks | the schema compiler (build time); `ingest-batch` | `record-db`; `ontology/`, `generated/` in the repository | Section 3 lists the products per core graph | OLG-02, OLG-05, OLG-06 (`ontology.md`); CMP-01, CMP-04, CMP-12 (`schema-compiler.md`) |
| **Layer 5 - Investment knowledge graph** | A **virtual** graph: append-only bitemporal node and edge tables in PostgreSQL, read in ontology terms through Ontop. No graph database (decision D3) | Ontop slots and steward endpoints (translation); `ingest-batch` (writes) | `record-db` | All products, as rows of one graph | ONT-10, ONT-18 (`ontop-supervisor.md`); DBR-06 to DBR-11, DBR-15 (`db-record.md`); QRY-01 (`query-api.md`) |
| **Layer 6 - Runtime graph projections** (one per agent; tailored embeddings and relationship weighting) with the **projection build service** | One frozen build per agent, wall scope, region and time pair: copied tables, weights, derived edges, per-agent chunk text embedded by the shared model; 8 live builds per cell | `projection-builder`, `registry-api`, `embedding`, `first-builds`, Ontop slots | `serving-db` (one schema and one user per build, pgvector table inside) | Per agent: Research - `issuers`, `supply-chain-links`, `esg-scores`, `research-notes`, `news-items`; Risk - `holdings`, `factor-exposures`, `benchmarks`, `macro-indicators`; Client - `clients`, `mandates`, `regulatory-regimes`; Trading - `orders-and-executions`, `venues`, `tick-quotes`; Ops - `funds`, `data-quality-metrics` | BLD-01, BLD-02, BLD-08, BLD-12, BLD-25 (`projection-builder.md`); DBS-06, DBS-11 (`db-serving.md`); EMB-11 (`embedding-model.md`); JFB-06 (`job-first-builds.md`) |
| **Layer 7 - Specialised agents** (Research, Risk, Client, Trading, Ops) reached through the **agent access layer** | Five agents in eight containers per cell (one per agent and wall scope); the only ways in are the query API and the LLM gateway; people come through the portal and the ask service | agent containers, `ask-service`, `session-service`, `opa`, `query-api`, `llm-gateway`, `portal`, `edge` | none of their own (answers are stored once, in `audit-db`) | The test questions of each agent's contract | ARK-03, ARK-04, ARS-03, ACL-03, ATR-03, AOP-03 (the five agent plans); ART-30 to ART-45 (`agent-runtime.md`); WEB-12 (`web-app.md`) |
| **Promise 1 - Low-latency market data ingestion** | A replayed tick stream through a broker and a consumer. Ordering and time rules are proven; **latency is not** | `tick-replay`, `kafka`, `tick-ingest` | `record-db` schema `ts`; `live-db` | `tick-quotes` | TRP-01, TIN-01, TIN-13, ATR-04. Not proven: speed (`docs/design/left-out.md`) |
| **Promise 2 - Time-series point-in-time storage** | Append-only series with as-of and known-at on every value; each build pinned to one time pair; a restatement is a new row | `ingest-batch`, `tick-ingest`, `projection-builder`, `query-api` (`series_at`, `latest_value`) | `record-db` schema `ts`; the tick slice in each build; `live-db` | `eod-prices`, `macro-indicators`, `factor-returns`, the restated figure (4.0% then 4.2%) | DBR-15, ING-10, BLD-07, ATR-05, ATR-08, QRY-16, ARK-08 |
| **Promise 3 - Information barriers between mandates** | Wall tags as sets on every row; four enforcement points; one build, one database user, one Ontop slot and one agent container per wall scope; a count of what is withheld, never its content | EP1 `ingest-batch`; EP2 `projection-builder`; EP3 `session-service`, `opa`, `query-api`, Ontop supervisor; EP4 `llm-gateway`; `oversight-service` | `record-db` (row-level security), `serving-db` (user per build), `live-db` (row-level security) | `mandates`, `holdings`, `clients`, `orders-and-executions`, `research-notes`, `restricted-lists`, `factor-exposures`, `firm-exposure-totals` (the row with two walls); one marker value per wall | ING-05, BLD-02, BLD-04, DBS-17, DBS-18, SES-02, POL-07, ONT-02, QRY-15, LLM-05, ARK-05, ARS-04, ART-45, CPS-10 |
| **Promise 4 - Multi-jurisdiction data residency** | Two cells, EU and US: separate databases, networks, keys and audit trails; a residency tag checked by the database; walled or resident data only to the local model in its cell; only totals cross | everything, twice; `xregion-broker` for totals; `llm-gateway` for the model rule | every store, once per cell | Regional packs of each cell; the one row with the wrong residency | ING-04, DBR-08, TIN-06, SES-17, JKI-07, CPS-12, CPS-26, LLM-10, LLM-28, ACL-06, XRB-04, XRB-11 |
| **Promise 5 - Tamper-evident audit trail** | A chain of events with keyed hashes, one writer, an anchor outside the audit database; work refused when it cannot be recorded; text encrypted per person, erasable by destroying a key | `audit-service` (with its command `verify`), `audit-anchor` | `audit-db`; volume `<cell>-audit-anchor` | Every question and answer of the demo | AUD-01, AUD-02, AUD-03, AUD-10, AUD-12, AUD-15, DBA-07, ASK-06, QRY-11, LLM-08 |
| **Promise 6 - Auto-scaling: batch versus real-time** | **Not delivered by this build.** Batch work (ingestion, builds) and real-time work (ticks, queries) run in separate containers with fixed limits; nothing scales in Docker Compose | `projection-builder`, `ingest-batch` (batch) apart from `tick-ingest`, `query-api` (real-time) | separate servers: `record-db`, `serving-db`, `live-db` | - | CPS-13 shows the limits; BLD-17 shows queries are served during a rebuild. Scaling itself is listed as not proven (`docs/design/left-out.md`); it arrives with Kubernetes on-premises |

## 2. The synthetic data products, per data-mesh family

All are invented. "Resident" means the product is generated per cell and may not leave it. The wall rule is
what ingestion (EP1) applies to each row.

| Family (drawing 01) | Product | What it holds | Residency | Wall rule |
|---|---|---|---|---|
| **Market data** | `eod-prices` | end-of-day prices | global | no wall |
| | `tick-quotes` | replayed quotes, with awkward cases (late, repeated, unknown, malformed) and one private quote | global; the private quote resident | no wall; the private quote behind a mandate |
| | `corporate-actions` | splits and dividends | global | no wall |
| | `macro-indicators` | macro series with the stand-in macro taxonomy | global | no wall |
| **Reference data** | `security-master` | instruments and the dated ISIN / LEI / FIGI crosswalk (synthetic identifiers) | global | no wall |
| | `issuers` | issuers and corporate structure | global | no wall |
| | `officers-and-boards` | officers and board members (people) | global | no wall |
| | `sector-taxonomy` | stand-in sector hierarchy with dated membership | global | no wall |
| | `risk-factor-taxonomy` | stand-in risk-factor scheme | global | no wall |
| | `benchmarks` | benchmarks and constituents | global | no wall |
| | `venues` | trading venues | global | no wall |
| | `regulatory-regimes` | stand-in regulatory taxonomy | global | no wall |
| **Alternative data** | `esg-scores` | scores in a stand-in ESG framework | global | no wall |
| | `supply-chain-links` | supplier and customer links | global | no wall |
| | `news-items` | short invented news texts | global | no wall |
| **Internal data** | `mandates` | mandates, guidelines, investment restrictions | resident | the mandate |
| | `holdings` | positions per mandate | resident | the mandate |
| | `clients` | client records (people and organisations) | resident | the mandate |
| | `orders-and-executions` | orders and fills per mandate | resident | the mandate |
| | `research-notes` | internal research notes | resident | no wall, or the restricted list for notes on a listed issuer |
| | `restricted-lists` | which issuer is on which list | resident | the restricted list |
| | `funds` | funds and their domiciles | resident | no wall, with a named approver |
| | `engagements` | stewardship engagements with issuers | resident | no wall, with a named approver |
| **Derived data** | `factor-returns` | returns per stand-in factor | global | no wall |
| | `factor-exposures` | exposures per mandate, derived from `holdings` | resident | the walls of its inputs |
| | `firm-exposure-totals` | totals across mandates | resident | the union of the mandates' walls |
| | `peer-similarity` | peer scores from public inputs | global | no wall |
| | `data-quality-metrics` | quality and freshness figures per product | resident | no wall, with a named approver |

## 3. The synthetic data products, per core graph

The eight core graphs are named groups of record tables (design 3.1), not separate stores.

| Core graph (drawing 01) | Kind | Fed by | Used most by |
|---|---|---|---|
| Security and corporate structure | entity | `security-master`, `issuers`, `corporate-actions`, `venues`, `sector-taxonomy` | Research, Trading |
| Fund / mandate / benchmark | entity | `funds`, `mandates`, `holdings`, `orders-and-executions`, `benchmarks`, `regulatory-regimes` | Risk, Client, Trading, Ops |
| People and governance | entity | `officers-and-boards`, `restricted-lists` | Research |
| Client | entity | `clients`, `mandates` | Client |
| Risk factor and exposure | analytical | `risk-factor-taxonomy`, `factor-returns`, `factor-exposures`, `firm-exposure-totals` | Risk |
| ESG and stewardship | analytical | `esg-scores`, `engagements` | Research |
| Supply chain and peer | analytical | `supply-chain-links`, `peer-similarity` | Research |
| Macro linkages | analytical | `macro-indicators` | Risk |

Outside the eight graphs, by design: series (`eod-prices`, `tick-quotes`) live in the series tables and are
read by separate operations; documents (`research-notes`, `news-items`) become chunk text and vectors inside
each build; `data-quality-metrics` feeds the catalog.

## 4. The eight ontology domains

| Ontology domain (drawing 01) | Stand-in content in `ontology/` | Products that use it |
|---|---|---|
| Security and instruments | instrument and issuer classes | `security-master`, `issuers`, `venues`, `corporate-actions` |
| Sector hierarchy | an invented sector scheme with dated membership | `sector-taxonomy` |
| ESG framework | an invented framework | `esg-scores`, `engagements` |
| Risk factor taxonomy | an invented factor scheme | `risk-factor-taxonomy`, `factor-returns`, `factor-exposures` |
| Client and mandate taxonomy | mandate types, guideline types | `mandates`, `clients`, `funds` |
| Regulatory | an invented set of regimes | `regulatory-regimes` |
| Corporate governance taxonomy | roles and bodies | `officers-and-boards` |
| Macro indicator taxonomy | indicator families | `macro-indicators` |

## 5. The four enforcement points, for reference

| Point | Service | Independent second barrier | Plans |
|---|---|---|---|
| EP1 ingestion | `ingest-batch`, `tick-ingest` | constraints and triggers in `record-db`; the lineage check on derived products | `ingest.md`, `tick-ingest.md`, `db-record.md` |
| EP2 projection build | `projection-builder` | row-level security on the builder's reads; "walls within scope" verified by another database user | `projection-builder.md`, `db-serving.md` |
| EP3 query API | `session-service`, `opa`, `query-api` | the Ontop supervisor's admission check; one database user per build; the identity probe | `query-api.md`, `session-service.md`, `policy-bundle.md`, `ontop-supervisor.md` |
| EP4 LLM gateway | `llm-gateway` | the gateway owns the transcript; the answer of record is its own; the model proxy allows one host | `llm-gateway.md`, `agent-runtime.md` |
