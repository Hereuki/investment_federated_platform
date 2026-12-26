#!/usr/bin/env bash
# Agent runs in plan mode `model` on the hosted route (level L3, branch 29), in a throw-away Compose
# project: the real platform around the query API (services/query-api/compose.test.yaml), the
# runtime's stack test (agents/_runtime/compose.test.yaml: the real gateway, the test client
# `ask`), the team containers (agents/_runtime/checks/teams/compose.test.yaml) and
# services/llm-gateway/compose.hosted-agent.yaml (llm-egress, fake-anthropic, the gateway with
# ANTHROPIC_API_KEY=fake-key). No real key anywhere.
#
#   sh services/llm-gateway/checks/l3_hosted_agent.sh          build, start, test, remove everything
#   KEEP=1 sh services/llm-gateway/checks/l3_hosted_agent.sh   leave the project running
#   sh services/llm-gateway/checks/l3_hosted_agent.sh down     only remove the project
#
# Only what the run needs is started (with what it depends on): first-builds-eu, query-api-eu,
# keycloak, llm-gateway-eu, llm-egress-eu, fake-anthropic-eu, agent-research-public-eu. No
# published port, no host folder; everything is named ifp-t29... and removed at the end.
#
# Steps (one line "ok", "xfail" or "FAIL" each; exit code 0 only when no line says FAIL):
#   1  the project starts; first-builds-eu makes the EU builds; the services are healthy
#   2  two runs of agent-research-public-eu in plan mode model (checks/hosted_agent_check.py in
#      the test client): one without a tool, one with a tool round; the fake's record
#   3  the memory peak of llm-egress (64 MiB) and of the agent (128 MiB); the key in no log line
#   4  stop: exit code 0
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t29}"
export L2_PROJECT="$PROJECT"
C="docker compose -p $PROJECT -f services/query-api/compose.test.yaml -f agents/_runtime/compose.test.yaml -f agents/_runtime/checks/teams/compose.test.yaml -f services/llm-gateway/compose.hosted-agent.yaml"
# The ten Neo4j slots are named: nothing depends on them, and first-builds-eu needs them (each
# build waits for its slot to load it; without them every build fails slot_not_ready).
SLOTS="neo4j-slot-01-eu neo4j-slot-02-eu neo4j-slot-03-eu neo4j-slot-04-eu neo4j-slot-05-eu neo4j-slot-06-eu
neo4j-slot-07-eu neo4j-slot-08-eu neo4j-slot-09-eu neo4j-slot-10-eu"
RUN="first-builds-eu query-api-eu keycloak llm-gateway-eu llm-egress-eu fake-anthropic-eu agent-research-public-eu $SLOTS"
IMAGES="agent-runtime agent-risk agent-research agent-client agent-trading agent-ops agent-hostile llm-gateway
llm-egress fake-anthropic ask test fakes query-api projection-builder first-builds ingest catalog-api registry-api
session-service audit-service audit-anchor seed-data keys-init volumes-init postgres opa neo4j-slot keycloak python-base"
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
# run_check.py without its main block, then this branch's check: one script for the test client.
script() { sed '/^if __name__ == "__main__":/,$d' agents/_runtime/checks/teams/run_check.py; cat services/llm-gateway/checks/hosted_agent_check.py; }

step "1 build and start"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
if ! $C --progress quiet up -d $RUN; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in query-api-eu llm-egress-eu fake-anthropic-eu llm-gateway-eu agent-research-public-eu; do
  check "$service is healthy" healthy "$service" 600
done
code="$(exit_code first-builds-eu 1500)"
check "first-builds-eu ended with exit code 0 ($code)" test "$code" = "0"

step "2 agent runs in plan mode model on the hosted route"
script > "$TMP/check.py"
person="$($C --progress quiet --profile test run --rm --no-deps -T -e CHECK_USER=ravi.research ask python - signin < "$TMP/check.py" | tr -d '\r')"
case "$person" in ""|FAIL*) fail "ravi.research could not sign in: $person";;
  *)
    ok "ravi.research signed in (code flow with PKCE), token exchanged for ifp-platform-eu"
    $C --progress quiet --profile test run --rm --no-deps -T -e "PERSON_TOKEN=$person" ask python - hosted < "$TMP/check.py" \
      | tr -d '\r' | tee "$TMP/hosted" | sed 's/^/     | /'
    check "the hosted runs: no line FAIL ($(grep -c '^ok' "$TMP/hosted") ok, $(grep -c '^xfail' "$TMP/hosted") xfail)" \
      sh -c "grep -q '^ok' '$TMP/hosted' && ! grep -q '^FAIL' '$TMP/hosted'"
    ;;
esac

step "3 memory and logs"
for pair in "llm-egress-eu 67108864" "agent-research-public-eu 134217728" "fake-anthropic-eu 100663296"; do
  set -- $pair
  id="$(cid "$1")"
  peak="$(docker exec "$id" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
  check "$1: memory peak $(( ${peak:-0} / 1048576 )) MiB of $(( $2 / 1048576 )); not killed" \
    test "${peak:-0}" -gt 0 -a "${peak:-0}" -lt "$2" -a "$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$id")" = "false 0"
done
logs="$($C logs --no-log-prefix llm-gateway-eu llm-egress-eu fake-anthropic-eu agent-research-public-eu 2>/dev/null)"
check "the key 'fake-key' is in no log line" sh -c "! printf '%s' \"\$1\" | grep -q 'fake-key'" _ "$logs"
check "no question text in the logs of the gateway, the proxy and the agent" \
  sh -c "! printf '%s' \"\$1\" | grep -q -e 'Northwind' -e 'ISS-GL-0001'" _ "$($C logs --no-log-prefix llm-gateway-eu llm-egress-eu agent-research-public-eu 2>/dev/null)"

step "4 stop"
for service in llm-egress-eu fake-anthropic-eu llm-gateway-eu agent-research-public-eu; do
  $C stop "$service" >/dev/null 2>&1
  check "$service stops with exit code 0" test "$(docker inspect --format '{{.State.ExitCode}}' "$(cid "$service")")" = "0"
done

echo
rm -rf "$TMP"
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "llm-gateway L3 hosted agent (branch 29): all steps ok"; exit 0; fi
echo "llm-gateway L3 hosted agent (branch 29): $failures step(s) FAIL"
exit 1
