-- serving-db-<cell>: per-build tables. data-model.md, sections 1 and 3.1.
-- Runs once, as superuser, at first start. Creates roles, the database, the
-- vector extension and the empty schema "ctl". Build schemas (b_<32 hex>) are
-- made later by projection-builder.

-- Nobody signs in as these two.
CREATE ROLE build_admin NOLOGIN CREATEROLE;   -- owns the functions of 02_build_functions.sql
CREATE ROLE build_owner NOLOGIN;              -- owns every locked build

CREATE ROLE builder        LOGIN PASSWORD :'pw_builder';
CREATE ROLE build_verifier LOGIN PASSWORD :'pw_build_verifier';

-- build_verifier reads everything and writes nothing.
GRANT pg_read_all_data TO build_verifier;

-- What the three functions need in order to work as build_admin:
GRANT builder     TO build_admin;             -- take over a schema the builder owns
GRANT build_owner TO build_admin;             -- hand it to build_owner
GRANT pg_signal_backend TO build_admin;       -- end a reader's connections before a drop

CREATE DATABASE serving OWNER build_admin ENCODING 'UTF8';
ALTER DATABASE serving SET timezone = 'UTC';

-- Each role may connect only to its own database.
REVOKE ALL ON DATABASE serving FROM PUBLIC;
GRANT CONNECT, CREATE ON DATABASE serving TO builder;       -- the builder creates build schemas
GRANT CONNECT ON DATABASE serving TO build_verifier;
GRANT CREATE ON DATABASE serving TO build_owner;            -- needed to own a schema
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;

\connect serving

-- pgvector (type "vector" and its operators live in schema "public").
CREATE EXTENSION vector;

CREATE SCHEMA ctl AUTHORIZATION build_admin;
GRANT USAGE ON SCHEMA ctl TO builder;
