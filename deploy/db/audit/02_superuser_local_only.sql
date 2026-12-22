-- audit-db-<cell>: the superuser signs in through the server's own socket only.
-- docs/test-plans/db-audit.md: "What it must refuse: sign-in as a superuser from the network".
--
-- The image's pg_hba.conf trusts the local socket and asks every network connection for a
-- password. A role without a password can therefore not sign in over the network at all,
-- whatever password is tried; "docker compose exec audit-db-<cell> psql -U postgres" still
-- works. The first-start scripts and the health check use the local socket and need no password.
-- Runs last, as superuser, at first start.

ALTER ROLE CURRENT_USER PASSWORD NULL;
