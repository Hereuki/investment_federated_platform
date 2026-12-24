#!/usr/bin/env bash
# Checks of session-service on the running platform (levels L3 and L4), after the one command
# (docker compose up --build -d, then docker compose wait welcome). Run from the repository root:
#
#   sh services/session-service/checks/stack.sh
#
# COMPOSE (default "docker compose") names the project to look at; CELL (default eu) the cell.
# Nothing is changed in the project. One line "ok", "FAIL" or "xfail" per check; exit code 0
# when no line is FAIL. An xfail names the branch it waits for and does not fail the run.
#
#   ready    session-service-<cell> is healthy and /readyz has every check true
#   SES-19   from the portal container the session service has no route: its name does not resolve
#   SES-17   a session token of one cell presented in the other: refused (needs the query API of
#            branch 18 and the US cell; the shared library's check is tested in L1: LIB-09)
#   SES-18   an entitlement removed in Keycloak: refused after the 5-minute token (needs the
#            portal of branch 22 and the operator's temporary administrator)
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
CELL="${CELL:-eu}"
failures=0
ok()    { echo "ok    $*"; }
fail()  { echo "FAIL  $*"; failures=$((failures + 1)); }
xfail() { echo "xfail $*"; }

service="session-service-$CELL"
id="$($COMPOSE ps -q "$service" 2>/dev/null | head -n 1)"
health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$id" 2>/dev/null)"
[ "$health" = "healthy" ] && ok "ready: $service is healthy" || fail "ready: $service is '$health'"
ready="$($COMPOSE exec -T "$service" python -c "
import json, urllib.request, urllib.error
try:
    answer = urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=5).read()
except urllib.error.HTTPError as error:
    answer = error.read()
print(json.loads(answer))" 2>&1)"
case "$ready" in
  *"'status': 'ready'"*) ok "ready: /readyz $ready" ;;
  *) fail "ready: /readyz $ready" ;;
esac

resolved="$($COMPOSE exec -T "portal-$CELL" python -c "
import socket
try:
    socket.getaddrinfo('$service', 8000)
    print('resolves')
except OSError:
    print('no route')" 2>&1)"
[ "$resolved" = "no route" ] && ok "SES-19 from portal-$CELL the name $service does not resolve" \
  || fail "SES-19 from portal-$CELL: $resolved"

# Branch 37: neither is a stack check of its own yet. SES-17 is covered in part: the shared
# library refuses a token signed with the other cell's key (LIB-09, L1) and the barrier suite
# refuses another cell's service assertion at every service (tests/wall/check.sh part 3, 403
# wrong_cell). SES-18 is covered by ASK-20 (services/ask-service/checks/l3.sh step 3b: the
# entitlement removed in Keycloak by a temporary administrator, then refused not_entitled).
xfail "SES-17 a session token of one cell presented in the other: no stack check of its own (EU-only scope; LIB-09 and the barrier suite's other-cell assertions cover the rule)"
xfail "SES-18 an entitlement removed in Keycloak: no stack check of its own; ASK-20 in services/ask-service/checks/l3.sh proves the refusal"

if [ "$failures" -eq 0 ]; then echo "session-service stack checks: no FAIL"; exit 0; fi
echo "session-service stack checks: $failures FAIL"
exit 1
