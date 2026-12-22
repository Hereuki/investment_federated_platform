#!/bin/sh
# Runs once, when the data folder is empty, as part of the PostgreSQL image's
# first start. Applies deploy/db/<IFP_DB_ROLE>/*.sql in name order as superuser.
#
# Passwords and other values reach the SQL as psql variables:
#   IFP_PW_RECORD_OWNER -> :'pw_record_owner'      IFP_REGION -> :'region'
# The names each server kind needs are listed in deploy/db/<role>/env.required.
#
# psql reads each value from the environment itself ("\getenv <variable> <NAME>"). No value
# is written on a command line, so no password shows in the process list of the container.
set -eu

DB_ROOT=/opt/ifp/db
role="${IFP_DB_ROLE:?IFP_DB_ROLE is not set}"
dir="$DB_ROOT/$role"

newline='
'
prelude=''
while read -r name; do
  case "$name" in ''|'#'*) continue ;; esac
  eval "value=\${$name:-}"
  if [ -z "$value" ]; then
    echo "ifp/postgres: $name is empty" >&2
    exit 1
  fi
  var="$(printf '%s' "$name" | tr 'A-Z' 'a-z' | sed 's/^ifp_//')"
  prelude="${prelude}\\getenv ${var} ${name}${newline}"
done < "$dir/env.required"

for file in "$dir"/*.sql; do
  echo "ifp/postgres: first start ($role): $(basename "$file")"
  printf '%s\\i %s\n' "$prelude" "$file" |
    PGHOST='' PGHOSTADDR='' psql -v ON_ERROR_STOP=1 --no-psqlrc --quiet \
      --username "${POSTGRES_USER:-postgres}" --dbname postgres -f -
done

# Written last. The entrypoint and the health check look for it.
marker="${IFP_PG_MARKER:-/var/lib/postgresql/ifp-first-start.done}"
printf '%s\n' "$role" > "$marker.tmp"
mv "$marker.tmp" "$marker"
echo "ifp/postgres: first start ($role) finished"
