#!/usr/bin/env bash
# The container and stack tests of the agent runtime and the Risk agent (levels L2 and L3), in a
# throw-away Compose project: services/query-api/compose.test.yaml (the real platform around the
# query API) with agents/_runtime/compose.test.yaml laid over it (the real gateway, the real
# agent container agent-risk-m001-eu, and a test client that plays ask-service).
#
#   sh agents/_runtime/checks/l3.sh          build, start, test, remove everything again
#   KEEP=1 sh agents/_runtime/checks/l3.sh   leave the project running at the end
#   sh agents/_runtime/checks/l3.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes is
# named ifp-t20... and is removed at the end, by name. Another name: L2_PROJECT=<name> ...
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   0  build; the images declare no volume; ifp/agent-risk differs from ifp/agent-runtime only by
#      the files of section 3 (case 11, the image test); ifp/agent-hostile starts from the runtime
#   1  the project starts; first-builds-eu makes the EU builds; the gateway and the agent are healthy
#   2  /readyz of the agent: keys, generated, query_api, llm_gateway
#   3  L3, ART-12: the slice question, the test client playing ask-service (checks/slice_check.py)
#   4  two turns at once (AGENT_MAX_CONCURRENT_RUNS = 2): both final; the container's memory peak
#      stays under its 128 MiB without swap, nothing killed
#   5  ART-11 in the container: the root file system is read-only; nothing written outside /tmp
#   6  the agent's log holds no question, parameter, fact value or token (ART-13, in small)
#   7  start order: the agent starts while the gateway is stopped; ready again once it is back
#   8  agent-risk-m001-eu stops with exit code 0
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t20}"
export L2_PROJECT="$PROJECT"
C="docker compose -p $PROJECT -f services/query-api/compose.test.yaml -f agents/_runtime/compose.test.yaml"
IMAGES="agent-runtime agent-risk agent-hostile llm-gateway ask test fakes query-api projection-builder first-builds
ingest catalog-api registry-api session-service audit-service audit-anchor seed-data keys-init volumes-init postgres
opa neo4j-slot keycloak python-base"
TMP="$(mktemp -d)"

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
agent_id() { $C ps -a -q agent-risk-m001-eu | head -n 1; }
in_agent() { docker exec "$(agent_id)" "$@"; }
files_of() {   # files_of <image> <out>: every path in the image's file system, sorted
  local id; id="$(docker create "$1")"; docker export "$id" | tar -t | sed 's#/$##' | sort > "$2"; docker rm "$id" >/dev/null
}
signin() { $C --progress quiet --profile test run --rm --no-deps -T ask python slice_check.py signin | tr -d '\r'; }
turn() { $C --progress quiet --profile test run --rm --no-deps -T -e "PERSON_TOKEN=$1" ask python slice_check.py turn; }

step "0 build; the images"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
for image in agent-runtime agent-risk agent-hostile; do
  volumes="$(docker image inspect "$PROJECT/$image" --format '{{json .Config.Volumes}}')"
  check "$image declares no volume (topology.md 5.6): $volumes" test "$volumes" = "null"
done
files_of "$PROJECT/agent-runtime" "$TMP/runtime"
files_of "$PROJECT/agent-risk" "$TMP/risk"
comm -13 "$TMP/runtime" "$TMP/risk" > "$TMP/added"
comm -23 "$TMP/runtime" "$TMP/risk" > "$TMP/removed"
printf '%s\n' app/agent.yaml app/generated app/generated/contracts app/generated/contracts/risk.json \
  app/generated/instructions app/generated/instructions/risk.md app/generated/mcp app/generated/mcp/risk.tools.json \
  app/generated/openapi app/generated/openapi/risk.openapi.json app/generated/questions \
  app/generated/questions/risk.json | sort > "$TMP/section3"
check "case 11: ifp/agent-risk adds exactly agent.yaml and the five generated files to ifp/agent-runtime ($(wc -l < "$TMP/added") paths added, $(wc -l < "$TMP/removed") removed)" \
  sh -c "cmp -s '$TMP/added' '$TMP/section3' && test ! -s '$TMP/removed'"
check "the run-time command and user of ifp/agent-risk are the runtime's" test \
  "$(docker image inspect "$PROJECT/agent-risk" --format '{{json .Config.Cmd}} {{.Config.User}} {{json .Config.Entrypoint}}')" = \
  "$(docker image inspect "$PROJECT/agent-runtime" --format '{{json .Config.Cmd}} {{.Config.User}} {{json .Config.Entrypoint}}')"
check "ifp/agent-risk sets one variable more than the runtime: AGENT_IMAGE=risk" sh -c \
  "docker image inspect '$PROJECT/agent-risk' --format '{{range .Config.Env}}{{println .}}{{end}}' | sort > '$TMP/env-risk';
   docker image inspect '$PROJECT/agent-runtime' --format '{{range .Config.Env}}{{println .}}{{end}}' | sort > '$TMP/env-runtime';
   test \"\$(comm -13 '$TMP/env-runtime' '$TMP/env-risk' | grep -v '^\$')\" = 'AGENT_IMAGE=risk'"
runtime_layers="$(docker image inspect "$PROJECT/agent-runtime" --format '{{range .RootFS.Layers}}{{.}} {{end}}')"
hostile_layers="$(docker image inspect "$PROJECT/agent-hostile" --format '{{range .RootFS.Layers}}{{.}} {{end}}')"
check "ifp/agent-hostile starts from ifp/agent-runtime (its layers begin with the runtime's)" \
  sh -c "case '$hostile_layers' in '$runtime_layers'*) exit 0;; *) exit 1;; esac"

