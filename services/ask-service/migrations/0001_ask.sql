-- Database ask, schema ask: the turn and conversation index of ask-service in one cell.
-- docs/contracts/data-model.md, section 5.4; docs/contracts/api/ask-service.md, section 9.
-- Applied by ask-service at start, as ask_owner (ifp_common.migrate, lock key 7204).
-- The schema ask exists already (deploy/db/platform/01_roles_and_databases.sql).
--
-- No text of any question or answer and no fact is ever stored here: the tables hold ids,
-- codes, states and times only. The text lives in the audit store.
--
-- The tables keep the rules that must hold whatever the service does:
--   ids have their prefix and 32 lower-case hex characters (128 random bits)
--   a turn belongs to its conversation and has the conversation's owner     (trigger)
--   a turn's number is unique in its conversation                           (unique)
--   a turn that ended has finished_at; an answered turn has its answer_ref  (checks)
-- ask_app gets no DELETE: rows are never deleted by the service.

CREATE TABLE ask.conversation (
    conversation_id  text PRIMARY KEY CHECK (conversation_id ~ '^cnv_[0-9a-f]{32}$'),
    owner_sub        text NOT NULL CHECK (length(owner_sub) BETWEEN 1 AND 255),
    wall_scope       text NOT NULL CHECK (wall_scope ~ '^(eu|us)-[a-z0-9_]{1,40}$'),
    agent            text NOT NULL CHECK (agent IN ('research', 'risk', 'client', 'trading', 'ops')),
    time_mode        text NOT NULL CHECK (time_mode IN ('latest', 'fixed')),
    as_of            date,
    known_at         timestamptz,
    created_at       timestamptz NOT NULL,
    last_turn_at     timestamptz NOT NULL,
    CONSTRAINT conversation_time_pair CHECK (
        (time_mode = 'latest' AND as_of IS NULL AND known_at IS NULL)
        OR (time_mode = 'fixed' AND as_of IS NOT NULL AND known_at IS NOT NULL))
);

CREATE INDEX conversation_by_owner ON ask.conversation (owner_sub, last_turn_at);

CREATE TABLE ask.turn (
    turn_id            text PRIMARY KEY CHECK (turn_id ~ '^trn_[0-9a-f]{32}$'),
    conversation_id    text NOT NULL REFERENCES ask.conversation (conversation_id),
    seq                integer NOT NULL CHECK (seq >= 1),
    owner_sub          text NOT NULL,
    agent              text NOT NULL CHECK (agent IN ('research', 'risk', 'client', 'trading', 'ops')),
    routed             text NOT NULL CHECK (routed IN ('automatic', 'chosen')),
    route_reason_code  text CHECK (route_reason_code IN ('role_default', 'similarity', 'rule')),
    -- local or hosted; stub is a backend of the local route and is kept as such, so that a later
    -- read can show engine "stub" (api/ask-service.md, section 9).
    model_route        text CHECK (model_route IN ('local', 'hosted', 'stub')),
    status             text NOT NULL CHECK (status IN ('received', 'running', 'filing', 'answered', 'refused',
                                                       'failed', 'cancelled', 'interrupted', 'not_recorded')),
    session_id         text CHECK (session_id ~ '^ses_[0-9a-f]{32}$'),
    run_id             text CHECK (run_id ~ '^run_[0-9a-f]{32}$'),
    question_ref       text CHECK (question_ref ~ '^evt_[0-9a-f]{32}$'),
    answer_ref         text CHECK (answer_ref ~ '^evt_[0-9a-f]{32}$'),
    refusal_code       text CHECK (refusal_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    evidence_state     text CHECK (evidence_state IN ('verified', 'incomplete')),
    created_at         timestamptz,
    finished_at        timestamptz,
    CONSTRAINT turn_number_unique UNIQUE (conversation_id, seq),
    CONSTRAINT turn_chosen_has_no_reason CHECK (routed = 'automatic' OR route_reason_code IS NULL),
    CONSTRAINT turn_ended_has_time CHECK (
        status IN ('received', 'running', 'filing') OR finished_at IS NOT NULL),
    CONSTRAINT turn_answered_has_receipt CHECK (status <> 'answered' OR answer_ref IS NOT NULL)
);

CREATE INDEX turn_by_owner_in_progress ON ask.turn (owner_sub) WHERE status IN ('received', 'running', 'filing');
CREATE INDEX turn_by_conversation ON ask.turn (conversation_id, seq);

-- A turn has the owner of its conversation.
CREATE FUNCTION ask.turn_owner_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM ask.conversation c
                   WHERE c.conversation_id = NEW.conversation_id AND c.owner_sub = NEW.owner_sub) THEN
        RAISE EXCEPTION 'a turn has the owner of its conversation' USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.turn_id, NEW.conversation_id, NEW.seq, NEW.owner_sub)
                            IS DISTINCT FROM (OLD.turn_id, OLD.conversation_id, OLD.seq, OLD.owner_sub) THEN
        RAISE EXCEPTION 'the ids and the owner of a turn never change' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER turn_owner_guard BEFORE INSERT OR UPDATE ON ask.turn
    FOR EACH ROW EXECUTE FUNCTION ask.turn_owner_guard();

GRANT USAGE ON SCHEMA ask TO ask_app;
GRANT SELECT, INSERT ON ask.conversation, ask.turn TO ask_app;
GRANT UPDATE (last_turn_at) ON ask.conversation TO ask_app;
GRANT UPDATE (agent, model_route, status, session_id, run_id, answer_ref, refusal_code, evidence_state, finished_at)
    ON ask.turn TO ask_app;
