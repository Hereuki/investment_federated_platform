-- Branch 54 (drawing 07, phase H): Ontop is gone and the cell has one pool of slots, the Neo4j
-- slots. docs/contracts/api/registry-api.md, sections 4 and 8 (case 38); data-model.md, 5.1.
-- Applied by registry-api at start, as registry_owner, after 0002.
--
-- What it does, in one transaction (the migration runner records it once):
--   1. refuses, and changes nothing, if a build that is being tested or answers questions still
--      holds only a slot of the Ontop pool (its agent was never switched: switch it first);
--   2. reg.build.slot_no takes the Neo4j number (the former graph_slot_no) on every build; a build
--      that held only an Ontop slot (a previous or failed build of an agent before its switch)
--      holds no slot afterwards, so it can be retired;
--   3. the rows of the Ontop pool leave reg.slot;
--   4. reg.build.graph_slot_no and reg.slot.pool are dropped; the key of reg.slot is slot_no again,
--      and the rules of 0001 hold as they were written there (one slot per build, one build per
--      slot, a slot keeps its number, a testing build and a live standing build hold a slot).

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM reg.build
        WHERE slot_no IS NOT NULL AND graph_slot_no IS NULL
          AND (status = 'testing'
               OR (status = 'live' AND (kind = 'standing' OR expires_at > now())))
    ) THEN
        RAISE EXCEPTION 'a build that is tested or answers questions is served by an Ontop slot only: '
                        'switch its agent to Neo4j before branch 54'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

-- 2. The Neo4j number becomes the build's slot. The unique index on slot_no would see an Ontop
-- number and a Neo4j number of two builds as one while the rows change, so it is made again after.
DROP INDEX reg.build_one_per_slot;
ALTER TABLE reg.build DROP CONSTRAINT build_testing_has_slot;
ALTER TABLE reg.build DROP CONSTRAINT build_live_standing_has_slot;
UPDATE reg.build SET slot_no = graph_slot_no WHERE slot_no IS DISTINCT FROM graph_slot_no;
DROP INDEX reg.build_one_per_graph_slot;
ALTER TABLE reg.build DROP COLUMN graph_slot_no;
CREATE UNIQUE INDEX build_one_per_slot ON reg.build (slot_no) WHERE slot_no IS NOT NULL;
ALTER TABLE reg.build ADD CONSTRAINT build_testing_has_slot CHECK (status <> 'testing' OR slot_no IS NOT NULL);
ALTER TABLE reg.build ADD CONSTRAINT build_live_standing_has_slot
    CHECK (status <> 'live' OR kind <> 'standing' OR slot_no IS NOT NULL);

-- 3. The Ontop pool leaves (its slot containers are gone from the topology).
DELETE FROM reg.slot WHERE pool = 'ontop';

-- 4. One pool: the key is the slot number again.
DROP INDEX reg.slot_one_per_build_and_pool;
ALTER TABLE reg.slot DROP CONSTRAINT slot_pkey;
ALTER TABLE reg.slot DROP COLUMN pool;
ALTER TABLE reg.slot ADD PRIMARY KEY (slot_no);
CREATE UNIQUE INDEX slot_one_per_build ON reg.slot (build_id) WHERE build_id IS NOT NULL;

-- 0001's guard, as it was written there (0002 had added "a slot keeps its pool").
CREATE OR REPLACE FUNCTION reg.slot_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog
AS $$
BEGIN
    IF NEW.slot_no <> OLD.slot_no THEN
        RAISE EXCEPTION 'a slot keeps its number' USING ERRCODE = 'check_violation';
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
