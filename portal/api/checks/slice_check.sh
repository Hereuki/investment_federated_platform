#!/usr/bin/env bash
# The slice check of branch 22, cell EU, on the running platform: a scripted browser signs in
# through the portal (Keycloak's code flow with PKCE, cookies, CSRF, redirects), asks the slice
# question with POST /api/v1/turns, follows the event stream through the portal to the filed
# answer with its receipt, reads the turn again, and finds it in the conversation index with its
# generated title. Run from the repository root after the one command (with IFP_LOCAL_ROUTE=stub)
# and the welcome banner:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d
#   sh portal/api/checks/slice_check.sh
#   COMPOSE="docker compose -p ifp-main" sh portal/api/checks/slice_check.sh
#
# The browser runs in a throw-away container of the image ifp/python-base in the network view of
# `edge` (docker run --network container:<edge>): http://localhost:8080 is the EU portal and
# http://localhost:8082 the sign-in pages, exactly as for a person's browser on the host. It is fed
# checks/browser.py and checks/slice_check.py on stdin; nothing is mounted, nothing is published.
#
# It changes nothing but what two sign-ins and one turn change (web sessions of rob.risk and
# clara.client, signed out again; one conversation in rob.risk's index; the turn's trail).
#
# Then, reported and not counted (expected failures; the cases belong to branch 35,
# feat/proof-barrier-and-contract-tests, which owns the barrier suite):
#   PRT-16/PRT-17  from inside portal-eu: no route to the platform's other services and databases
#   PRT-22         the portal's log holds no question, answer, fact value or token
# Last: audit-service-eu verify (the trail of the turn is intact).
#
# One line "ok" or "FAIL" per check; exit code 0 only when all counted checks are ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp)"
code=0

route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
if [ "$route" != "stub" ]; then
  echo "FAIL  llm-gateway-eu runs LOCAL_ROUTE=${route:-?}: start the stack with IFP_LOCAL_ROUTE=stub (the llama route is branch 28)"
  exit 1
fi
echo "ok    llm-gateway-eu runs the stub model (LOCAL_ROUTE=stub)"
edge="$($COMPOSE ps -q edge)"
[ -n "$edge" ] || { echo "FAIL  the platform is not running (no edge container)"; exit 1; }

# ---- the browser, through the front door
cat "$here/browser.py" "$here/slice_check.py" \
  | docker run --rm -i --network "container:$edge" --read-only --user 10001:10001 --cap-drop ALL \
      --security-opt no-new-privileges:true -e BROWSER_MAP= --entrypoint python ifp/python-base - \
  | tr -d '\r' | tee "$TMP"
[ "${PIPESTATUS[1]}" -eq 0 ] || code=1
turn_id="$(sed -n 's/^TURN \(trn_[0-9a-f]\{32\}\)$/\1/p' "$TMP" | tail -n 1)"
question="Which factor exposures moved most this week in mandate M-EU-001?"
rm -f "$TMP"
[ -n "$turn_id" ] || { echo "FAIL  no turn"; code=1; }

# ---- PRT-16, PRT-17, PRT-22: written here, reported, not counted (branch 35)
xreport() { # case, holds (0/1), what
  if [ "$2" = "0" ]; then echo "XPASS $1: $3 (expected to fail until 35 feat/proof-barrier-and-contract-tests; that branch removes the mark)"
  else echo "xfail $1: $3 (until 35 feat/proof-barrier-and-contract-tests)"; fi
}
probe() { # host port -> connected | no-name | refused | no-route | timeout
  $COMPOSE exec -T portal-eu python -c "
import socket, sys
host, port = sys.argv[1], int(sys.argv[2])
try:
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
except socket.gaierror:
    print('no-name'); sys.exit()
s = socket.socket(infos[0][0], socket.SOCK_STREAM); s.settimeout(3)
try:
    s.connect(infos[0][4]); print('connected')
except ConnectionRefusedError:
    print('refused')
except socket.timeout:
    print('timeout')
except OSError:
    print('no-route')
" "$1" "$2" 2>/dev/null | tr -d '\r'
}
reached=""
for target in session-service-eu:8000 query-api-eu:8000 llm-gateway-eu:8000 agent-risk-m001-eu:8000 \
              audit-service-eu:8000 oversight-service-eu:8000 ontop-slot-01-eu:8000 platform-db-eu:5432 \
              audit-db-eu:5432 record-db-eu:5432 serving-db-eu:5432 live-db-eu:5432 portal-us:8000 \
              ask-service-us:8000 portal-db-us:5432; do
  r="$(probe "${target%:*}" "${target#*:}")"
  case "$r" in connected|refused) reached="$reached $target($r)";; esac
done
[ -z "$reached" ] && holds=0 || holds=1
xreport "PRT-16/PRT-17" "$holds" "from portal-eu no platform service, database, agent, Ontop slot or the other cell can be reached${reached:+:$reached}"
own="$(probe ask-service-eu 8000) $(probe keycloak 8080) $(probe portal-db-eu 5432)"
echo "      | the portal's own callees answer: ask-service-eu, keycloak, portal-db-eu -> $own"
logs="$($COMPOSE logs --no-log-prefix portal-eu 2>/dev/null)"
if printf '%s\n' "$logs" | grep -q -e "$question" -e 'MOMENTUM' -e '-0.31' -e 'eyJ' -e 'WALLMARK' -e 'demo-portal-eu-secret'; then
  holds=1; else holds=0; fi
xreport "PRT-22" "$holds" "the portal's log holds no question, answer text, fact value, token or secret ($(printf '%s\n' "$logs" | wc -l) lines)"

# ---- the trail
verify="$($COMPOSE exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r')"
echo "      | $verify" | head -n 5
if printf '%s' "$verify" | grep -q '"result": *"intact"'; then
  echo "ok    audit-service-eu: python -m app.cli verify says the trail is intact"
else
  echo "FAIL  audit-service-eu: python -m app.cli verify"; code=1
fi

if [ "$code" -eq 0 ]; then echo "portal slice check: all ok"; else echo "portal slice check: FAIL"; fi
exit "$code"
