-- Database registry, schema reg: the dynamic state of one cell.
-- docs/contracts/data-model.md, section 5.1; docs/contracts/api/registry-api.md.
-- Applied by registry-api at start, as registry_owner (ifp_common.migrate, lock key 7802).
-- The schema reg exists already (deploy/db/platform/01_roles_and_databases.sql).
--
-- The tables keep the rules that must hold whatever the service does:
--   at most one live standing build per projection and wall scope   (index build_one_live_standing)
--   a slot serves one build, a build holds one slot                 (indexes slot_one_per_build, build_one_per_slot)
--   one request is claimed at a time                                (index build_request_one_claimed)
--   one open request per projection, scope, kind and time pair      (index build_request_one_open)
--   a build goes live only from testing or previous, with a manifest (trigger build_guard, check build_live_has_manifest)
--   a live standing build holds a slot                              (check build_live_standing_has_slot)
--   what a manifest said about a build never changes                (trigger build_guard)
--   a restriction has two different people and is removed once      (checks, trigger restriction_guard)
--   the time of the last restriction change never goes back         (trigger cell_state_guard)
-- registry_app gets no DELETE: no row of this database is ever deleted by the service.

CREATE TABLE reg.build_request (
    request_id    text PRIMARY KEY CHECK (request_id ~ '^req_[0-9a-f]{32}$'),
    projection    text NOT NULL,
    wall_scope    text NOT NULL,
    time_mode     text NOT NULL CHECK (time_mode IN ('latest', 'fixed')),
    as_of         date,
    known_at      timestamptz,
    kind          text NOT NULL CHECK (kind IN ('standing', 'requested')),
    requested_by  text NOT NULL,
    reason        text NOT NULL,
    requested_at  timestamptz NOT NULL,
    status        text NOT NULL CHECK (status IN ('queued', 'claimed', 'done', 'failed', 'refused')),
    claimed_at    timestamptz,
    finished_at   timestamptz,
    build_id      text,
    refusal_code  text,
    CONSTRAINT build_request_kind_and_time CHECK (
        (kind = 'standing' AND time_mode = 'latest' AND as_of IS NULL AND known_at IS NULL)
        OR (kind = 'requested' AND time_mode = 'fixed' AND as_of IS NOT NULL AND known_at IS NOT NULL)
    ),
    CONSTRAINT build_request_claimed_has_build CHECK (status = 'queued' OR status = 'refused' OR build_id IS NOT NULL)
);

-- One open request per key: a second one is the first one again (5.6, de-duplication).
CREATE UNIQUE INDEX build_request_one_open
    ON reg.build_request (projection, wall_scope, kind, as_of, known_at) NULLS NOT DISTINCT
    WHERE status IN ('queued', 'claimed');

-- The builder works on one request at a time (5.8).
CREATE UNIQUE INDEX build_request_one_claimed
    ON reg.build_request ((true))
    WHERE status = 'claimed';

CREATE INDEX build_request_queue ON reg.build_request (requested_at, request_id) WHERE status = 'queued';
CREATE INDEX build_request_by_person ON reg.build_request (requested_by, requested_at) WHERE kind = 'requested';
CREATE INDEX build_request_newest ON reg.build_request (requested_at DESC, request_id DESC);
CREATE INDEX build_request_by_pair ON reg.build_request (projection, wall_scope, kind);

CREATE TABLE reg.build (
    build_id            text PRIMARY KEY CHECK (build_id ~ '^b_[0-9a-f]{32}$'),
    projection          text NOT NULL,
    wall_scope          text NOT NULL,
    walls               text[] NOT NULL,
    region              text NOT NULL,
    kind                text NOT NULL CHECK (kind IN ('standing', 'requested')),
    time_mode           text NOT NULL CHECK (time_mode IN ('latest', 'fixed')),
    as_of               date,
    known_at            timestamptz,
    cutoff              timestamptz,
    status              text NOT NULL CHECK (status IN ('building', 'testing', 'live', 'previous', 'retired', 'failed')),
    slot_no             integer CHECK (slot_no BETWEEN 1 AND 99),
    manifest            jsonb,
    manifest_sha256     text CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    synthetic           boolean,
    resident            boolean,
    items_outside_view  bigint CHECK (items_outside_view >= 0),
    sources_left_out    jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(sources_left_out) = 'array'),
    request_id          text REFERENCES reg.build_request,
    created_at          timestamptz NOT NULL,
    published_at        timestamptz,
    live_at             timestamptz,
    retired_at          timestamptz,
    expires_at          timestamptz,
    failure_code        text CHECK (failure_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT build_kind_and_time CHECK (
        (kind = 'standing' AND time_mode = 'latest') OR (kind = 'requested' AND time_mode = 'fixed')
    ),
    -- "Tests passed" is the manifest: nothing is live, or was live, without one.
    CONSTRAINT build_live_has_manifest CHECK (
        status NOT IN ('live', 'previous')
        OR (manifest IS NOT NULL AND manifest_sha256 IS NOT NULL AND published_at IS NOT NULL
            AND live_at IS NOT NULL AND as_of IS NOT NULL AND known_at IS NOT NULL AND cutoff IS NOT NULL
            AND synthetic IS NOT NULL AND resident IS NOT NULL AND items_outside_view IS NOT NULL)
    ),
    CONSTRAINT build_testing_has_slot CHECK (status <> 'testing' OR slot_no IS NOT NULL),
    -- The build that answers the questions of a projection and scope is always served by a slot.
    -- (A requested build keeps the status live after its expiry, until it is retired; its slot
    -- is released in between.)
    CONSTRAINT build_live_standing_has_slot CHECK (status <> 'live' OR kind <> 'standing' OR slot_no IS NOT NULL),
    CONSTRAINT build_requested_expires CHECK (status <> 'live' OR kind = 'standing' OR expires_at IS NOT NULL),
    CONSTRAINT build_standing_never_expires CHECK (kind = 'requested' OR expires_at IS NULL),
    CONSTRAINT build_failed_has_code CHECK (status <> 'failed' OR failure_code IS NOT NULL),
    CONSTRAINT build_retired_has_time CHECK (status <> 'retired' OR retired_at IS NOT NULL)
);

