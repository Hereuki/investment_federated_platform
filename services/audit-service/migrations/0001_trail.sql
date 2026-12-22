-- The audit trail of one cell: schema aud of database audit.
-- docs/contracts/data-model.md, section 6; docs/contracts/api/audit-service.md, sections 4 and 7.
-- Applied by audit-service at start, signed in as audit_owner (ifp_common.migrate, lock 7801).
-- The roles, the database and the empty schema come from deploy/db/audit/.

-- ---------------------------------------------------------------------------
-- aud.event: the hash chain
-- ---------------------------------------------------------------------------
CREATE TABLE aud.event (
    seq             bigint      PRIMARY KEY CHECK (seq >= 1),
    event_id        text        NOT NULL UNIQUE,
    event_time      timestamptz NOT NULL,
    event_type      text        NOT NULL,
    service         text        NOT NULL,
    actor           text,
    session_id      text,
    run_id          text,
    turn_id         text,
    conversation_id text,
    wall_scope      text,
    build_id        text,
    operation       text,
    decision_id     text,
    outcome         text        NOT NULL CHECK (outcome IN ('ok', 'refused', 'error')),
    reason_code     text,
    pair_of         text,
    fields          jsonb       NOT NULL DEFAULT '{}',
    payload_refs    jsonb       NOT NULL DEFAULT '[]',
    prev_hash       bytea       NOT NULL CHECK (octet_length(prev_hash) = 32),
    hash            bytea       NOT NULL CHECK (octet_length(hash) = 32)
);

-- One closed event per opened event; one filed answer per turn. The service checks both
-- under the chain lock; these indexes hold the rule even if that check were skipped.
CREATE UNIQUE INDEX event_pair_of_once ON aud.event (pair_of) WHERE pair_of IS NOT NULL;
CREATE UNIQUE INDEX event_answer_once ON aud.event (turn_id) WHERE event_type = 'answer.filed';
-- The look-up of POST /v1/answers: which query.closed event recorded an envelope.
CREATE INDEX event_envelope_id ON aud.event ((fields ->> 'envelope_id')) WHERE (fields ->> 'envelope_id') IS NOT NULL;
CREATE INDEX event_session_id ON aud.event (session_id, seq) WHERE session_id IS NOT NULL;
CREATE INDEX event_turn_id ON aud.event (turn_id, seq) WHERE turn_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- aud.payload, aud.payload_share: text and envelopes, encrypted per person
-- ---------------------------------------------------------------------------
CREATE TABLE aud.payload (
    payload_id   text        PRIMARY KEY,
    event_id     text        NOT NULL,
    kind         text        NOT NULL CHECK (kind IN ('question', 'answer', 'prompt', 'response', 'envelope',
                                                      'parameters', 'history')),
    ciphertext   bytea       NOT NULL,
    nonce        bytea       NOT NULL CHECK (octet_length(nonce) = 12),
    content_hmac text        NOT NULL,
    byte_length  integer     NOT NULL CHECK (byte_length >= 0),
    created_at   timestamptz NOT NULL
);
CREATE INDEX payload_event_id ON aud.payload (event_id);

CREATE TABLE aud.payload_share (
    payload_id    text  NOT NULL,
    subject_id    text  NOT NULL,
    wrapped_share bytea NOT NULL,   -- zero length: the subject was erased before the payload came
    nonce         bytea NOT NULL,
    PRIMARY KEY (payload_id, subject_id)
);
CREATE INDEX payload_share_subject_id ON aud.payload_share (subject_id);

-- ---------------------------------------------------------------------------
-- aud.subject_key: one key per data subject; erasure sets the key to NULL
-- ---------------------------------------------------------------------------
CREATE TABLE aud.subject_key (
    subject_id          text        PRIMARY KEY,
    wrapped_key         bytea,
    nonce               bytea,
    created_at          timestamptz NOT NULL,
    destroyed_at        timestamptz,
    destroy_approval_id text,
    -- A row is either whole (a key, no destruction) or destroyed (no key, when and by which approval).
    CHECK ((wrapped_key IS NULL) = (nonce IS NULL)),
    CHECK ((wrapped_key IS NULL) = (destroyed_at IS NOT NULL)),
    CHECK ((wrapped_key IS NULL) = (destroy_approval_id IS NOT NULL))
);
-- One approval destroys one key.
CREATE UNIQUE INDEX subject_key_approval_once ON aud.subject_key (destroy_approval_id)
    WHERE destroy_approval_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- aud.anchor: what audit-anchor acknowledged
