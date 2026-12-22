-- Database catalog, schema cat: the thin catalog of one cell.
-- docs/contracts/data-model.md, section 5.2; docs/contracts/api/catalog-api.md.
-- Applied by catalog-api at start, as catalog_owner (ifp_common.migrate, lock key 7803).
-- The schema cat exists already (deploy/db/platform/01_roles_and_databases.sql).
--
-- The tables keep the rules that must hold whatever the service does:
--   every product names a known owner; an owner still named cannot go   (foreign key)
--   an internal product behind no wall names its public approval        (check data_product_public_approval)
--   a product behind no wall has no walls; a wall set holds no empty id  (checks)
--   a product is registered once; lineage events and scores are kept   (catalog_app has no DELETE on them)
--   a score and its target lie between 0 and 1                          (numeric(4,3) and checks)
-- catalog_app may replace the owner list and the glossary (DELETE there), nothing else.

CREATE TABLE cat.owner (
    owner  text PRIMARY KEY CHECK (owner ~ '^[a-z][a-z0-9-]{0,62}$'),
    name   text NOT NULL CHECK (name <> ''),
    kind   text NOT NULL CHECK (kind IN ('data-domain', 'agent-team', 'platform'))
);

CREATE TABLE cat.data_product (
    product_id            text PRIMARY KEY CHECK (product_id ~ '^[a-z]+\.[a-z][a-z0-9_]*$'),
    family                text NOT NULL CHECK (family IN ('market', 'reference', 'alternative', 'internal', 'derived')),
    name                  text NOT NULL CHECK (name <> ''),
    owner                 text NOT NULL REFERENCES cat.owner (owner),
    contract              jsonb NOT NULL CHECK (jsonb_typeof(contract) = 'object'),
    contract_version      text NOT NULL CHECK (contract_version <> ''),
    residency             text NOT NULL CHECK (residency IN ('GLOBAL', 'EU', 'US')),
    synthetic             boolean NOT NULL,
    records_availability  boolean NOT NULL,
    wall_rule             jsonb NOT NULL CHECK (wall_rule->>'kind' IN ('none', 'constant', 'column', 'rows')),
    walls                 text[] NOT NULL CHECK (array_position(walls, NULL) IS NULL AND array_position(walls, '') IS NULL),
    core_graphs           text[] NOT NULL,
    lineage_inputs        text[] NOT NULL CHECK (NOT (product_id = ANY (lineage_inputs))),
    public_approved_by    text CHECK (public_approved_by IS NULL OR public_approved_by <> ''),
    registered_at         timestamptz NOT NULL,
    CONSTRAINT data_product_family_is_prefix CHECK (split_part(product_id, '.', 1) = family),
    CONSTRAINT data_product_no_wall_no_walls CHECK (wall_rule->>'kind' <> 'none' OR cardinality(walls) = 0),
    CONSTRAINT data_product_public_approval CHECK (
        NOT (family = 'internal' AND wall_rule->>'kind' = 'none') OR public_approved_by IS NOT NULL)
);

CREATE TABLE cat.lineage_event (
    event_id    text PRIMARY KEY,
    event_time  timestamptz NOT NULL,
    event_type  text NOT NULL CHECK (event_type IN ('START', 'COMPLETE', 'FAIL')),
    job_name    text NOT NULL,
    run_id      text NOT NULL,
    inputs      jsonb NOT NULL CHECK (jsonb_typeof(inputs) = 'array'),
    outputs     jsonb NOT NULL CHECK (jsonb_typeof(outputs) = 'array'),
    walls       text[] NOT NULL CHECK (array_position(walls, NULL) IS NULL),
    document    jsonb NOT NULL,
    CONSTRAINT lineage_event_id_is_run_and_type CHECK (event_id = run_id || ':' || event_type)
);
CREATE INDEX lineage_event_newest ON cat.lineage_event (event_time DESC, event_id DESC);
CREATE INDEX lineage_event_job ON cat.lineage_event (job_name, event_time DESC);
CREATE INDEX lineage_event_run ON cat.lineage_event (run_id);
CREATE INDEX lineage_event_datasets ON cat.lineage_event USING gin (inputs jsonb_path_ops, outputs jsonb_path_ops);

CREATE TABLE cat.quality_score (
    product_id     text NOT NULL REFERENCES cat.data_product (product_id),
    measured_at    timestamptz NOT NULL,
    batch_id       text,
    score          numeric(4,3) NOT NULL CHECK (score BETWEEN 0 AND 1),
    checks_passed  integer CHECK (checks_passed >= 0),
    checks_failed  integer CHECK (checks_failed >= 0),
    target         numeric(4,3) NOT NULL CHECK (target BETWEEN 0 AND 1),
    PRIMARY KEY (product_id, measured_at)
);

CREATE TABLE cat.freshness (
    product_id      text PRIMARY KEY REFERENCES cat.data_product (product_id),
    target_seconds  integer NOT NULL CHECK (target_seconds > 0),
    last_loaded_at  timestamptz,
    last_known_at   timestamptz
);

CREATE TABLE cat.glossary_term (
    term              text PRIMARY KEY CHECK (term ~ '^[a-z][a-z0-9_-]*:[^\s]+$'),
    kind              text NOT NULL CHECK (kind IN ('class', 'relation', 'property', 'attribute', 'concept')),
    label             text NOT NULL CHECK (label <> ''),
    other_names       text[] NOT NULL DEFAULT '{}',
    definition        text NOT NULL CHECK (definition <> ''),
    domain            text NOT NULL CHECK (domain <> ''),
    fibo_iri          text,
    describes_person  boolean NOT NULL,
    CONSTRAINT glossary_term_fibo_only_for_classes CHECK (kind = 'class' OR fibo_iri IS NULL)
);

-- The day-to-day role.
GRANT USAGE ON SCHEMA cat TO catalog_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON cat.owner, cat.glossary_term TO catalog_app;
GRANT SELECT, INSERT, UPDATE ON cat.data_product, cat.freshness TO catalog_app;
GRANT SELECT, INSERT ON cat.lineage_event, cat.quality_score TO catalog_app;
