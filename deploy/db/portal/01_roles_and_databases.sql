-- portal-db-<cell>: the portal's own data. data-model.md, sections 1 and 7.
-- Runs once, as superuser, at first start. Creates roles and the database only.
-- The Django tables live in schema "public" and are created by portal-migrate
-- as portal_owner (the database owner owns schema "public").

CREATE ROLE portal_owner LOGIN PASSWORD :'pw_portal_owner';
CREATE ROLE portal_app   LOGIN PASSWORD :'pw_portal_app';

CREATE DATABASE portal OWNER portal_owner ENCODING 'UTF8';
ALTER DATABASE portal SET timezone = 'UTC';

-- Each role may connect only to its own database.
REVOKE ALL ON DATABASE portal FROM PUBLIC;
GRANT CONNECT ON DATABASE portal TO portal_app;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;
