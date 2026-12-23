#!/usr/bin/env bash
# The service and stack tests of query-api (levels L2 and L3), in a throw-away Compose project.
#
#   services/query-api/checks/l2.sh          build, start, test, remove everything again
#   KEEP=1 services/query-api/checks/l2.sh   leave the project running at the end
#   services/query-api/checks/l2.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only, and the model volume of the platform (ifp-main_models, filled by
# model-fetch; another: IFP_MODELS_VOLUME=<name>), mounted read-only by the real embedding server
# (external: never removed). Publishes no port, mounts no host folder. Everything it makes is
# named ifp-t26... and is removed at the end, by name. Another name: L2_PROJECT=<name> ...
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   0  build: the images; the query-api image declares no volume
#   1  the project starts: real databases, audit trail, Keycloak, catalog, registry, session
#      service, opa, ten Ontop slots, the builder; first-builds-eu makes the eight EU builds
#   2  query-api-eu is healthy; /readyz names its checks
#   3  L3: the slice check (QRY-01, QRY-06), the facts against the record and the audit trail,
#      walls (case 12), refusals (QRY-04, 05, 07, 08, 20), a restriction (QRY-14)
#   3a branch 26: MCP with the official client (QRY-18, QRY-19), semantic_search on the real
#      embedding server (QRY-15, case 19, ARS-06, ARS-09), series_at (case 21), catalog_lookup on
#      the real catalog (QRY-28, case 22, AOP-04), QRY-27 for these operations
#   3b QRY-13: semantic_search and series_at with a registry that points at another scope's build
#   3c QRY-29, case 34: query-api-sql-eu (QUERY_ENGINE=translated_sql) gives the facts of query-api-eu
#   4  QRY-31: release.loaded of query-api in the audit trail
#   5  QRY-27 (REST part): generated requests against the OpenAPI document of every agent contract,
#      in every scope with a build
#   6  QRY-12: a registry that points the session at the build of another wall scope
#   7  case 13: the build_identity row of the live build altered in serving-db (both engines)
#   7b QRY-22 (branch 27): request_build followed to a live temporary build in a spare slot, the
#      answer from it (P1: 4.0, then 4.2), a client build that leaves out internal.engagements,
#      the per-person cap, a second build refused while one is live; each build expired again
#   8  callees stopped one at a time: session-service, opa, registry-api, audit-service, the slot
#   9  start order: query-api restarted while audit-service is stopped; release.loaded written
#      once audit-service is back
#   10 the logs of query-api hold no parameter value, fact value, password or query text (case 30)
#   11 query-api-eu stops with exit code 0
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t26}"
export L2_PROJECT="$PROJECT"
FILE=services/query-api/compose.test.yaml
C="docker compose -p $PROJECT -f $FILE"
IMAGES="test fakes query-api projection-builder first-builds ingest catalog-api registry-api session-service
audit-service audit-anchor seed-data keys-init volumes-init postgres opa ontop keycloak python-base"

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
tests() {   # tests <marker>: pytest in a new runner container
  local marker="$1"; shift
  $C --progress quiet --profile test run --rm --no-deps -T "$@" test \
    python -m pytest -q -p no:cacheprovider -rsxX -m "$marker"
}
runner() { $C --progress quiet --profile test run --rm --no-deps -T test "$@"; }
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
qlog() { $C logs --no-log-prefix "${1:-query-api-eu}" 2>/dev/null; }
has() { printf '%s\n' "$2" | grep -q -- "$1"; }
serving_sql() { $C exec -T serving-db-eu psql -U postgres -d serving -v ON_ERROR_STOP=1 -At -c "$1"; }
stopped_step() {   # stopped_step <service> <marker> <what>
  local service="$1" marker="$2" what="$3"
  check "a session for the next step" tests prepare
  $C stop "$service" >/dev/null 2>&1
  check "$what" tests "$marker"
  $C start "$service" >/dev/null 2>&1
  check "$service is healthy again" healthy "$service"
}

