#!/usr/bin/env bash
# The stack test of ask-service (level L3, the slim cell), in a throw-away Compose project:
# services/query-api/compose.test.yaml (the real platform around the query API), with
# agents/_runtime/compose.test.yaml (the real gateway and agent container) and
# services/ask-service/compose.l3.yaml (the real ask-service, a tap in front of the agent, and the
# runner that plays the portal) laid over it.
#
#   sh services/ask-service/checks/l3.sh          build, start, test, remove everything again
#   KEEP=1 sh services/ask-service/checks/l3.sh   leave the project running at the end
#   sh services/ask-service/checks/l3.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes is
# named ifp-t21... and is removed at the end, by name. Another name: L2_PROJECT=<name> ...
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   1  the project starts; first-builds-eu makes the EU builds; ask-service, gateway, agent healthy
#   2  /readyz of ask-service: every check of 5.8 true
#   3  the slim suite (pytest in the runner): ASK-11, ASK-12, ASK-16, the trail of the turn, resume,
#      another person refused; case 18 / ARK-08, a build on request (branch 27,
#      l3/tests/test_build_on_request.py); branch 32: ASK-17 (history at the gateway, none at the
#      agent), ASK-18, ASK-19 first half, QRY-21 / AUD-08 / AUD-09 on the real audit-service,
#      ASK-20 phase 1; the restriction step (ASK-17, ASK-19 second half, two compliance officers
#      as in branch 31); ASK-24 strict xfail (its L4 form passes in tests/wall/check.sh part 6)
#  3a  AUD-15 (branch 39): audit-service-eu stopped; the slice question is refused (503
#      audit_unavailable), no turn, no agent run; no run opened at the gateway, no request to
#      query-api (their logs); audit-service-eu started again and healthy. Before 3b, which takes
#      rob.risk's mandate away
#  3b  ASK-20 phase 2 (branch 32): a temporary Keycloak administrator (the operator action of
#      api/keycloak-realm.md 9.5) removes rob.risk from /mandates/M-EU-001; the reopen of phase 1's
#      turn is then refused (403 not_entitled); the administrator is deleted again
#   4  ASK-24 in small: no question, answer text, fact value or token in ask-service's log
#   5  memory under 256 MiB, no restart; ask-service-eu stops with exit code 0
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t21}"
export L2_PROJECT="$PROJECT"
C="docker compose -p $PROJECT -f services/query-api/compose.test.yaml -f agents/_runtime/compose.test.yaml -f services/ask-service/compose.l3.yaml"
IMAGES="ask-service slim tap agent-runtime agent-risk agent-hostile llm-gateway ask test fakes query-api projection-builder
first-builds ingest catalog-api registry-api session-service audit-service audit-anchor seed-data keys-init volumes-init
postgres opa neo4j-slot keycloak python-base"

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
ask_id() { $C ps -a -q ask-service-eu | head -n 1; }
TMP="$(mktemp -d)"

step "0 build"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"

step "1 the project starts; first-builds-eu makes the EU builds"
started=$(date +%s)
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in audit-service-eu keycloak registry-api-eu session-service-eu opa-eu query-api-eu llm-gateway-eu \
               agent-risk-m001-eu tap-risk-m001 ask-service-eu; do
  check "$service is healthy" healthy "$service" 600
done
code="$(exit_code first-builds-eu 1500)"
check "first-builds-eu ended with exit code 0 ($code) after $(( $(date +%s) - started )) s" test "$code" = "0"

step "2 /readyz of ask-service-eu"
ready=""
for _ in $(seq 1 60); do
  ready="$(docker exec "$(ask_id)" python -c "import httpx; print(httpx.get('http://127.0.0.1:8000/readyz', timeout=10).text)" 2>&1)"
  case "$ready" in *'"status":"ready"'*) break;; esac
  sleep 2
done
echo "     | $ready"
check "/readyz: db, keys, generated, identity, session_service, registry, query_api, llm_gateway, audit true" \
  sh -c "printf '%s' '$ready' | grep -q '\"status\":\"ready\"'"

step "3 the slim suite (the runner plays the portal)"
$C --progress quiet --profile test run --rm --no-deps -T slim python -m pytest -q -p no:cacheprovider -rxXsP \
  > "$TMP/slim" 2>&1
suite=$?
grep -v '^{"time"' "$TMP/slim" | tail -n 25 | sed 's/^/     | /'
check "the slim suite: ASK-11, ASK-12, ASK-16 and the rest pass; the later branches' cases xfail" test "$suite" = "0"

step "3a AUD-15: the audit service stopped before a question (branch 39)"
since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
$C stop audit-service-eu >/dev/null 2>&1
audit="$($C ps -a -q audit-service-eu | head -n 1)"
check "audit-service-eu is stopped ($(docker inspect -f '{{.State.Status}}' "$audit"))" \
  test "$(docker inspect -f '{{.State.Status}}' "$audit")" = exited
$C --progress quiet --profile test run --rm --no-deps -T -e AUD15_PHASE=1 slim \
  python -m pytest -q -p no:cacheprovider -rxXs -k aud15 > "$TMP/aud15" 2>&1
