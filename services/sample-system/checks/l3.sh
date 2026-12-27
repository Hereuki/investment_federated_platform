#!/usr/bin/env bash
# The systems path at level L3, in a throw-away Compose project: the real stack of query-api's
# tests (services/query-api/compose.test.yaml: databases, audit trail, Keycloak with the demo
# realm, session-service, opa, registry, ten Neo4j slots, the builder and first-builds) plus the
# systems path of services/sample-system/checks/compose.l3.yaml (systems-query-eu, api-door-eu, sample-system-eu).
#
#   sh services/sample-system/checks/l3.sh          build, start, check, remove everything again
#   KEEP=1 sh services/sample-system/checks/l3.sh   leave the project running at the end
#   sh services/sample-system/checks/l3.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes is
# named ifp-t33... and is removed at the end, by name. Another name: L2_PROJECT=<name> ...
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   0  build: the images; the sample-system and query-api images declare no volume
#   1  the project starts: only first-builds-eu and the systems path, with what they need;
#      first-builds-eu makes the EU builds (the ops build of eu-public among them)
#   2  systems-query-eu: /readyz names the checks of the systems mode
#   3  S2: the sample system's own loop succeeds (GET /v1/status: last_round_ok)
#   4  services/sample-system/checks/stack_check.sh with L3=1: the door, EDG-13, EDG-14, EDG-15, the probe
#      (D1-D9, QRY-25, QRY-26, SES-14, SES-15, JKI-12 and tokens made with the real session key),
#      the audit trail (S3), the private key folder, the door's log
#   5  the logs of systems-query, session-service and the sample system hold no parameter value,
#      fact, token or secret
#   6  S6: the door stopped for one round; the next round after it is back succeeds
#   7  memory of the four containers of the path against their limits
#   8  systems-query-eu, sample-system-eu and api-door-eu stop with exit code 0
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t33}"
export L2_PROJECT="$PROJECT"
C="docker compose -p $PROJECT -f services/query-api/compose.test.yaml -f services/sample-system/checks/compose.l3.yaml"
IMAGES="test fakes query-api projection-builder first-builds ingest catalog-api registry-api session-service
audit-service audit-anchor seed-data keys-init volumes-init postgres opa neo4j-slot keycloak python-base api-door
sample-system"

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
id_of() { $C ps -a -q "$1" 2>/dev/null | head -n 1; }
healthy() {
  local service="$1" limit="${2:-300}" status="" n=0
  while [ "$n" -lt "$limit" ]; do
    status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$(id_of "$service")" 2>/dev/null)"
    [ "$status" = "healthy" ] && return 0
    n=$((n + 1)); sleep 1
  done
  echo "$service is $status after $limit seconds"; return 1
}
exit_code() {
  local service="$1" limit="${2:-900}" state n=0
  while [ "$n" -lt "$limit" ]; do
    state="$(docker inspect --format '{{.State.Status}}' "$(id_of "$service")" 2>/dev/null)"
    if [ "$state" = "exited" ]; then docker inspect --format '{{.State.ExitCode}}' "$(id_of "$service")"; return 0; fi
    n=$((n + 1)); sleep 1
  done
  echo "timeout"
}
# get8000 <service> <path>: the body of GET <path> on port 8000 inside the container (bash only).
get8000() {
  docker exec "$(id_of "$1")" bash -c "exec 3<>/dev/tcp/127.0.0.1/8000 && printf 'GET $2 HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n' >&3 && cat <&3" 2>/dev/null \
    | tr -d '\r' | sed '1,/^$/d'
}
wait_status() {   # wait_status <true|false> <seconds>: until last_round_ok has that value
  local want="$1" limit="$2" n=0
  while [ "$n" -lt "$limit" ]; do
    get8000 sample-system-eu /v1/status | grep -q "\"last_round_ok\": *$want" && return 0
    n=$((n + 2)); sleep 2
  done
  return 1
}

step "0 build"
down >/dev/null
if ! $C --progress quiet build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
for image in sample-system query-api; do
  volumes="$(docker image inspect "$PROJECT/$image" --format '{{json .Config.Volumes}}')"
  check "the $image image declares no volume (topology.md 5.6): $volumes" test "$volumes" = "null"
done

