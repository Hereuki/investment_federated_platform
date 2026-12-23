#!/usr/bin/env bash
# The portal's L2 tests, all steps, in a throw-away Compose project (portal/api/compose.test.yaml):
# its own databases, the real Keycloak, a strict stand-in of ask-service, the scripted browser.
#
#   sh portal/api/checks/l2.sh          build, start, test, remove everything again
#   KEEP=1 sh portal/api/checks/l2.sh   leave the project running at the end
#   sh portal/api/checks/l2.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes is
# named ifp-t22-portal... and is removed at the end, by name. Another name: L2_PROJECT=<name> ...
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   0  build; ifp/portal declares no volume (CHANGES-AFTER-REVIEW 4.5)
#   1  DBO-03: portal-db-eu turns healthy; PRT-21: two migration jobs started together both exit 0,
#      one applies the migrations, the other finds nothing to do; portal-eu, portal-twin-eu, portal-us healthy
#   2  DBO-06 again: a third migration run applies nothing
#   3  the main suite (pytest in the runner): DBO-01, DBO-04 to DBO-07, PRT-01 to PRT-06, PRT-08 to PRT-10,
#      PRT-12 to PRT-14, PRT-19 to PRT-21, PRT-24
#   4  DBO-02: portal-db-eu restarted: the first-start scripts do not run again, a web session survives
#   5  /api/readyz names the failing check; memory under 320 MiB, no restart, read-only root, nothing of
#      a question, an answer or a token in the portal's log; stop with exit code 0
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t22-portal}"
export L2_PROJECT="$PROJECT"
C="docker compose -p $PROJECT -f portal/api/compose.test.yaml"
IMAGES="runner fake-ask portal keys-init volumes-init keycloak postgres python-base"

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
tests() {   # pytest -m <marker> in a new runner container
  local marker="$1"; shift
  $C --progress quiet --profile test run --rm --no-deps -T "$@" test \
    python -m pytest -q -p no:cacheprovider -rxXs -m "$marker"
}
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
cid() { $C ps -a -q "$1" | head -n 1; }
exit_code() { docker inspect --format '{{.State.ExitCode}}' "$(cid "$1")" 2>/dev/null; }
TMP="$(mktemp -d)"

step "0 build"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
volumes="$(docker image inspect "$PROJECT/portal" --format '{{json .Config.Volumes}}')"
check "ifp/portal declares no volume (topology.md 5.6): $volumes" test "$volumes" = "null"

step "1 the project starts"
started=$(date +%s)
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 60; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
check "DBO-03 portal-db-eu is healthy (pg_isready)" healthy portal-db-eu
for service in keycloak fake-ask portal-eu portal-twin-eu portal-us; do
  check "$service is healthy" healthy "$service" 600
done
echo "     | started in $(( $(date +%s) - started )) s"
check "PRT-21 portal-migrate-eu exited 0" test "$(exit_code portal-migrate-eu)" = "0"
check "PRT-21 portal-migrate-twin-eu exited 0" test "$(exit_code portal-migrate-twin-eu)" = "0"
applied="$($C logs --no-log-prefix portal-migrate-eu portal-migrate-twin-eu 2>/dev/null | grep '"portal_migrate.done"' \
  | grep -o '"applied": [0-9]*' | sort | tr '\n' ' ')"
echo "     | $applied"
check "PRT-21 the two jobs started together: one applied the migrations, the other none" \
  sh -c "printf '%s' '$applied' | grep -q '\"applied\": 0 \"applied\": [1-9]'"

step "2 DBO-06: a third migration run applies nothing"
again="$($C run --rm --no-deps -T portal-migrate-eu 2>/dev/null | grep '"portal_migrate.done"')"
echo "     | $again"
check "DBO-06 the third run exits 0 and applies nothing" sh -c "printf '%s' '$again' | grep -q '\"applied\": 0'"