aud15=$?
grep -v '^{"time"' "$TMP/aud15" | tail -n 6 | sed 's/^/     | /'
check "AUD-15: the question is refused (503 audit_unavailable), no turn, the agent gets no run" \
  sh -c "test '$aud15' = '0' && grep -q '1 passed' '$TMP/aud15'"
gateway="$($C ps -q llm-gateway-eu | head -n 1)"; query="$($C ps -q query-api-eu | head -n 1)"
check "AUD-15: no run opened at the gateway meanwhile (no run_opened in llm-gateway-eu's log)" \
  sh -c "! docker logs --since '$since' '$gateway' 2>&1 | grep -q '\"event\": \"run_opened\"'"
check "AUD-15: no request to query-api meanwhile (no POST in query-api-eu's request log)" \
  sh -c "! docker logs --since '$since' '$query' 2>&1 | grep '\"event\": \"http.request\"' | grep -q '\"method\": \"POST\"'"
docker start "$audit" >/dev/null 2>&1
check "audit-service-eu is healthy again" healthy audit-service-eu 300

step "3b ASK-20: the entitlement removed in Keycloak, then the reopen (branch 32)"
turn20="$(sed -n 's/.*ASK20_TURN \(trn_[0-9a-f]\{32\}\).*/\1/p' "$TMP/slim" | tail -n 1)"
if [ -z "$turn20" ]; then
  fail "ASK-20: phase 1 printed no turn"
else
  kc_pw="tmp-admin-$(date +%s)"
  kcfg="--config /tmp/kcadm.config"
  kc() { $C exec -T keycloak /opt/keycloak/bin/kcadm.sh "$@"; }
  $C stop keycloak >/dev/null 2>&1
  $C run --rm --no-deps -T -e TMP_ADMIN_PASSWORD="$kc_pw" keycloak \
    bootstrap-admin user --username tmp-admin --password:env TMP_ADMIN_PASSWORD > "$TMP/kc" 2>&1
  check "a temporary Keycloak administrator is made on the stopped server (bootstrap-admin)" test "$?" = "0"
  $C start keycloak >/dev/null 2>&1
  check "keycloak is healthy again" healthy keycloak 300
  kc config credentials --server http://localhost:8080 --realm master --user tmp-admin --password "$kc_pw" $kcfg \
    >/dev/null 2>&1
  uid="$(kc get users -r ifp -q username=rob.risk --fields id --format csv --noquotes $kcfg 2>/dev/null | tr -d '\r')"
  gid="$(kc get group-by-path/mandates/M-EU-001 -r ifp --fields id --format csv --noquotes $kcfg 2>/dev/null | tr -d '\r')"
  kc delete "users/$uid/groups/$gid" -r ifp $kcfg >/dev/null 2>&1
  check "rob.risk ($uid) is removed from /mandates/M-EU-001 ($gid)" test -n "$uid" -a -n "$gid"
  $C --progress quiet --profile test run --rm --no-deps -T -e ASK20_TURN_ID="$turn20" slim \
    python -m pytest -q -p no:cacheprovider -rxXs -k ask20_phase_2 > "$TMP/ask20" 2>&1
  phase2=$?
  grep -v '^{"time"' "$TMP/ask20" | tail -n 8 | sed 's/^/     | /'
  check "ASK-20: the reopen after the entitlement change is refused (403 not_entitled), the content does not open" \
    sh -c "test '$phase2' = '0' && grep -q '1 passed' '$TMP/ask20'"
  admin="$(kc get users -r master -q username=tmp-admin --fields id --format csv --noquotes $kcfg 2>/dev/null | tr -d '\r')"
  [ -n "$admin" ] && kc delete "users/$admin" -r master $kcfg >/dev/null 2>&1
  check "the temporary administrator is deleted again" sh -c "[ -n '$admin' ]"
fi

step "4 ASK-24 in small: ask-service's log"
logs="$($C logs --no-log-prefix ask-service-eu 2>/dev/null)"
check "no question, answer text, fact value, statement or token in ask-service's log" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -i -e 'factor exposures moved' -e 'changed by' -e 'PRT-EU-M001' -e '-0.31' -e 'eyJ' -e 'WALLMARK'" _ "$logs"
check "the log has turn_created and turn_answered" \
  sh -c "printf '%s\n' \"\$1\" | grep -q '\"turn_created\"' && printf '%s\n' \"\$1\" | grep -q '\"turn_answered\"'" _ "$logs"

step "5 memory, stop"
peak="$(docker exec "$(ask_id)" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
echo "     | ask-service-eu memory peak: $(( ${peak:-0} / 1048576 )) MiB of 256 (no swap)"
check "the memory peak stays under 256 MiB" test "${peak:-0}" -gt 0 -a "${peak:-0}" -lt 268435456
check "nothing was killed or restarted" test \
  "$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$(ask_id)")" = "false 0"
$C stop ask-service-eu >/dev/null 2>&1
check "ask-service-eu stops with exit code 0" test "$(docker inspect --format '{{.State.ExitCode}}' "$(ask_id)")" = "0"

echo
rm -rf "$TMP"
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "ask-service L3: all steps ok"; exit 0; fi
echo "ask-service L3: $failures step(s) FAIL"
exit 1
