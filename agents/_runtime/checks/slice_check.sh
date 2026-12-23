#!/usr/bin/env bash
# The slice check of branch 20 (ART-12) on a running platform, cell EU. A test client plays
# ask-service: it opens a run at the real gateway with the real session token of rob.risk in
# eu-m001, starts the real agent container agent-risk-m001-eu, and reads the answer of record.
# Run from the repository root after the one command and the welcome banner, with either local
# route (branch 28: the gateway's LOCAL_ROUTE decides which answer checks apply):
#
#   docker compose up --build -d                               (default: the real local model)
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d          (the stub model)
#   sh agents/_runtime/checks/slice_check.sh
#   COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/slice_check.sh
#
# With the stub the answer of record is every statement of the envelope, in order, one citation
# per fact. With llama (LLM-32, ARK-12 in L4) it is the real model's text: at least one
# citation, every cited fact in the envelope, every figure of the text in the envelope's facts.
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
case "$route" in
  stub)  echo "ok    llm-gateway-eu runs the stub model (LOCAL_ROUTE=stub)" ;;
  llama) echo "ok    llm-gateway-eu runs the local model (LOCAL_ROUTE=llama)" ;;
  *)     echo "FAIL  llm-gateway-eu is not running or LOCAL_ROUTE is '${route:-?}'"; exit 1 ;;
esac

person="$($COMPOSE exec -T portal-eu python - signin < "$SCRIPT" | tr -d '\r')" \
  || { echo "FAIL  rob.risk could not sign in: $person"; exit 1; }
echo "ok    rob.risk signed in through ifp-portal-eu; token exchanged for ifp-platform-eu"

$COMPOSE exec -T -e "PERSON_TOKEN=$person" -e "LOCAL_ROUTE=$route" ask-service-eu python - turn < "$SCRIPT"
code=$?

if [ "$code" -eq 0 ]; then echo "agent runtime slice check: all ok"; else echo "agent runtime slice check: FAIL"; fi
exit "$code"