step "1 the project starts; first-builds-eu makes the EU builds"
started=$(date +%s)
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in audit-service-eu keycloak registry-api-eu session-service-eu opa-eu query-api-eu llm-gateway-eu \
               agent-risk-m001-eu; do
  check "$service is healthy" healthy "$service" 600
done
code="$(exit_code first-builds-eu 1500)"
check "first-builds-eu ended with exit code 0 ($code) after $(( $(date +%s) - started )) s" test "$code" = "0"

step "2 /readyz of agent-risk-m001-eu"
ready="$(in_agent python -c "import httpx; print(httpx.get('http://127.0.0.1:8000/readyz', timeout=10).text)" 2>&1)"
echo "     | $ready"
check "/readyz: keys, generated, query_api, llm_gateway all true" \
  test "$ready" = '{"status":"ready","checks":{"keys":true,"generated":true,"query_api":true,"llm_gateway":true}}'

step "3 L3, ART-12: the slice question through the real agent container"
person="$(signin)"
if [ -n "$person" ] && case "$person" in FAIL*) false;; *) true;; esac; then
  ok "rob.risk signed in (code flow with PKCE), token exchanged for ifp-platform-eu"
  turn "$person" | tee "$TMP/turn" | sed 's/^/     | /'
  check "the slice check: every line ok" sh -c "grep -q '^ok' '$TMP/turn' && ! grep -q '^FAIL' '$TMP/turn'"
else
  fail "rob.risk could not sign in: $person"
fi

step "4 two turns at once"
person="$(signin)"
turn "$person" > "$TMP/turn-a" 2>&1 &
first=$!
turn "$person" > "$TMP/turn-b" 2>&1 &
second=$!
wait "$first"; a=$?
wait "$second"; b=$?
check "two turns at once: both final, every check ok (exit codes $a and $b)" test "$a$b" = "00"
peak="$(in_agent cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
now="$(docker stats --no-stream --format '{{.MemUsage}}' "$(agent_id)")"
echo "     | agent-risk-m001-eu memory: now $now; peak $(( ${peak:-0} / 1048576 )) MiB of 128 (no swap)"
check "the memory peak stays under 128 MiB" test "${peak:-0}" -gt 0 -a "${peak:-0}" -lt 134217728
check "nothing was killed for lack of memory" test \
  "$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$(agent_id)")" = "false 0"

step "5 ART-11: the root file system is read-only"
out="$(in_agent python -c "open('/app/art11-probe', 'w')" 2>&1)"
check "writing under /app fails: read-only file system" sh -c "printf '%s' \"\$1\" | grep -q 'Read-only file system'" _ "$out"
out="$(in_agent python -c "open('/art11-probe', 'w')" 2>&1)"
check "writing at / fails: read-only file system" sh -c "printf '%s' \"\$1\" | grep -q 'Read-only file system'" _ "$out"
check "the container runs as uid 10001 with a read-only root" test \
  "$(docker inspect --format '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}}' "$(agent_id)")" = "10001:10001 true"
check "nothing was written into /tmp by the runs" test -z "$(in_agent find /tmp -type f 2>/dev/null)"

step "6 the agent's log (ART-13, in small)"
logs="$($C logs --no-log-prefix agent-risk-m001-eu 2>/dev/null)"
check "no question, parameter value, fact value, statement or token in the agent's log" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -i -e 'factor exposures moved' -e 'PRT-EU-M001' -e '-0.31' -e 'changed by' -e 'eyJ'" _ "$logs"
check "the log has run_started, operation_called and run_done" \
  sh -c "printf '%s\n' \"\$1\" | grep -q '\"run_started\"' && printf '%s\n' \"\$1\" | grep -q '\"operation_called\"' && printf '%s\n' \"\$1\" | grep -q '\"run_done\"'" _ "$logs"

step "7 start order: the agent without the gateway"
$C stop llm-gateway-eu >/dev/null 2>&1
$C restart agent-risk-m001-eu >/dev/null 2>&1
check "agent-risk-m001-eu is healthy while the gateway is stopped" healthy agent-risk-m001-eu 120
ready="$(in_agent python -c "import httpx; print(httpx.get('http://127.0.0.1:8000/readyz', timeout=10).json()['checks']['llm_gateway'])" 2>&1)"
check "/readyz says llm_gateway false ($ready)" test "$ready" = "False"
$C start llm-gateway-eu >/dev/null 2>&1
check "llm-gateway-eu is healthy again" healthy llm-gateway-eu 120
person="$(signin)"
check "a turn after the restarts is answered" sh -c "$(printf '%s' "$C") --progress quiet --profile test run --rm --no-deps -T -e PERSON_TOKEN='$person' ask python slice_check.py turn > '$TMP/turn-c' 2>&1"

step "8 stop"
$C stop agent-risk-m001-eu >/dev/null 2>&1
code="$(docker inspect --format '{{.State.ExitCode}}' "$(agent_id)")"
check "agent-risk-m001-eu stops with exit code 0 ($code)" test "$code" = "0"

echo
rm -rf "$TMP"
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "agent runtime L2/L3: all steps ok"; exit 0; fi
echo "agent runtime L2/L3: $failures step(s) FAIL"
exit 1