step "3 the main suite"
tests "not phase" > "$TMP/suite" 2>&1
suite=$?
grep -v '^{"time' "$TMP/suite" | tail -n 25 | sed 's/^/     | /'
check "the main suite passes" test "$suite" = "0"

step "4 DBO-02: portal-db-eu restarted"
tests "before_db_restart" -e PYTEST_ADDOPTS=-s > "$TMP/before" 2>&1
line="$(grep '^COOKIE ' "$TMP/before" | tail -n 1 | tr -d '\r')"
cookie="$(printf '%s' "$line" | cut -d' ' -f2)"; csrf="$(printf '%s' "$line" | cut -d' ' -f3)"
check "a session exists before the restart" test -n "$cookie"
$C restart portal-db-eu >/dev/null 2>&1
check "portal-db-eu is healthy again" healthy portal-db-eu
logs="$(docker logs "$(cid portal-db-eu)" 2>&1)"
runs="$(printf '%s\n' "$logs" | grep -c 'first start (portal): 01_roles_and_databases.sql')"
check "DBO-02 the first-start scripts ran once, not again after the restart ($runs)" test "$runs" = "1"
check "DBO-02 the web session survived the restart" tests "after_db_restart" \
  -e "SESSION_COOKIE=$cookie" -e "CSRF_COOKIE=$csrf"

step "5 readiness, memory, logs, stop"
ready="$(docker exec "$(cid portal-us)" python -c "import httpx; r = httpx.get('http://127.0.0.1:8000/api/readyz', headers={'Host': 'localhost'}, timeout=60); print(r.status_code, r.text)")"
echo "     | portal-us /api/readyz: $ready"
check "/api/readyz is 503 and names ask_service when ask-service cannot be reached" \
  sh -c "printf '%s' '$ready' | grep -q '^503 .*\"ask_service\": *false'"
ready="$(docker exec "$(cid portal-eu)" python -c "import httpx; r = httpx.get('http://127.0.0.1:8000/api/readyz', headers={'Host': 'localhost'}, timeout=60); print(r.status_code, r.text)")"
echo "     | portal-eu /api/readyz: $ready"
check "/api/readyz of portal-eu is 200 with local_model reported" sh -c "printf '%s' '$ready' | grep -q '^200 .*\"local_model\": *true'"
peak="$(docker exec "$(cid portal-eu)" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
echo "     | portal-eu memory peak: $(( ${peak:-0} / 1048576 )) MiB of 320 (no swap)"
check "the memory peak stays under 320 MiB" test "${peak:-0}" -gt 0 -a "${peak:-0}" -lt 335544320
check "nothing was killed or restarted" test \
  "$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$(cid portal-eu)")" = "false 0"
out="$(docker exec "$(cid portal-eu)" python -c "open('/app/probe', 'w')" 2>&1)"
check "the root file system is read-only" sh -c "printf '%s' \"\$1\" | grep -q 'Read-only file system'" _ "$out"
logs="$($C logs --no-log-prefix portal-eu portal-twin-eu portal-us 2>/dev/null)"
check "no question, answer, fact value, token, cookie value or secret in the portals' logs" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -e 'QMARK-L2' -e 'AMARK-L2' -e '0.4242' -e 'eyJ' -e 'throw-away' -e '$cookie'" _ "$logs"
check "the log has sign_in, token_refreshed, sign_out" sh -c "printf '%s\n' \"\$1\" | grep -q '\"sign_in\"' && \
  printf '%s\n' \"\$1\" | grep -q '\"token_refreshed\"' && printf '%s\n' \"\$1\" | grep -q '\"sign_out\"'" _ "$logs"
$C stop portal-eu portal-twin-eu portal-us >/dev/null 2>&1
for service in portal-eu portal-twin-eu portal-us; do
  check "$service stops with exit code 0" test "$(exit_code "$service")" = "0"
done

echo
rm -rf "$TMP"
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "portal L2: all steps ok"; exit 0; fi
echo "portal L2: $failures step(s) FAIL"
exit 1
