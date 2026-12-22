#!/bin/sh
# Installed as /usr/local/bin/pg_isready, in front of PostgreSQL's own tool.
#
# The health check of every database server is "pg_isready -U postgres -d postgres".
# During the very first start PostgreSQL runs a temporary server (local socket only)
# while the first-start scripts create roles and databases. The plain tool would
# already answer "accepting connections" then. This guard answers "not ready" until
# the first-start scripts have finished, and asks over TCP, the way services connect.
marker="${IFP_PG_MARKER:-/var/lib/postgresql/ifp-first-start.done}"
if [ ! -f "$marker" ]; then
  echo "first start has not finished" >&2
  exit 1
fi
exec /usr/lib/postgresql/18/bin/pg_isready -h 127.0.0.1 "$@"
