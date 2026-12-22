-- audit-db-<cell>: the audit trail. data-model.md, sections 1 and 6.
-- Runs once, as superuser, at first start. Creates roles, the database and its
-- empty schema only. Tables and the append-only triggers come from
-- audit-service's own migrations, applied as audit_owner.

CREATE ROLE audit_owner  LOGIN PASSWORD :'pw_audit_owner';
CREATE ROLE audit_writer LOGIN PASSWORD :'pw_audit_writer';

CREATE DATABASE audit OWNER audit_owner ENCODING 'UTF8';
ALTER DATABASE audit SET timezone = 'UTC';

-- Each role may connect only to its own database.
REVOKE ALL ON DATABASE audit FROM PUBLIC;
GRANT CONNECT ON DATABASE audit TO audit_writer;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;

\connect audit

CREATE SCHEMA aud AUTHORIZATION audit_owner;

-- Erasure (api/audit-service.md, 5.6). When audit-service destroys a person's key, the old
-- row version is still in the write-ahead log (WAL) of this server. After an erasure the
-- service ends the current WAL segment (pg_switch_wal) and asks for a checkpoint; the server
-- then removes the ended segment instead of keeping it for reuse (wal_recycle = off). The two
-- rights below let audit_writer do exactly that; neither lets it read or change data.
GRANT pg_checkpoint TO audit_writer;
GRANT EXECUTE ON FUNCTION pg_catalog.pg_switch_wal() TO audit_writer;
ALTER SYSTEM SET wal_recycle = off;
