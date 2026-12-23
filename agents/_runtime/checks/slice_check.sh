#!/usr/bin/env bash
# The slice check of branch 20 (ART-12) on a running platform, cell EU. A test client plays
# ask-service: it opens a run at the real gateway with the real session token of rob.risk in
# eu-m001, starts the real agent container agent-risk-m001-eu, and reads the answer of record.
# Run from the repository root after the one command (with IFP_LOCAL_ROUTE=stub) and the
# welcome banner:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d          (the stub model; branch 28 builds llama)
#   sh agents/_runtime/checks/slice_check.sh
#   COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/slice_check.sh
#
# It changes nothing but what a turn changes: one session opened and closed, one run at the
# gateway, one query answered and audited. The phases run in the containers that hold the right
# key and network (checks/slice_check.py says which and why):
#
#   portal-eu        rob.risk signs in (authorization code flow + PKCE), token exchanged
#   ask-service-eu   session (holder agent-risk-m001, run, question hash); the build's stamps
#                    from registry-api; the run opened at llm-gateway; the agent started over
#                    its own network and its event stream read; the answer of record fetched and
#                    its envelope verified and compared with risk-slice; the session closed
#
# One line "ok" or "FAIL" per check, then the answer of record; exit code 0 only when all are ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$here/slice_check.py"

route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
if [ "$route" != "stub" ]; then
  echo "FAIL  llm-gateway-eu runs LOCAL_ROUTE=${route:-?}: start the stack with IFP_LOCAL_ROUTE=stub (the llama route is branch 28)"
  exit 1
fi
echo "ok    llm-gateway-eu runs the stub model (LOCAL_ROUTE=stub)"

person="$($COMPOSE exec -T portal-eu python - signin < "$SCRIPT" | tr -d '\r')" \
  || { echo "FAIL  rob.risk could not sign in: $person"; exit 1; }
echo "ok    rob.risk signed in through ifp-portal-eu; token exchanged for ifp-platform-eu"

$COMPOSE exec -T -e "PERSON_TOKEN=$person" ask-service-eu python - turn < "$SCRIPT"
code=$?

if [ "$code" -eq 0 ]; then echo "agent runtime slice check: all ok"; else echo "agent runtime slice check: FAIL"; fi
exit "$code"
