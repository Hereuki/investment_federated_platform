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
