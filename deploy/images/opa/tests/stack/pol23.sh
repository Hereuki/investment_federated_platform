#!/bin/sh
# POL-23 (L3): stop opa-eu, ask the slice question; it is refused "policy not available"
# (no answer means no; design 2.3).
#
#   sh deploy/images/opa/tests/stack/pol23.sh [project]       (default project: ifp)
#   sh deploy/images/opa/tests/stack/pol23.sh ifp-main
#
# It STOPS opa-eu of the given project and starts it again at the end, so it is run by the
# integrator, never while someone uses the stack.
#
#   SLICE_ASK   the command that asks the slice question as rob.risk in context eu-m001 and
#               prints the HTTP status and the error code of POST /v1/turns, for example
#               "503 policy_unavailable". Default: stack/slice_ask.py in portal-eu of the
#               project (the sign-in and the portal call of services/ask-service/checks/
#               slice_check.py).
#
# What must happen: POST /v1/turns answers 503 with the code policy_unavailable (the session
# service cannot reach OPA: api/session-service.md, 5.3, step 5; api/ask-service.md, 5.3,
# check 11), no session token is issued and no model is called.

set -u
export MSYS_NO_PATHCONV=1
PROJECT=${1:-ifp}

here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../../../.." && pwd)"
if [ -z "${SLICE_ASK:-}" ]; then
    SC_B64="$(base64 < "$root/services/ask-service/checks/slice_check.py" | tr -d '\n')"
    export SC_B64
    SLICE_ASK="docker compose -p '$PROJECT' exec -T -e SC_B64 portal-eu python - < '$here/slice_ask.py'"
fi

docker compose -p "$PROJECT" stop opa-eu || exit 1
answer=$(sh -c "$SLICE_ASK" 2>/dev/null)
# docker start, not "docker compose start": Compose refuses that for every service of the project
# ("no such service: image-opa"; each service depends on its image builder, which has scale 0).
docker start "$(docker compose -p "$PROJECT" ps -a -q opa-eu | head -n 1)" >/dev/null

case "$answer" in
    "503 policy_unavailable"*) echo "ok    pol23 with opa-eu stopped the slice question is refused: $answer"; exit 0 ;;
    *) echo "FAIL  pol23 with opa-eu stopped the slice question got: $answer"; exit 1 ;;
esac
