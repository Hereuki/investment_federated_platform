#!/usr/bin/env bash
# The container and stack tests of branch 25 (level L3): the four new team images in a
# throw-away Compose project, on the real platform around the query API
# (services/query-api/compose.test.yaml), with the runtime's stack test laid over it
# (agents/_runtime/compose.test.yaml: the real gateway, agent-risk-m001-eu, the test client
# `ask`) and agents/_runtime/checks/teams/compose.test.yaml (one container per new team).
#
#   sh agents/_runtime/checks/teams/l3.sh          build, start, test, remove everything again
#   KEEP=1 sh agents/_runtime/checks/teams/l3.sh   leave the project running at the end
#   sh agents/_runtime/checks/teams/l3.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes is
# named ifp-t25... and is removed at the end, by name. Another name: L2_PROJECT=<name> ...
#
# Steps (one line "ok", "xfail" or "FAIL" each; exit code 0 only when no line says FAIL):
#   0  build; each of the five team images declares no volume and differs from ifp/agent-runtime
#      by exactly agent.yaml and the five generated files of its agent (the image test of
#      api/agent-runtime.md 8), with the runtime's command, user and entry point, and one
#      variable more: AGENT_IMAGE=<agent>
#   1  the project starts; first-builds-eu makes the eight EU builds; the five agents are healthy
#   2  /readyz of each agent: keys, generated, query_api, llm_gateway all true
#   3  one answered run per new team on the real services, three in a row on the same container,
#      strictly one after another (one agent, one question at a time, each run followed to its end;
#      no runs of two agents overlap: concurrency is measured only by the L4 check's step 7)
#      (checks/run_check.py in the test client playing ask-service); since branch 26 the MCP
#      surface answers, so the Research and Ops runs are checked like the REST ones (a run refused
#      with exactly 501 over MCP would still be printed xfail)
#   4  in each new container: the root file system is read-only, uid 10001, no file left in /tmp,
#      the memory peak under 128 MiB without swap, nothing killed
#   5  the agents' logs hold no question, parameter value, fact value or token
#   6  every new container stops with exit code 0
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../../.."

PROJECT="${L2_PROJECT:-ifp-t25}"
export L2_PROJECT="$PROJECT"
C="docker compose -p $PROJECT -f services/query-api/compose.test.yaml -f agents/_runtime/compose.test.yaml -f agents/_runtime/checks/teams/compose.test.yaml"
TEAMS="research client trading ops"
NEW="agent-research-public-eu agent-client-m001-eu agent-trading-m001-eu agent-ops-public-eu"
IMAGES="agent-runtime agent-risk agent-research agent-client agent-trading agent-ops agent-hostile llm-gateway ask test
fakes query-api projection-builder first-builds ingest catalog-api registry-api session-service audit-service
audit-anchor seed-data keys-init volumes-init postgres opa neo4j-slot keycloak python-base"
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
cid() { $C ps -a -q "$1" | head -n 1; }
files_of() {   # files_of <image> <out>: every path in the image's file system, sorted
  local id; id="$(docker create "$1")"; docker export "$id" | tar -t | sed 's#/$##' | sort > "$2"; docker rm "$id" >/dev/null
}
person_of() { case "$1" in research) echo ravi.research;; client) echo clara.client;; trading) echo tom.trader;; ops) echo olga.ops;; esac; }
signin() { $C --progress quiet --profile test run --rm --no-deps -T -e "CHECK_USER=$1" ask python - signin < agents/_runtime/checks/teams/run_check.py | tr -d '\r'; }
turn() { $C --progress quiet --profile test run --rm --no-deps -T -e "AGENT=$1" -e "PERSON_TOKEN=$2" ask python - turn < agents/_runtime/checks/teams/run_check.py | tr -d '\r'; }

step "0 build; the images"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
files_of "$PROJECT/agent-runtime" "$TMP/runtime"
docker image inspect "$PROJECT/agent-runtime" --format '{{range .Config.Env}}{{println .}}{{end}}' | sort > "$TMP/env-runtime"
for agent in risk $TEAMS; do
  image="$PROJECT/agent-$agent"
  volumes="$(docker image inspect "$image" --format '{{json .Config.Volumes}}')"
  check "agent-$agent declares no volume (topology.md 5.6): $volumes" test "$volumes" = "null"
  files_of "$image" "$TMP/$agent"
  comm -13 "$TMP/runtime" "$TMP/$agent" > "$TMP/added-$agent"
  comm -23 "$TMP/runtime" "$TMP/$agent" > "$TMP/removed-$agent"
  printf '%s\n' app/agent.yaml app/generated app/generated/contracts "app/generated/contracts/$agent.json" \
    app/generated/instructions "app/generated/instructions/$agent.md" app/generated/mcp "app/generated/mcp/$agent.tools.json" \
    app/generated/openapi "app/generated/openapi/$agent.openapi.json" app/generated/questions \
    "app/generated/questions/$agent.json" | sort > "$TMP/section3-$agent"
  check "case 11: agent-$agent adds exactly agent.yaml and its five generated files to the runtime ($(wc -l < "$TMP/added-$agent") paths added, $(wc -l < "$TMP/removed-$agent") removed; no team/, no test form)" \
    sh -c "cmp -s '$TMP/added-$agent' '$TMP/section3-$agent' && test ! -s '$TMP/removed-$agent'"
  check "agent-$agent: the runtime's command, user and entry point" test \
    "$(docker image inspect "$image" --format '{{json .Config.Cmd}} {{.Config.User}} {{json .Config.Entrypoint}}')" = \
    "$(docker image inspect "$PROJECT/agent-runtime" --format '{{json .Config.Cmd}} {{.Config.User}} {{json .Config.Entrypoint}}')"
  docker image inspect "$image" --format '{{range .Config.Env}}{{println .}}{{end}}' | sort > "$TMP/env-$agent"
  check "agent-$agent sets one variable more than the runtime: AGENT_IMAGE=$agent" \
    test "$(comm -13 "$TMP/env-runtime" "$TMP/env-$agent" | grep -v '^$')" = "AGENT_IMAGE=$agent"
