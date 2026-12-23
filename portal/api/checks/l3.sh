#!/usr/bin/env bash
# The portal's stack test (level L3, the slim cell), in a throw-away Compose project:
# services/query-api/compose.test.yaml (the real platform around the query API, with Keycloak),
# agents/_runtime/compose.test.yaml (the real gateway and agent container),
# services/ask-service/compose.l3.yaml (the real ask-service) and portal/api/compose.l3.yaml (the
# real portal and the scripted browser) laid over each other.
#
#   sh portal/api/checks/l3.sh          build, start, test, remove everything again
#   KEEP=1 sh portal/api/checks/l3.sh   leave the project running at the end
#   sh portal/api/checks/l3.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes is
# named ifp-t22... and is removed at the end, by name. Another name: L2_PROJECT=<name> ...
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   1  the project starts; first-builds-eu makes the EU builds; ask-service and portal healthy
#   2  /api/readyz of the portal: portal_db, keycloak, ask_service true
#   3  the slice through the portal (checks/slice_check.py in the browser container): sign-in with the
#      real Keycloak, POST /api/v1/turns, the event stream to the filed answer with its receipt, resume,
#      read again, the conversation index, another person refused, no token in the browser, sign-out
#   4  nothing of the question, the answer or a token in the portal's log; memory under 320 MiB;
#      portal-eu stops with exit code 0
set -u
export MSYS_NO_PATHCONV=1

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t22}"
export L2_PROJECT="$PROJECT"
C="docker compose -p $PROJECT -f services/query-api/compose.test.yaml -f agents/_runtime/compose.test.yaml -f services/ask-service/compose.l3.yaml -f portal/api/compose.l3.yaml"
IMAGES="portal runner ask-service slim tap agent-runtime agent-risk agent-hostile llm-gateway ask test fakes query-api
projection-builder first-builds ingest catalog-api registry-api session-service audit-service audit-anchor seed-data keys-init
volumes-init postgres opa ontop keycloak python-base"

down() {
  $C --profile test down --volumes --remove-orphans >/dev/null 2>&1
  for image in $IMAGES; do docker image rm "$PROJECT/$image" >/dev/null 2>&1; done
  left="$(docker ps -a --filter "label=com.docker.compose.project=$PROJECT" -q | wc -l)"
  volumes="$(docker volume ls --filter "label=com.docker.compose.project=$PROJECT" -q | wc -l)"
  echo "removed the project $PROJECT (containers left: $left, volumes left: $volumes)"
}

if [ "${1:-}" = "down" ]; then down; exit 0; fi

failures=0
ok()   { echo "ok   $*"; }
fail() { echo "FAIL $*"; failures=$((failures + 1)); }
step() { echo; echo "== $*"; }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else fail "$what"; fi; }
healthy() {
  local service="$1" limit="${2:-300}" id status n=0
  while [ "$n" -lt "$limit" ]; do
    id="$($C ps -q "$service" 2>/dev/null | head -n 1)"
    status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$id" 2>/dev/null)"
    [ "$status" = "healthy" ] && return 0
    n=$((n + 1)); sleep 1
  done
  echo "$service is $status after $limit seconds"; return 1
}
exit_code() {
  local service="$1" limit="${2:-900}" id state n=0
  while [ "$n" -lt "$limit" ]; do
    id="$($C ps -a -q "$service" 2>/dev/null | head -n 1)"
    state="$(docker inspect --format '{{.State.Status}}' "$id" 2>/dev/null)"
    if [ "$state" = "exited" ]; then docker inspect --format '{{.State.ExitCode}}' "$id"; return 0; fi
    n=$((n + 1)); sleep 1
  done
  echo "timeout"
}
cid() { $C ps -a -q "$1" | head -n 1; }
TMP="$(mktemp -d)"

step "0 build"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"

step "1 the project starts; first-builds-eu makes the EU builds"
started=$(date +%s)
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in audit-service-eu keycloak registry-api-eu session-service-eu opa-eu query-api-eu llm-gateway-eu \
               agent-risk-m001-eu tap-risk-m001 ask-service-eu portal-db-eu portal-eu; do
  check "$service is healthy" healthy "$service" 600
done
code="$(exit_code first-builds-eu 1500)"
check "first-builds-eu ended with exit code 0 ($code) after $(( $(date +%s) - started )) s" test "$code" = "0"

step "2 /api/readyz of portal-eu"
ready=""
for _ in $(seq 1 60); do
  ready="$(docker exec "$(cid portal-eu)" python -c "import httpx; print(httpx.get('http://127.0.0.1:8000/api/readyz', headers={'Host': 'localhost'}, timeout=30).text)" 2>&1)"
  case "$ready" in *'"status": "ready"'*) break;; esac
  sleep 2
done
echo "     | $ready"
check "/api/readyz: portal_db, keycloak, ask_service true" sh -c "printf '%s' '$ready' | grep -q '\"status\": \"ready\"'"

step "3 the slice through the portal (the scripted browser)"
$C --progress quiet --profile test run --rm --no-deps -T browser > "$TMP/slice" 2>&1
suite=$?
sed 's/^/     | /' "$TMP/slice" | tail -n 45
check "the slice through the portal: every check ok" test "$suite" = "0"

step "4 the portal's log, memory, stop"
logs="$($C logs --no-log-prefix portal-eu 2>/dev/null)"
check "no question, answer text, fact value, token or secret in the portal's log" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -i -e 'factor exposures moved' -e 'MOMENTUM' -e '-0.31' -e 'eyJ' -e 'WALLMARK' -e 'throw-away'" _ "$logs"
check "the log has sign_in and sign_out" sh -c "printf '%s\n' \"\$1\" | grep -q '\"sign_in\"' && printf '%s\n' \"\$1\" | grep -q '\"sign_out\"'" _ "$logs"
peak="$(docker exec "$(cid portal-eu)" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
echo "     | portal-eu memory peak: $(( ${peak:-0} / 1048576 )) MiB of 320 (no swap)"
check "the memory peak stays under 320 MiB" test "${peak:-0}" -gt 0 -a "${peak:-0}" -lt 335544320
check "nothing was killed or restarted" test \
  "$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$(cid portal-eu)")" = "false 0"
$C stop portal-eu >/dev/null 2>&1
check "portal-eu stops with exit code 0" test "$(docker inspect --format '{{.State.ExitCode}}' "$(cid portal-eu)")" = "0"

echo
rm -rf "$TMP"
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "portal L3: all steps ok"; exit 0; fi
echo "portal L3: $failures step(s) FAIL"
exit 1
