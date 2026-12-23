#!/usr/bin/env bash
# The slice check of branch 21 (ASK-11; ASK-16 as far as the running platform shows it), cell EU,
# on a running platform. Run from the repository root after the one command (with
# IFP_LOCAL_ROUTE=stub) and the welcome banner:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d          (the stub model; branch 28 builds llama)
#   sh services/ask-service/checks/slice_check.sh
#   COMPOSE="docker compose -p ifp-main" sh services/ask-service/checks/slice_check.sh
#
# It changes nothing but what one turn changes: a session opened and closed, a run at the gateway,
# one query, the answer filed, and the stored turn read once (a second session, opened and closed).
# The phases run in the containers that hold the right key and network (checks/slice_check.py):
#
#   portal-eu        rob.risk signs in (authorization code flow + PKCE), token exchanged; then the
#                    portal's calls: POST /v1/turns, the event stream to `done`, GET /v1/turns/{id}
#   platform-db-eu   the turn's session id, from ask.turn (as ask_app: ids only, never text)
#   llm-gateway-eu   GET /v1/sessions/{sid}/state with llm-gateway's identity: closed, answer_filed
#   audit-service-eu python -m app.cli verify: the trail is intact
#
# One line "ok" or "FAIL" per check, then the answer and the receipt; exit code 0 only when all
# are ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$here/slice_check.py"
TMP="$(mktemp)"
code=0

route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
if [ "$route" != "stub" ]; then
  echo "FAIL  llm-gateway-eu runs LOCAL_ROUTE=${route:-?}: start the stack with IFP_LOCAL_ROUTE=stub (the llama route is branch 28)"
  exit 1
fi
echo "ok    llm-gateway-eu runs the stub model (LOCAL_ROUTE=stub)"

person="$($COMPOSE exec -T portal-eu python - signin < "$SCRIPT" | tr -d '\r')" \
  || { echo "FAIL  rob.risk could not sign in: $person"; exit 1; }
echo "ok    rob.risk signed in through ifp-portal-eu; token exchanged for ifp-platform-eu"

$COMPOSE exec -T -e "PERSON_TOKEN=$person" portal-eu python - turn < "$SCRIPT" | tr -d '\r' | tee "$TMP"
[ "${PIPESTATUS[0]}" -eq 0 ] || code=1
turn_id="$(sed -n 's/^TURN \(trn_[0-9a-f]\{32\}\)$/\1/p' "$TMP" | tail -n 1)"
rm -f "$TMP"
if [ -z "$turn_id" ]; then echo "FAIL  no turn"; exit 1; fi

password="$($COMPOSE exec -T ask-service-eu printenv IFP_PW_ASK_APP | tr -d '\r')"
row="$($COMPOSE exec -T -e "PGPASSWORD=$password" platform-db-eu psql -h 127.0.0.1 -U ask_app -d ask -Atc \
  "SELECT session_id || ' ' || status || ' ' || coalesce(answer_ref, '-') FROM ask.turn WHERE turn_id = '$turn_id'" \
  | tr -d '\r')"
sid="${row%% *}"
echo "ok    ask.turn holds ids and states only: $row"
$COMPOSE exec -T -e "SID=$sid" llm-gateway-eu python - closed < "$SCRIPT" || code=1

verify="$($COMPOSE exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r')"
echo "      | $verify" | head -n 5
if printf '%s' "$verify" | grep -q '"result": *"intact"'; then
  echo "ok    audit-service-eu: python -m app.cli verify says the trail is intact"
else
  echo "FAIL  audit-service-eu: python -m app.cli verify"
  code=1
fi

if [ "$code" -eq 0 ]; then echo "ask-service slice check: all ok"; else echo "ask-service slice check: FAIL"; fi
exit "$code"