-- ---------------------------------------------------------------------------
CREATE TABLE aud.anchor (
    seq         bigint      PRIMARY KEY,
    hash        bytea       NOT NULL CHECK (octet_length(hash) = 32),
    anchored_at timestamptz NOT NULL,
    ack         text        NOT NULL
);

-- ---------------------------------------------------------------------------
-- Append-only: UPDATE, DELETE and TRUNCATE are refused, whoever asks
-- ---------------------------------------------------------------------------
CREATE FUNCTION aud.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'ifp:append_only';
END
$$;

CREATE TRIGGER event_append_only BEFORE UPDATE OR DELETE ON aud.event
    FOR EACH ROW EXECUTE FUNCTION aud.refuse_change();
CREATE TRIGGER event_no_truncate BEFORE TRUNCATE ON aud.event
    FOR EACH STATEMENT EXECUTE FUNCTION aud.refuse_change();

CREATE TRIGGER payload_append_only BEFORE UPDATE OR DELETE ON aud.payload
    FOR EACH ROW EXECUTE FUNCTION aud.refuse_change();
CREATE TRIGGER payload_no_truncate BEFORE TRUNCATE ON aud.payload
    FOR EACH STATEMENT EXECUTE FUNCTION aud.refuse_change();

CREATE TRIGGER payload_share_append_only BEFORE UPDATE OR DELETE ON aud.payload_share
    FOR EACH ROW EXECUTE FUNCTION aud.refuse_change();
CREATE TRIGGER payload_share_no_truncate BEFORE TRUNCATE ON aud.payload_share
    FOR EACH STATEMENT EXECUTE FUNCTION aud.refuse_change();

CREATE TRIGGER anchor_append_only BEFORE UPDATE OR DELETE ON aud.anchor
    FOR EACH ROW EXECUTE FUNCTION aud.refuse_change();
CREATE TRIGGER anchor_no_truncate BEFORE TRUNCATE ON aud.anchor
    FOR EACH STATEMENT EXECUTE FUNCTION aud.refuse_change();

-- A key row is never deleted. The one change it allows is its destruction.
CREATE FUNCTION aud.key_destroy_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.wrapped_key IS NOT NULL
       AND NEW.wrapped_key IS NULL AND NEW.nonce IS NULL
       AND NEW.destroyed_at IS NOT NULL AND NEW.destroy_approval_id IS NOT NULL
       AND NEW.subject_id = OLD.subject_id AND NEW.created_at = OLD.created_at THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'ifp:key_destroy_only';
END
$$;

CREATE TRIGGER subject_key_destroy_only BEFORE UPDATE ON aud.subject_key
    FOR EACH ROW EXECUTE FUNCTION aud.key_destroy_only();
CREATE TRIGGER subject_key_no_delete BEFORE DELETE ON aud.subject_key
    FOR EACH ROW EXECUTE FUNCTION aud.refuse_change();
CREATE TRIGGER subject_key_no_truncate BEFORE TRUNCATE ON aud.subject_key
    FOR EACH STATEMENT EXECUTE FUNCTION aud.refuse_change();

-- ---------------------------------------------------------------------------
-- One chain: a new event is the next seq and names the hash before it
-- ---------------------------------------------------------------------------
CREATE FUNCTION aud.chain_link() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    last_seq  bigint;
    last_hash bytea;
BEGIN
    SELECT seq, hash INTO last_seq, last_hash FROM aud.event ORDER BY seq DESC LIMIT 1;
    IF last_seq IS NULL THEN
        IF NEW.seq <> 1 OR NEW.prev_hash <> decode(repeat('00', 32), 'hex') THEN
            RAISE EXCEPTION 'ifp:chain_link';
        END IF;
    ELSIF NEW.seq <> last_seq + 1 OR NEW.prev_hash <> last_hash THEN
        RAISE EXCEPTION 'ifp:chain_link';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER event_chain_link BEFORE INSERT ON aud.event
    FOR EACH ROW EXECUTE FUNCTION aud.chain_link();

-- ---------------------------------------------------------------------------
-- Rights of audit_writer: INSERT and SELECT; on the key table also the UPDATE of the four
-- columns an erasure sets. No DELETE, no TRUNCATE, nothing on schema_migration.
-- ---------------------------------------------------------------------------
GRANT USAGE ON SCHEMA aud TO audit_writer;
GRANT SELECT, INSERT ON aud.event, aud.payload, aud.payload_share, aud.anchor, aud.subject_key TO audit_writer;
GRANT UPDATE (wrapped_key, nonce, destroyed_at, destroy_approval_id) ON aud.subject_key TO audit_writer;
