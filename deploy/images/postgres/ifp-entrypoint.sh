#!/bin/sh
# Entrypoint of ifp/postgres. Checks the configuration, then hands over to the
# entrypoint of the PostgreSQL image.
#
# Why it exists: the PostgreSQL image runs its first-start scripts only once.
# If they stop half way (for example because a password variable is missing),
# the next start would skip them and the server would run without its roles.
# So this script
#   - refuses to start a first start with a missing setting (nothing is written),
#   - refuses to start on data whose first start did not finish.
set -eu

DB_ROOT=/opt/ifp/db

say() { echo "ifp/postgres: $*" >&2; }

# Anything other than the database server (for example "psql" or "sh") is passed through.
case "${1:-postgres}" in
  postgres|-*) ;;
  *) exec docker-entrypoint.sh "$@" ;;
esac

role="${IFP_DB_ROLE:-}"
if [ -z "$role" ] || [ ! -d "$DB_ROOT/$role" ]; then
  say "IFP_DB_ROLE is '${role}'. It must be one of: $(ls "$DB_ROOT" | grep -v '\.md$' | tr '\n' ' ')"
  exit 64
fi

# The marker sits at the top of the data volume (mounted at /var/lib/postgresql).
marker="${IFP_PG_MARKER:-/var/lib/postgresql/ifp-first-start.done}"

if [ -s "$PGDATA/PG_VERSION" ]; then
  if [ ! -f "$marker" ]; then
    say "the data folder exists but the first start did not finish."
    say "Remove this server's volume (docker compose down -v) and start again."
    exit 65
  fi
  done_role="$(cat "$marker" 2>/dev/null || true)"
  if [ "$done_role" != "$role" ]; then
    say "this data was created for IFP_DB_ROLE='${done_role}', not '${role}'."
    say "Use the right volume, or remove it (docker compose down -v) and start again."
    exit 66
  fi
else
  # First start: every setting the scripts need must be present before initdb runs.
  missing=""
  if [ -z "${POSTGRES_PASSWORD:-}" ]; then missing="POSTGRES_PASSWORD"; fi
  while read -r name; do
    case "$name" in ''|'#'*) continue ;; esac
    eval "value=\${$name:-}"
    if [ -z "$value" ]; then missing="$missing $name"; fi
  done < "$DB_ROOT/$role/env.required"
  if [ -n "$missing" ]; then
    say "the first start of a '${role}' server needs these variables, and they are empty: ${missing# }"
    exit 64
  fi
  if [ "$role" = "record" ]; then
    case "${IFP_REGION:-}" in
      EU|US) ;;
      *) say "IFP_REGION must be EU or US for a 'record' server."; exit 64 ;;
    esac
  fi
fi

exec docker-entrypoint.sh "$@"
