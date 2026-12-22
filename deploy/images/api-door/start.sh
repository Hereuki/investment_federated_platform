#!/bin/sh
# Start of ifp/api-door: checks the four settings, then runs Caddy.
# A door with a missing setting would listen on the wrong port or forward
# nowhere, so it refuses to start instead.
set -eu

for name in DOOR_PORT DOOR_KEYCLOAK DOOR_SESSION DOOR_QUERY; do
  eval "value=\${$name:-}"
  if [ -z "$value" ]; then
    echo "ifp/api-door: $name is not set. The door does not start." >&2
    exit 64
  fi
done

case "$DOOR_PORT" in
  ''|*[!0-9]*) echo "ifp/api-door: DOOR_PORT must be a port number, got '$DOOR_PORT'." >&2; exit 64 ;;
esac
if [ "$DOOR_PORT" -lt 1024 ] || [ "$DOOR_PORT" -gt 65535 ]; then
  echo "ifp/api-door: DOOR_PORT must be between 1024 and 65535, got '$DOOR_PORT'." >&2
  exit 64
fi

exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile
