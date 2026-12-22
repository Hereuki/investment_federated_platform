-- Database session, schema ses: the sessions issued in one cell and the two-person approvals.
-- docs/contracts/data-model.md, section 5.3; docs/contracts/api/session-service.md, section 8.
-- Applied by session-service at start, as session_owner (ifp_common.migrate, lock key 7203).
-- The schema ses exists already (deploy/db/platform/01_roles_and_databases.sql).
--
-- The tables keep the rules that must hold whatever the service does:
--   a session names exactly one wall scope, and the walls of a session are never stored:
--   they are those of the scope (the token carries them)
--   a closed session stays closed: closed_at and close_reason are set once, together
--   a session ends no later than it was issued for (expires_at after issued_at)
--   an approval needs two different people                          (check approval_two_people)
-- session_app gets no DELETE: rows are never deleted by the service (section 5.3).

CREATE TABLE ses.session (
    sid                 text PRIMARY KEY CHECK (sid ~ '^ses_[0-9a-f]{32}$'),
    kind                text NOT NULL CHECK (kind IN ('agent', 'steward', 'system', 'build_test', 'xregion')),
    sub                 text NOT NULL CHECK (sub ~ '^(person|system|service):.+$'),
    agent               text,
    projection          text,
    contract            text,
    holder              text,
    wall_scope          text NOT NULL CHECK (wall_scope ~ '^(eu|us)-[a-z0-9_]{1,40}$'),
    all_walls           boolean NOT NULL,
    purpose             text NOT NULL,
    run_id              text CHECK (run_id ~ '^run_[0-9a-f]{32}$'),
    conversation_id     text CHECK (conversation_id ~ '^cnv_[0-9a-f]{32}$'),
    turn_id             text CHECK (turn_id ~ '^trn_[0-9a-f]{32}$'),
    approval_id         text CHECK (approval_id ~ '^apr_[0-9a-f]{32}$'),
    policy_decision_id  text NOT NULL,
    issued_at           timestamptz NOT NULL,
    expires_at          timestamptz NOT NULL,
    closed_at           timestamptz,
    close_reason        text CHECK (close_reason IN ('answer_filed', 'work_done', 'turn_failed', 'cancelled',
                                                     'revoked', 'expired')),
    CONSTRAINT session_ends_after_it_starts CHECK (expires_at > issued_at),
    CONSTRAINT session_closed_with_reason CHECK ((closed_at IS NULL) = (close_reason IS NULL))
);

-- The expiry sweep looks for open sessions past expires_at; the cross-region budget counts a
-- person's sessions of one kind and day.
CREATE INDEX session_open_by_expiry ON ses.session (expires_at) WHERE closed_at IS NULL;
CREATE INDEX session_by_person ON ses.session (sub, kind, issued_at);
CREATE INDEX session_by_approval ON ses.session (approval_id) WHERE approval_id IS NOT NULL;

-- A close is recorded once: closed_at and close_reason never change after that, and nothing
-- else of a session row ever changes.
CREATE FUNCTION ses.session_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.closed_at IS NOT NULL THEN
        RAISE EXCEPTION 'session % is closed; a closed session does not change', OLD.sid
            USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.sid, NEW.kind, NEW.sub, NEW.agent, NEW.projection, NEW.contract, NEW.holder, NEW.wall_scope,
        NEW.all_walls, NEW.purpose, NEW.run_id, NEW.conversation_id, NEW.turn_id, NEW.approval_id,
        NEW.policy_decision_id, NEW.issued_at, NEW.expires_at)
       IS DISTINCT FROM
       (OLD.sid, OLD.kind, OLD.sub, OLD.agent, OLD.projection, OLD.contract, OLD.holder, OLD.wall_scope,
        OLD.all_walls, OLD.purpose, OLD.run_id, OLD.conversation_id, OLD.turn_id, OLD.approval_id,
        OLD.policy_decision_id, OLD.issued_at, OLD.expires_at) THEN
        RAISE EXCEPTION 'only the close of session % may be recorded', OLD.sid
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER session_guard BEFORE UPDATE ON ses.session
    FOR EACH ROW EXECUTE FUNCTION ses.session_guard();

CREATE TABLE ses.approval (
    approval_id         text PRIMARY KEY CHECK (approval_id ~ '^apr_[0-9a-f]{32}$'),
    kind                text NOT NULL CHECK (kind IN ('all_walls_session', 'restriction_add', 'restriction_remove',
                                                      'erasure')),
    cell                text NOT NULL CHECK (cell IN ('eu', 'us')),
    status              text NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled', 'expired',
                                                        'used')),
    requested_by        text NOT NULL,
    requested_at        timestamptz NOT NULL,
    request_auth_time   timestamptz NOT NULL,
    target              jsonb NOT NULL,
    reason_code         text NOT NULL CHECK (reason_code IN ('inside_information', 'client_instruction',
                                                             'regulatory_request', 'data_subject_request',
                                                             'investigation', 'correction')),
    decided_by          text,
    decided_at          timestamptz,
    decision_auth_time  timestamptz,
    valid_until         timestamptz,
    used_at             timestamptz,
    CONSTRAINT approval_two_people CHECK (decided_by IS NULL OR decided_by <> requested_by)
);

GRANT USAGE ON SCHEMA ses TO session_app;
GRANT SELECT, INSERT ON ses.session, ses.approval TO session_app;
GRANT UPDATE (closed_at, close_reason) ON ses.session TO session_app;
GRANT UPDATE (status, decided_by, decided_at, decision_auth_time, valid_until, used_at) ON ses.approval TO session_app;
