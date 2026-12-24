-- platform-db-<cell>: the superuser signs in through the server's own socket only.
-- docs/test-plans/db-platform.md, DBP-04: "Sign in as the superuser over the network: refused".
--
-- The image's pg_hba.conf trusts the local socket and asks every network connection for a
-- password. A role without a password can therefore not sign in over the network at all,
-- whatever password is tried; "docker compose exec platform-db-<cell> psql -U postgres" still
-- works. The first-start scripts and the health check use the local socket and need no password.
-- The same step as audit/02_superuser_local_only.sql (branch 39, left-out.md 6, item 22). Runs
-- last, as superuser, at first start.

ALTER ROLE CURRENT_USER PASSWORD NULL;
