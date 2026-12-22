#!/bin/sh
# POL-23 (L3): stop opa-eu, ask the slice question; it is refused "policy not available"
# (no answer means no; design 2.3). Expected to fail until 21 feat/agents-ask-service.
#
#   sh deploy/images/opa/tests/stack/pol23.sh [project]       (default project: ifp)
#
# It STOPS opa-eu of the given project and starts it again at the end, so it is run by the
# integrator on a slim cell (L3), never while someone uses the stack. Not run in branch 07.
#
# The slice question is asked by the L3 harness of branch 21 ("slim-tests asks the slice
# question with the risk analyst's Keycloak token", docs/plan/delivery-plan.md, branch 21):
#
#   SLICE_ASK   the command that asks the slice question as rob.risk in context eu-m001 and
#               prints the HTTP status and the error code of POST /v1/turns, for example
#               "503 policy_unavailable". Until branch 21 gives it, the case fails.
#
# What must happen: POST /v1/turns answers 503 with the code policy_unavailable (the session
# service cannot reach OPA: api/session-service.md, 5.3, step 5; api/ask-service.md, 5.3,
# check 11), no session token is issued and no model is called.

set -u
export MSYS_NO_PATHCONV=1
PROJECT=${1:-ifp}

if [ -z "${SLICE_ASK:-}" ]; then
    echo "FAIL  pol23 expected to fail until 21 feat/agents-ask-service: no SLICE_ASK command yet"
    exit 1
fi

docker compose -p "$PROJECT" stop opa-eu || exit 1
answer=$(sh -c "$SLICE_ASK" 2>/dev/null)
docker compose -p "$PROJECT" start opa-eu >/dev/null

case "$answer" in
    "503 policy_unavailable"*) echo "ok    pol23 with opa-eu stopped the slice question is refused: $answer"; exit 0 ;;
    *) echo "FAIL  pol23 with opa-eu stopped the slice question got: $answer"; exit 1 ;;
esac
