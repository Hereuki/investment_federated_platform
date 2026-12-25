-- Branch 44 (drawing 07, phase H): the Neo4j pool beside the Ontop pool (until branch 54), and the
-- membership record. docs/contracts/data-model.md, section 5.1; docs/contracts/api/registry-api.md,
-- sections 4, 5.10, 5.11, 5.13, 5.16 and 5.17. Applied by registry-api at start, as registry_owner,
-- after 0001.
--
-- What it adds, and the rules that must hold whatever the service does:
--   reg.slot.pool: 'ontop' (until branch 54) or 'neo4j'; the key becomes (pool, slot_no), each pool
--     numbers its slots from 1
--   a slot serves one build, a build holds one slot per pool   (index slot_one_per_build_and_pool)
--   reg.build.graph_slot_no: the build's slot in the Neo4j pool (slot_no stays the Ontop one until
--     branch 54, when slot_no takes the Neo4j number and graph_slot_no goes)
--   a build being tested, and a live standing build, holds a slot in at least one pool
--   reg.build_membership (build_id, entity_id) and reg.build_member_set (one row per written
--     record): the membership record. Written once per build; never changed, never deleted by the
--     service (no UPDATE, no DELETE right); kept as long as the audit trail keeps envelopes of
--     the build (left-out items 1 and 6).

ALTER TABLE reg.slot ADD COLUMN pool text NOT NULL DEFAULT 'ontop' CHECK (pool IN ('ontop', 'neo4j'));
ALTER TABLE reg.slot DROP CONSTRAINT slot_pkey;
ALTER TABLE reg.slot ADD PRIMARY KEY (pool, slot_no);

-- A build is served by one slot per pool (two while its agent switches).
DROP INDEX reg.slot_one_per_build;
CREATE UNIQUE INDEX slot_one_per_build_and_pool ON reg.slot (pool, build_id) WHERE build_id IS NOT NULL;

-- 0001's guard, with one more rule: a slot keeps its pool.
CREATE OR REPLACE FUNCTION reg.slot_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog
AS $$
BEGIN
    IF NEW.slot_no <> OLD.slot_no OR NEW.pool <> OLD.pool THEN
        RAISE EXCEPTION 'a slot keeps its pool and its number' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.state <> OLD.state AND NOT (
           (OLD.state = 'idle'     AND NEW.state = 'assigned')
        OR (OLD.state = 'assigned' AND NEW.state = 'draining')
        OR (OLD.state = 'draining' AND NEW.state = 'idle')
    ) THEN
        RAISE EXCEPTION 'a slot cannot go from % to %', OLD.state, NEW.state USING ERRCODE = 'check_violation';
    END IF;
    IF (OLD.state = 'idle' AND NEW.state = 'assigned') OR (OLD.state = 'draining' AND NEW.state = 'idle') THEN
        IF NEW.generation <> OLD.generation + 1 THEN
            RAISE EXCEPTION 'the generation of a slot grows by one' USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.generation <> OLD.generation OR NEW.build_id IS DISTINCT FROM OLD.build_id THEN
        RAISE EXCEPTION 'a slot changes what it serves only when it is taken or released' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

ALTER TABLE reg.build ADD COLUMN graph_slot_no integer CHECK (graph_slot_no BETWEEN 1 AND 99);
CREATE UNIQUE INDEX build_one_per_graph_slot ON reg.build (graph_slot_no) WHERE graph_slot_no IS NOT NULL;

-- A slot in either pool is a slot.
ALTER TABLE reg.build DROP CONSTRAINT build_testing_has_slot;
ALTER TABLE reg.build ADD CONSTRAINT build_testing_has_slot
    CHECK (status <> 'testing' OR slot_no IS NOT NULL OR graph_slot_no IS NOT NULL);
ALTER TABLE reg.build DROP CONSTRAINT build_live_standing_has_slot;
ALTER TABLE reg.build ADD CONSTRAINT build_live_standing_has_slot
    CHECK (status <> 'live' OR kind <> 'standing' OR slot_no IS NOT NULL OR graph_slot_no IS NOT NULL);

-- The membership record (data-model.md 5.1). Business ids are unique across classes.
CREATE TABLE reg.build_membership (
    build_id   text NOT NULL REFERENCES reg.build,
    entity_id  text NOT NULL CHECK (entity_id ~ '^[A-Za-z0-9][A-Za-z0-9_.:/@+=,#-]{0,199}$'),
    PRIMARY KEY (build_id, entity_id)
);
CREATE INDEX build_membership_by_entity ON reg.build_membership (entity_id);

CREATE TABLE reg.build_member_set (
    build_id     text PRIMARY KEY REFERENCES reg.build,
    count        integer NOT NULL CHECK (count >= 0),
    sha256       text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    recorded_at  timestamptz NOT NULL
);

-- Rows of a written record are never added later: an id can be inserted only while its build has
-- no member set row (the route writes the ids and the set row in one transaction).
CREATE FUNCTION reg.build_membership_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog
AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM reg.build_member_set s WHERE s.build_id = NEW.build_id) THEN
        RAISE EXCEPTION 'the membership record of this build is written' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER build_membership_guard BEFORE INSERT ON reg.build_membership
    FOR EACH ROW EXECUTE FUNCTION reg.build_membership_guard();

-- No DELETE, as for every other table; no UPDATE on the record.
GRANT SELECT, INSERT ON reg.build_membership, reg.build_member_set TO registry_app;