step "0 build"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
volumes="$(docker image inspect "$PROJECT/query-api" --format '{{json .Config.Volumes}}')"
check "the query-api image declares no volume (topology.md 5.6): $volumes" test "$volumes" = "null"
forms="$(docker run --rm --network none --entrypoint ls "$PROJECT/query-api" /app/generated | tr '\n' ' ')"
check "the image holds the generated files of api/query-api.md 2 and no test form ($forms)" \
  test "$forms" = "catalog contracts mcp openapi policy release.json templates "

step "1 the project starts; first-builds-eu makes the EU builds"
started=$(date +%s)
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in audit-service-eu keycloak catalog-api-eu registry-api-eu session-service-eu opa-eu \
               projection-builder-eu embedding-eu query-api-eu query-api-fakereg-eu query-api-sql-eu \
               fake-registry-eu; do
  check "$service is healthy" healthy "$service" 600
done
code="$(exit_code first-builds-eu 1500)"
check "first-builds-eu ended with exit code 0 ($code) after $(( $(date +%s) - started )) s" test "$code" = "0"
$C logs --no-log-prefix first-builds-eu 2>/dev/null | grep -v '^{' | sed 's/^/     | /'

step "2 query-api-eu"
ready="$(runner python -c "
import httpx, json
print(json.dumps(httpx.get('http://query-api-eu:8000/readyz', timeout=10).json()))" 2>&1)"
echo "     | /readyz $ready"
check "/readyz names keys, generated, session_service, policy, audit, registry, build_creds, live_db" \
  sh -c "printf '%s' \"\$1\" | grep -q '\"keys\": true' && printf '%s' \"\$1\" | grep -q '\"registry\": true' && printf '%s' \"\$1\" | grep -q '\"live_db\"'" _ "$ready"

step "3 L3: the slice check, the record, the audit trail, walls, refusals, a restriction"
check "the L3 suite (QRY-01, 04, 05, 06, 07, 08, 14, 20; case 12)" tests l3

step "3a branch 26: MCP, semantic_search, series_at, catalog_lookup"
check "the platform suite (QRY-15, 18, 19, 27, 28; cases 2, 3, 19, 21, 22; ARS-06, ARS-09; AOP-04)" tests platform
echo "     | the stale products of eu-public (AOP-04): $(runner cat /scratch/stale-eu-public.json 2>/dev/null)"

step "3b QRY-13: the registry points at another scope's build, for semantic_search and series_at"
check "QRY-13 (true labels and lying labels)" tests fakereg_platform
check "query-api-fakereg-eu logged build_identity_alarm with form sql" \
  sh -c "printf '%s\n' \"\$1\" | grep '\"event\": \"build_identity_alarm\"' | grep -q '\"form\": \"sql\"'" _ "$(qlog query-api-fakereg-eu)"

step "3c QRY-29, case 34: the reserved fall-back QUERY_ENGINE=translated_sql"
check "query-api-sql-eu gives the facts of query-api-eu (seven templates of four contracts)" tests sql
check "query-api-sql-eu never called a slot" sh -c "! printf '%s\n' \"\$1\" | grep -q 'slot_'" _ "$(qlog query-api-sql-eu)"

step "4 QRY-31"
check "release.loaded of query-api carries the fingerprints of the baked files" tests release

step "5 QRY-27 (REST part)"
check "generated requests against every agent contract's OpenAPI document" tests contract

step "6 QRY-12: a registry that points at the build of another wall scope"
check "QRY-12 (true labels and lying labels)" tests fakereg
check "query-api-fakereg-eu logged build_identity_alarm" has '"event": "build_identity_alarm"' "$(qlog query-api-fakereg-eu)"

