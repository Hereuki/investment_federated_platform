-- platform-db-<cell>: bookkeeping of the access zone. data-model.md, sections 1 and 5.
-- Four databases, each with an owner role (migrations only) and an app role.
-- Runs once, as superuser, at first start. Creates roles, databases and empty
-- schemas only. Each service applies its own migrations as its owner role.

CREATE ROLE registry_owner LOGIN PASSWORD :'pw_registry_owner';
CREATE ROLE registry_app   LOGIN PASSWORD :'pw_registry_app';
CREATE ROLE catalog_owner  LOGIN PASSWORD :'pw_catalog_owner';
CREATE ROLE catalog_app    LOGIN PASSWORD :'pw_catalog_app';
CREATE ROLE session_owner  LOGIN PASSWORD :'pw_session_owner';
CREATE ROLE session_app    LOGIN PASSWORD :'pw_session_app';
CREATE ROLE ask_owner      LOGIN PASSWORD :'pw_ask_owner';
CREATE ROLE ask_app        LOGIN PASSWORD :'pw_ask_app';

CREATE DATABASE registry OWNER registry_owner ENCODING 'UTF8';
CREATE DATABASE catalog  OWNER catalog_owner  ENCODING 'UTF8';
CREATE DATABASE session  OWNER session_owner  ENCODING 'UTF8';
CREATE DATABASE ask      OWNER ask_owner      ENCODING 'UTF8';

ALTER DATABASE registry SET timezone = 'UTC';
ALTER DATABASE catalog  SET timezone = 'UTC';
ALTER DATABASE session  SET timezone = 'UTC';
ALTER DATABASE ask      SET timezone = 'UTC';

-- No role can connect to another service's database.
REVOKE ALL ON DATABASE registry FROM PUBLIC;
REVOKE ALL ON DATABASE catalog  FROM PUBLIC;
REVOKE ALL ON DATABASE session  FROM PUBLIC;
REVOKE ALL ON DATABASE ask      FROM PUBLIC;
GRANT CONNECT ON DATABASE registry TO registry_app;
GRANT CONNECT ON DATABASE catalog  TO catalog_app;
GRANT CONNECT ON DATABASE session  TO session_app;
GRANT CONNECT ON DATABASE ask      TO ask_app;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;

\connect registry
CREATE SCHEMA reg AUTHORIZATION registry_owner;

\connect catalog
CREATE SCHEMA cat AUTHORIZATION catalog_owner;

\connect session
CREATE SCHEMA ses AUTHORIZATION session_owner;

\connect ask
CREATE SCHEMA ask AUTHORIZATION ask_owner;
