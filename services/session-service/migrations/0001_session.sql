-- Database session, schema ses (data-model.md, section 5.3). Applied as session_owner.

CREATE TABLE ses.session (
    sid                text PRIMARY KEY,
    kind               text NOT NULL CHECK (kind IN ('agent', 'steward', 'system', 'build_test', 'xregion')),
    sub                text NOT NULL,
    agent              text,
    projection         text,
    contract           text,
    holder             text,
    wall_scope         text NOT NULL,
    all_walls          boolean NOT NULL,
    purpose            text NOT NULL,
    run_id             text,
    conversation_id    text,
    turn_id            text,
    approval_id        text,
    policy_decision_id text NOT NULL,
    issued_at          timestamptz NOT NULL,
    expires_at         timestamptz NOT NULL,
    closed_at          timestamptz,
    close_reason       text CHECK (close_reason IN
                           ('answer_filed', 'work_done', 'turn_failed', 'cancelled', 'revoked', 'expired'))
);

CREATE TABLE ses.approval (
    approval_id        text PRIMARY KEY,
    kind               text NOT NULL,
    cell               text NOT NULL,
    status             text NOT NULL,
    requested_by       text NOT NULL,
    requested_at       timestamptz NOT NULL,
    request_auth_time  timestamptz,
    target             jsonb NOT NULL,
    reason_code        text NOT NULL,
    decided_by         text,
    decided_at         timestamptz,
    decision_auth_time timestamptz,
    valid_until        timestamptz,
    used_at            timestamptz,
    CHECK (decided_by IS NULL OR decided_by <> requested_by)
);

GRANT USAGE ON SCHEMA ses TO session_app;
GRANT SELECT, INSERT, UPDATE ON ses.session, ses.approval TO session_app;