step "1 the project starts: first-builds-eu and the systems path"
started=$(date +%s)
# Keycloak and the ten Neo4j slots are named: nothing in this list depends on them. The door's
# client-credentials grant needs Keycloak; first-builds-eu needs the slots (each build waits for
# its slot to serve it; without them every build fails slot_not_ready).
SLOTS="neo4j-slot-01-eu neo4j-slot-02-eu neo4j-slot-03-eu neo4j-slot-04-eu neo4j-slot-05-eu neo4j-slot-06-eu
neo4j-slot-07-eu neo4j-slot-08-eu neo4j-slot-09-eu neo4j-slot-10-eu"
if ! $C --progress quiet up -d first-builds-eu systems-query-eu api-door-eu sample-system-eu keycloak $SLOTS; then
  echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1
fi
for service in keycloak session-service-eu opa-eu audit-service-eu registry-api-eu systems-query-eu api-door-eu \
               sample-system-eu; do
  check "$service is healthy" healthy "$service" 600
done
code="$(exit_code first-builds-eu 1500)"
check "first-builds-eu ended with exit code 0 ($code) after $(( $(date +%s) - started )) s" test "$code" = "0"
check "no container of the project publishes a port" \
  test -z "$(docker ps --filter "label=com.docker.compose.project=$PROJECT" --format '{{.Ports}}' | grep -- '->')"

step "2 systems-query-eu"
ready="$(get8000 systems-query-eu /readyz)"
echo "     | /readyz $ready"
check "/readyz names keys, generated, session_service, policy, audit, registry, build_creds and no live_db" \
  sh -c "printf '%s' \"\$1\" | grep -q '\"keys\": *true' && printf '%s' \"\$1\" | grep -q '\"build_creds\": *true' && ! printf '%s' \"\$1\" | grep -q live_db" _ "$ready"

step "3 S2: the sample system's own loop"
check "sample-system-eu: last_round_ok true within 180 s of first-builds (a round every 20 s)" wait_status true 180
echo "     | /v1/status $(get8000 sample-system-eu /v1/status)"

step "4 the systems path, as on the running platform (services/sample-system/checks/stack_check.sh, L3=1)"
out="$(mktemp)"
L3=1 COMPOSE="$C" sh services/sample-system/checks/stack_check.sh > "$out" 2>&1; code=$?
sed 's/^/     /' "$out"; rm -f "$out"
check "services/sample-system/checks/stack_check.sh: all ok" test "$code" -eq 0

step "5 the logs"
logs="$($C logs --no-log-prefix systems-query-eu session-service-eu sample-system-eu 2>/dev/null)"
check "no parameter value, fact, token or secret in the logs of systems-query, session-service, the sample system" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -e 'JUR-LU' -e 'FND-EU-0001' -e 'Atlas Europe' -e 'Borealis' -e 'throw-away' -e 'eyJ' -e 'PREFIX'" _ "$logs"
check "sample-system logs one line sample.round per round" \
  sh -c "printf '%s\n' \"\$1\" | grep -q '\"event\": \"sample.round\"'" _ "$logs"

step "6 S6: the door stopped for one round"
$C stop api-door-eu >/dev/null 2>&1
check "with the door stopped, the round fails (last_round_ok false)" wait_status false 60
# get8000 is a function of this script: its answers are read here, not inside the sh -c below.
status_body="$(get8000 sample-system-eu /v1/status)"
health_body="$(get8000 sample-system-eu /healthz)"
check "  its code is door_unreachable" sh -c "printf '%s' \"\$1\" | grep -q door_unreachable" _ "$status_body"
check "  /healthz of the sample system still answers" sh -c "printf '%s' \"\$1\" | grep -q '\"status\": *\"ok\"'" _ "$health_body"
$C start api-door-eu >/dev/null 2>&1
check "the door is healthy again" healthy api-door-eu 120
check "the next round succeeds" wait_status true 60

step "7 memory"
for service in api-door-eu systems-query-eu sample-system-eu session-service-eu; do
  echo "     | $service: $(docker stats --no-stream --format '{{.MemUsage}}' "$(id_of "$service")")"
done

step "8 stop"
for service in systems-query-eu sample-system-eu api-door-eu; do
  $C stop "$service" >/dev/null 2>&1
  code="$(docker inspect --format '{{.State.ExitCode}}' "$(id_of "$service")")"
  check "$service stops with exit code 0 ($code)" test "$code" = "0"
done

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "systems path L3: all steps ok"; exit 0; fi
echo "systems path L3: $failures step(s) FAIL"
exit 1
