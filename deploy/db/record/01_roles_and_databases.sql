-- record-db-<cell>: the system of record. data-model.md, sections 1 and 2.1.
-- Runs once, as superuser, at first start. Creates roles, the database and its
-- empty schemas only. Tables, rights on tables, row-level security and triggers
-- come from the record-table migrations, applied by ingest-batch as record_owner.

CREATE ROLE record_owner     LOGIN PASSWORD :'pw_record_owner';
CREATE ROLE ingest_writer    LOGIN PASSWORD :'pw_ingest_writer';
CREATE ROLE tick_writer      LOGIN PASSWORD :'pw_tick_writer';
CREATE ROLE builder_reader   LOGIN PASSWORD :'pw_builder_reader';
CREATE ROLE steward_ro       LOGIN PASSWORD :'pw_steward_ro';
CREATE ROLE steward_allwalls LOGIN PASSWORD :'pw_steward_allwalls';

-- Every role that can sign in gets a statement time limit.
ALTER ROLE record_owner     SET statement_timeout = '60s';
ALTER ROLE ingest_writer    SET statement_timeout = '60s';
ALTER ROLE tick_writer      SET statement_timeout = '60s';
ALTER ROLE builder_reader   SET statement_timeout = '60s';
ALTER ROLE steward_ro       SET statement_timeout = '60s';
ALTER ROLE steward_allwalls SET statement_timeout = '60s';

CREATE DATABASE record OWNER record_owner ENCODING 'UTF8';
ALTER DATABASE record SET timezone = 'UTC';
-- This cell's region, fixed at first start (EU or US).
ALTER DATABASE record SET ifp.region = :'region';

-- Each role may connect only to its own database.
REVOKE ALL ON DATABASE record FROM PUBLIC;
GRANT CONNECT ON DATABASE record
  TO ingest_writer, tick_writer, builder_reader, steward_ro, steward_allwalls;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;

\connect record

CREATE SCHEMA ctl        AUTHORIZATION record_owner;
CREATE SCHEMA rec        AUTHORIZATION record_owner;
CREATE SCHEMA ts         AUTHORIZATION record_owner;
CREATE SCHEMA quarantine AUTHORIZATION record_owner;
CREATE SCHEMA stw        AUTHORIZATION record_owner;
