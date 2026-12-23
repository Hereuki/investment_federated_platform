#!/usr/bin/env bash
# The full-stack check of branch 27 (builds on request), cell EU, on a running platform: ARK-08,
# the server side of WEB-14, QRY-22, BLD-18/19 and REG-08 as the platform shows them. Run from the
# repository root after the one command (with IFP_LOCAL_ROUTE=stub) and the welcome banner:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d
#   sh services/ask-service/checks/build_on_request_check.sh
#   COMPOSE="docker compose -p ifp-main" sh services/ask-service/checks/build_on_request_check.sh
#
# It uses three of rob.risk's three requests of the day (run it once per day and volume set) and
# gives every slot back: each temporary build is expired with the builder's command at the end.
#
#   registry-api-eu       two slots idle before (the cell's spare slots)
#   portal-eu             rob.risk signs in (phase signin of slice_check.py); phase turns: the
#                         question for an earlier date refused with "build one" offered, then built
#                         and answered from the temporary build with the earlier figure (P1)
#   projection-builder-eu python -m app.cli expire --build <id>: the slot is idle when it returns
#   ask-service-eu        phase cap: two more pairs 202, a fourth 429 queue_cap_reached;
#                         phase follow: the first goes live, the second is refused no_free_slot
#   projection-builder-eu expire that build too; two slots idle again
#   audit-service-eu      python -m app.cli verify: the trail is intact
#
# One line "ok" or "FAIL" per check; exit code 0 only when all are ok. Written in branch 27; first
# run at integration.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$here/build_on_request_check.py"
SLICE="$here/slice_check.py"
SC_B64="$(base64 < "$SLICE" | tr -d '\n')"
TMP="$(mktemp)"
code=0

idle() { $COMPOSE exec -T registry-api-eu python -m app.cli slots 2>/dev/null | tr -d '\r' | grep -c -w idle; }
expire() {
  if $COMPOSE exec -T projection-builder-eu python -m app.cli expire --build "$1" | tr -d '\r' | sed 's/^/      | /'; then
    echo "ok    the builder's command expire --build $1 returned 0 (case 32: the slot is idle on return)"
  else
    echo "FAIL  expire --build $1"; code=1
  fi
}

route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
if [ "$route" != "stub" ]; then
  echo "FAIL  llm-gateway-eu runs LOCAL_ROUTE=${route:-?}: start the stack with IFP_LOCAL_ROUTE=stub"
  exit 1
fi
echo "ok    llm-gateway-eu runs the stub model (LOCAL_ROUTE=stub)"

n="$(idle)"
if [ "${n:-0}" -lt 2 ]; then echo "FAIL  $n slot(s) idle: the check needs the two spare slots of the cell"; exit 1; fi
echo "ok    $n slots idle before"

person="$($COMPOSE exec -T portal-eu python - signin < "$SLICE" | tr -d '\r')" \
  || { echo "FAIL  rob.risk could not sign in: $person"; exit 1; }
echo "ok    rob.risk signed in through ifp-portal-eu; token exchanged for ifp-platform-eu"

$COMPOSE exec -T -e "PERSON_TOKEN=$person" -e "SC_B64=$SC_B64" portal-eu python - turns < "$SCRIPT" \
  | tr -d '\r' | tee "$TMP"
[ "${PIPESTATUS[0]}" -eq 0 ] || code=1
build="$(sed -n 's/^BUILD \(b_[0-9a-f]\{32\}\)$/\1/p' "$TMP" | tail -n 1)"
[ -n "$build" ] && expire "$build"

$COMPOSE exec -T -e "PERSON_TOKEN=$person" -e "SC_B64=$SC_B64" ask-service-eu python - cap < "$SCRIPT" \
  | tr -d '\r' | tee "$TMP"
[ "${PIPESTATUS[0]}" -eq 0 ] || code=1
requests="$(sed -n 's/^REQUEST \(req_[0-9a-f]\{32\}\)$/\1/p' "$TMP" | tr '\n' ' ')"
if [ -n "$requests" ]; then
  $COMPOSE exec -T -e "REQUESTS=$requests" -e "SC_B64=$SC_B64" ask-service-eu python - follow < "$SCRIPT" \
    | tr -d '\r' | tee "$TMP"
  [ "${PIPESTATUS[0]}" -eq 0 ] || code=1
  live="$(sed -n 's/^LIVE \(b_[0-9a-f]\{32\}\)$/\1/p' "$TMP" | tail -n 1)"
  [ -n "$live" ] && expire "$live"
fi
rm -f "$TMP"

n="$(idle)"
if [ "${n:-0}" -ge 2 ]; then echo "ok    $n slots idle after (REG-08: an expired build gives its slot back)"
else echo "FAIL  $n slot(s) idle after"; code=1; fi

verify="$($COMPOSE exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r')"
if printf '%s' "$verify" | grep -q '"result": *"intact"'; then
  echo "ok    audit-service-eu: python -m app.cli verify says the trail is intact"
else
  echo "FAIL  audit-service-eu: python -m app.cli verify"; echo "      | $verify" | head -n 5; code=1
fi

if [ "$code" -eq 0 ]; then echo "build on request check: all ok"; else echo "build on request check: FAIL"; fi
exit "$code"