-- At most one live standing build per projection and wall scope (data-model.md, 5.1).
CREATE UNIQUE INDEX build_one_live_standing
    ON reg.build (projection, wall_scope)
    WHERE status = 'live' AND time_mode = 'latest';

-- A slot number is held by one build at a time.
CREATE UNIQUE INDEX build_one_per_slot ON reg.build (slot_no) WHERE slot_no IS NOT NULL;

CREATE INDEX build_by_pair ON reg.build (projection, wall_scope, status);
CREATE INDEX build_newest ON reg.build (created_at DESC, build_id DESC);

ALTER TABLE reg.build_request
    ADD CONSTRAINT build_request_build_fk FOREIGN KEY (build_id) REFERENCES reg.build DEFERRABLE INITIALLY DEFERRED;

CREATE FUNCTION reg.build_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'building' THEN
            RAISE EXCEPTION 'a build starts as building' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.build_id <> OLD.build_id OR NEW.projection <> OLD.projection OR NEW.wall_scope <> OLD.wall_scope
       OR NEW.walls <> OLD.walls OR NEW.region <> OLD.region OR NEW.kind <> OLD.kind
       OR NEW.time_mode <> OLD.time_mode OR NEW.created_at <> OLD.created_at
       OR NEW.request_id IS DISTINCT FROM OLD.request_id THEN
        RAISE EXCEPTION 'what a build is for never changes' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> OLD.status AND NOT (
           (OLD.status = 'building' AND NEW.status IN ('testing', 'failed'))
        OR (OLD.status = 'testing'  AND NEW.status IN ('live', 'failed'))
        OR (OLD.status = 'live'     AND NEW.status = 'previous' AND OLD.kind = 'standing')
        OR (OLD.status = 'live'     AND NEW.status = 'retired'  AND OLD.kind = 'requested')
        OR (OLD.status = 'previous' AND NEW.status IN ('live', 'retired'))
    ) THEN
        RAISE EXCEPTION 'a build cannot go from % to %', OLD.status, NEW.status USING ERRCODE = 'check_violation';
    END IF;
    -- Once a build was published, its manifest and everything the row took from it stay as
    -- they are. A rollback writes the same values again. live_at is the moment of the last
    -- switch and does change with a rollback.
    IF OLD.manifest_sha256 IS NOT NULL AND (
           NEW.manifest_sha256 IS DISTINCT FROM OLD.manifest_sha256
        OR NEW.manifest IS DISTINCT FROM OLD.manifest
        OR NEW.published_at IS DISTINCT FROM OLD.published_at
        OR NEW.as_of IS DISTINCT FROM OLD.as_of
        OR NEW.known_at IS DISTINCT FROM OLD.known_at
        OR NEW.cutoff IS DISTINCT FROM OLD.cutoff
        OR NEW.synthetic IS DISTINCT FROM OLD.synthetic
        OR NEW.resident IS DISTINCT FROM OLD.resident
        OR NEW.items_outside_view IS DISTINCT FROM OLD.items_outside_view
        OR NEW.sources_left_out IS DISTINCT FROM OLD.sources_left_out
    ) THEN
        RAISE EXCEPTION 'the manifest of a build, and what the row took from it, never change'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER build_guard BEFORE INSERT OR UPDATE ON reg.build
    FOR EACH ROW EXECUTE FUNCTION reg.build_guard();

