-- record-db-<cell>: the superuser signs in through the server's own socket only.
-- docs/test-plans/db-record.md, DBR-04: "Sign in over the network as the superuser: refused".
--
-- The image's pg_hba.conf trusts the local socket and asks every network connection for a
-- password. A role without a password can therefore not sign in over the network at all,
-- whatever password is tried; "docker compose exec record-db-<cell> psql -U postgres" still
-- works. The first-start scripts and the health check use the local socket and need no password.
-- The same step as audit/02_superuser_local_only.sql. Runs last, as superuser, at first start.

ALTER ROLE CURRENT_USER PASSWORD NULL;