done

step "1 the project starts; first-builds-eu makes the EU builds"
started=$(date +%s)
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in query-api-eu llm-gateway-eu agent-risk-m001-eu $NEW; do
  check "$service is healthy" healthy "$service" 600
done
code="$(exit_code first-builds-eu 1500)"
check "first-builds-eu ended with exit code 0 ($code) after $(( $(date +%s) - started )) s" test "$code" = "0"

step "2 /readyz of the agents"
for service in agent-risk-m001-eu $NEW; do
  ready="$(docker exec "$(cid "$service")" python -c "import httpx; print(httpx.get('http://127.0.0.1:8000/readyz', timeout=10).text)" 2>&1 | tr -d '\r')"
  check "$service /readyz: $ready" \
    test "$ready" = '{"status":"ready","checks":{"keys":true,"generated":true,"query_api":true,"llm_gateway":true}}'
done

step "3 one answered run per new team, three in a row on the same container"
for agent in $TEAMS; do
  person="$(signin "$(person_of "$agent")")"
  case "$person" in ""|FAIL*) fail "$(person_of "$agent") could not sign in: $person"; continue;; esac
  ok "$(person_of "$agent") signed in (code flow with PKCE), token exchanged for ifp-platform-eu"
  turn "$agent" "$person" | tee "$TMP/turn-$agent" | sed 's/^/     | /'
  check "the $agent runs: no line FAIL ($(grep -c '^ok' "$TMP/turn-$agent") ok, $(grep -c '^xfail' "$TMP/turn-$agent") xfail)" \
    sh -c "grep -q '^ok' '$TMP/turn-$agent' && ! grep -q '^FAIL' '$TMP/turn-$agent'"
done

step "4 the containers: read-only, uid 10001, memory"
for service in $NEW; do
  id="$(cid "$service")"
  out="$(docker exec "$id" python -c "open('/app/probe', 'w')" 2>&1)"
  check "$service: writing under /app fails (read-only file system)" sh -c "printf '%s' \"\$1\" | grep -q 'Read-only file system'" _ "$out"
  check "$service: uid 10001, read-only root" test "$(docker inspect --format '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}}' "$id")" = "10001:10001 true"
  check "$service: nothing written into /tmp by the runs" test -z "$(docker exec "$id" find /tmp -type f 2>/dev/null)"
  peak="$(docker exec "$id" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
  check "$service: memory peak $(( ${peak:-0} / 1048576 )) MiB of 128 (no swap), now $(docker stats --no-stream --format '{{.MemUsage}}' "$id"); not killed" \
    test "${peak:-0}" -gt 0 -a "${peak:-0}" -lt 134217728 -a "$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$id")" = "false 0"
done

step "5 the agents' logs (ART-13, in small)"
for service in $NEW; do
  logs="$($C logs --no-log-prefix "$service" 2>/dev/null)"
  check "$service: no question, parameter value, fact value, statement or token in the log; run_started and run_done present" \
    sh -c "! printf '%s\n' \"\$1\" | grep -q -i -e 'Northwind' -e 'Luxembourg' -e 'MND-EU-001' -e 'ISS-GL-0001' -e 'INS-GL-0001' -e 'RST-EU' -e 'FND-EU' -e 'eyJ' && printf '%s\n' \"\$1\" | grep -q '\"run_started\"' && printf '%s\n' \"\$1\" | grep -q '\"run_done\"'" _ "$logs"
done

step "6 stop"
for service in $NEW; do
  $C stop "$service" >/dev/null 2>&1
  code="$(docker inspect --format '{{.State.ExitCode}}' "$(cid "$service")")"
  check "$service stops with exit code 0 ($code)" test "$code" = "0"
done

echo
rm -rf "$TMP"
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "agents L3 (branch 25): all steps ok"; exit 0; fi
echo "agents L3 (branch 25): $failures step(s) FAIL"
exit 1
