-- live-db-<cell>: latest tick values. data-model.md, sections 1 and 4.
-- Runs once, as superuser, at first start. Creates roles, the database and its
-- empty schema only. The table and its row-level security come from tick-ingest's
-- own migrations, applied as live_owner.

CREATE ROLE live_owner  LOGIN PASSWORD :'pw_live_owner';
CREATE ROLE live_writer LOGIN PASSWORD :'pw_live_writer';
CREATE ROLE live_reader LOGIN PASSWORD :'pw_live_reader';

CREATE DATABASE live OWNER live_owner ENCODING 'UTF8';
ALTER DATABASE live SET timezone = 'UTC';

-- Each role may connect only to its own database.
REVOKE ALL ON DATABASE live FROM PUBLIC;
GRANT CONNECT ON DATABASE live TO live_writer, live_reader;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;

\connect live

CREATE SCHEMA live AUTHORIZATION live_owner;