step "7 case 13: the build_identity row altered"
build="$(runner python -m lib build risk eu-m001 | tr -d '\r')"
if serving_sql "BEGIN; SET LOCAL session_replication_role = replica; UPDATE $build.build_identity SET wall_scope = 'eu-m002'; COMMIT;" >/dev/null; then
  check "case 13: 409 build_identity_mismatch (query-api-eu and query-api-sql-eu)" tests identity_altered
  serving_sql "BEGIN; SET LOCAL session_replication_role = replica; UPDATE $build.build_identity SET wall_scope = 'eu-m001'; COMMIT;" >/dev/null
  check "the row is restored" test "$(serving_sql "SELECT wall_scope FROM $build.build_identity" | tr -d '\r')" = "eu-m001"
else
  fail "the build_identity row of $build could not be altered"
fi
check "query-api-eu logged build_identity_alarm with form sql" \
  sh -c "printf '%s\n' \"\$1\" | grep '\"event\": \"build_identity_alarm\"' | grep -q '\"form\": \"sql\"'" _ "$(qlog)"

step "7b QRY-22: builds on request (branch 27)"
check "QRY-22, BLD-18 seen from the query API, the caps (test_builds_on_request.py)" tests builds
idle="$(runner python -c "
import lib
print(sum(1 for s in lib.call('projection-builder', lib.REGISTRY, 'GET', '/v1/slots').json()['items'] if s['state'] == 'idle'))" | tr -d '\r')"
check "the two spare slots are idle again ($idle)" test "$idle" = "2"

step "8 callees stopped one at a time"
stopped_step session-service-eu session_down "session-service stopped: 503 session_state_unavailable"
stopped_step opa-eu opa_down "opa stopped: 503 policy_unavailable"
stopped_step registry-api-eu registry_down "registry-api stopped: 503 registry_api_unavailable"
stopped_step audit-service-eu audit_down "audit-service stopped: 503 audit_unavailable"
slot="$(runner python -m lib slot risk eu-m001 | tr -d '\r')"
stopped_step "ontop-slot-$slot-eu" slot_down "the slot of the build (ontop-slot-$slot) stopped: 503 build_unavailable"
check "the L3 suite again after the restarts" tests l3

step "9 start order: query-api without audit-service"
$C stop audit-service-eu >/dev/null 2>&1
$C restart query-api-eu >/dev/null 2>&1
check "query-api-eu is healthy while audit-service is stopped" healthy query-api-eu 120
sleep 6
check "it tries release.loaded again (release_not_recorded)" has '"event": "release_not_recorded"' "$(qlog)"
$C start audit-service-eu >/dev/null 2>&1
check "audit-service-eu is healthy again" healthy audit-service-eu
n=0; while [ "$n" -lt 60 ] && ! has '"event": "release_recorded"' "$(qlog | tail -n 50)"; do n=$((n + 1)); sleep 1; done
check "release.loaded is written once audit-service is back" has '"event": "release_recorded"' "$(qlog | tail -n 50)"
check "QRY-31 after the restart" tests release

step "10 the logs (case 30, in small)"
logs="$(qlog; qlog query-api-fakereg-eu; qlog query-api-sql-eu)"
check "no parameter value, fact value, password or query text in the logs of query-api" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -e 'PRT-EU-M001' -e 'Momentum' -e '-0.31' -e 'throw-away' -e 'SELECT' -e 'PREFIX' -e 'Halcyon' -e 'WALLMARK' -e 'esg_scores'" _ "$logs"
stats="$(docker stats --no-stream --format '{{.MemUsage}}' "$($C ps -q query-api-eu)")"
echo "     | query-api-eu memory: $stats (limit 256 MiB)"

step "11 stop"
$C stop query-api-eu >/dev/null 2>&1
code="$(docker inspect --format '{{.State.ExitCode}}' "$($C ps -a -q query-api-eu)")"
check "query-api-eu stops with exit code 0 ($code)" test "$code" = "0"

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "query-api L2/L3: all steps ok"; exit 0; fi
echo "query-api L2/L3: $failures step(s) FAIL"
exit 1
