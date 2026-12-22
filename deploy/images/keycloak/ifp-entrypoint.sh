#!/bin/sh
# Entrypoint of ifp/keycloak. Checks the settings the realm import needs, then
# starts Keycloak with the arguments given ("start --import-realm").
#
# The realm file takes the three client secrets from the environment. Keycloak
# leaves an unknown "${NAME}" as it is, which would make the text "${NAME}" the
# secret. So a start without them is refused.
set -eu

case "${1:-}" in
  start|start-dev)
    for name in IFP_KC_SECRET_PORTAL_EU IFP_KC_SECRET_PORTAL_US IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD; do
      eval "value=\${$name:-}"
      if [ -z "$value" ]; then
        echo "ifp/keycloak: $name is not set. Keycloak does not start." >&2
        exit 64
      fi
    done
    ;;
esac

exec /opt/keycloak/bin/kc.sh "$@"
