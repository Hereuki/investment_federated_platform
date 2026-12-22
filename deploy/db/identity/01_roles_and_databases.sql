-- identity-db (global): Keycloak's database. data-model.md, section 8.
-- Runs once, as superuser, at first start. Creates the role and the database only;
-- Keycloak creates and migrates its own tables.

CREATE ROLE keycloak LOGIN PASSWORD :'pw_keycloak';

CREATE DATABASE keycloak OWNER keycloak ENCODING 'UTF8';
ALTER DATABASE keycloak SET timezone = 'UTC';

-- Each role may connect only to its own database.
REVOKE ALL ON DATABASE keycloak FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;
