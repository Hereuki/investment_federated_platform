#!/usr/bin/env bash
# The slice check of branch 18 on a running platform (QRY-01, QRY-06), cell EU. Run from the
# repository root after the one command and the welcome banner:
#
#   sh services/query-api/checks/slice_check.sh
#   COMPOSE="docker compose -p ifp-main" sh services/query-api/checks/slice_check.sh
#
# It changes nothing but what a turn changes: one session is opened and closed (as ask-service
# does), one query is answered and audited. The phases run in the containers that hold the
# right key and network (checks/slice_check.py says which and why):
#
#   portal-eu            rob.risk signs in (authorization code flow + PKCE), token exchanged
#   ask-service-eu       a session for the Risk agent in eu-m001, with a run and the question hash
#   agent-risk-m001-eu   POST /v1/risk/factor_exposure_changes; the signed envelope verified and
#                        compared with the expected answer of risk-slice
#   ask-service-eu       the session closed (answer_filed)
#   agent-risk-m001-eu   QRY-06: the same token refused, 401 session_closed
#
# One line "ok" or "FAIL" per check; exit code 0 only when every line is ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$here/slice_check.py"
code=0

run() {   # run <service> <phase> [-e NAME=value ...]
  local service="$1" phase="$2"; shift 2
  $COMPOSE exec -T "$@" "$service" python - "$phase" < "$SCRIPT"
}

person="$(run portal-eu signin | tr -d '\r')" || { echo "FAIL  rob.risk could not sign in"; exit 1; }
[ -n "$person" ] && echo "ok    rob.risk signed in through ifp-portal-eu; token exchanged for ifp-platform-eu"
opened="$(run ask-service-eu session -e "PERSON_TOKEN=$person" | tr -d '\r')" \
  || { echo "FAIL  no session for the Risk agent in eu-m001"; exit 1; }
sid="${opened%% *}"
token="${opened#* }"
echo "ok    session $sid opened for the Risk agent in eu-m001 (holder agent-risk-m001)"
run agent-risk-m001-eu call -e "SESSION_TOKEN=$token" || code=1
run ask-service-eu close -e "SID=$sid" || code=1
run agent-risk-m001-eu closed -e "SESSION_TOKEN=$token" || code=1

if [ "$code" -eq 0 ]; then echo "query-api slice check: all ok"; else echo "query-api slice check: FAIL"; fi
exit "$code"