CREATE TABLE reg.slot (
    slot_no     integer PRIMARY KEY CHECK (slot_no BETWEEN 1 AND 99),
    state       text NOT NULL CHECK (state IN ('idle', 'assigned', 'draining')),
    build_id    text REFERENCES reg.build,
    generation  bigint NOT NULL DEFAULT 0 CHECK (generation >= 0),
    updated_at  timestamptz NOT NULL,
    CONSTRAINT slot_idle_has_no_build CHECK ((state = 'idle') = (build_id IS NULL))
);

-- A build is served by one slot at a time.
CREATE UNIQUE INDEX slot_one_per_build ON reg.slot (build_id) WHERE build_id IS NOT NULL;

CREATE FUNCTION reg.slot_guard() RETURNS trigger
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
    -- The generation grows by one on every change of what the slot serves, and never otherwise.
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

CREATE TRIGGER slot_guard BEFORE UPDATE ON reg.slot
    FOR EACH ROW EXECUTE FUNCTION reg.slot_guard();

CREATE TABLE reg.restriction (
    restriction_id      text PRIMARY KEY CHECK (restriction_id ~ '^rst_[0-9a-f]{32}$'),
    entities            jsonb NOT NULL CHECK (jsonb_typeof(entities) = 'array'
                                              AND jsonb_array_length(entities) BETWEEN 1 AND 50),
    reason_code         text NOT NULL,
    added_at            timestamptz NOT NULL,
    added_by            text NOT NULL,
    add_approved_by     text NOT NULL,
    add_approval_id     text NOT NULL UNIQUE CHECK (add_approval_id ~ '^apr_[0-9a-f]{32}$'),
    removed_at          timestamptz,
    removed_by          text,
    remove_approved_by  text,
    remove_approval_id  text UNIQUE CHECK (remove_approval_id ~ '^apr_[0-9a-f]{32}$'),
    CONSTRAINT restriction_added_by_two CHECK (added_by <> add_approved_by),
    CONSTRAINT restriction_removed_by_two CHECK (removed_by <> remove_approved_by),
    CONSTRAINT restriction_removed_whole CHECK (
        (removed_at IS NULL AND removed_by IS NULL AND remove_approved_by IS NULL AND remove_approval_id IS NULL)
        OR (removed_at IS NOT NULL AND removed_by IS NOT NULL AND remove_approved_by IS NOT NULL
            AND remove_approval_id IS NOT NULL)
    ),
    CONSTRAINT restriction_two_approvals CHECK (remove_approval_id <> add_approval_id)
);

CREATE INDEX restriction_in_force ON reg.restriction (added_at, restriction_id) WHERE removed_at IS NULL;

CREATE FUNCTION reg.restriction_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog
AS $$
BEGIN
    IF OLD.removed_at IS NOT NULL THEN
        RAISE EXCEPTION 'a removed restriction is never changed' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.restriction_id <> OLD.restriction_id OR NEW.entities <> OLD.entities
       OR NEW.reason_code <> OLD.reason_code OR NEW.added_at <> OLD.added_at OR NEW.added_by <> OLD.added_by
       OR NEW.add_approved_by <> OLD.add_approved_by OR NEW.add_approval_id <> OLD.add_approval_id THEN
        RAISE EXCEPTION 'what was added is never changed' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER restriction_guard BEFORE UPDATE ON reg.restriction
    FOR EACH ROW EXECUTE FUNCTION reg.restriction_guard();

CREATE TABLE reg.cell_state (
    one_row                     boolean PRIMARY KEY DEFAULT true CHECK (one_row),
    last_restriction_change_at  timestamptz
);

-- The standing restriction notice is true for a build that is older than the last change of
-- the restriction list. If that time went back, or was emptied, the notice would vanish.
CREATE FUNCTION reg.cell_state_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog
AS $$
BEGIN
    IF OLD.last_restriction_change_at IS NOT NULL AND (
           NEW.last_restriction_change_at IS NULL
        OR NEW.last_restriction_change_at < OLD.last_restriction_change_at
    ) THEN
        RAISE EXCEPTION 'the time of the last restriction change never goes back'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER cell_state_guard BEFORE UPDATE ON reg.cell_state
    FOR EACH ROW EXECUTE FUNCTION reg.cell_state_guard();

-- The service's day-to-day role. No DELETE on any table; on a restriction only the four
-- columns of a removal may be set.
GRANT USAGE ON SCHEMA reg TO registry_app;
GRANT SELECT, INSERT, UPDATE ON reg.build, reg.build_request, reg.slot, reg.cell_state TO registry_app;
GRANT SELECT, INSERT ON reg.restriction TO registry_app;
GRANT UPDATE (removed_at, removed_by, remove_approved_by, remove_approval_id) ON reg.restriction TO registry_app;
