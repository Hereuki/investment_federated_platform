#!/usr/bin/env bash
# The container tests of llm-gateway (level L2), all steps, in a throw-away Compose project.
#
#   sh services/llm-gateway/checks/l2.sh          build, start, test, remove everything again
#   KEEP=1 sh services/llm-gateway/checks/l2.sh   leave the project running at the end
#   sh services/llm-gateway/checks/l2.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it
# makes is named ifp-t19-gateway... and is removed at the end, by name. Another name (to run a
# second copy on the same machine): L2_PROJECT=<name> sh services/llm-gateway/checks/l2.sh
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   1  the main suite (pytest, everything not marked "phase")
#   2  audit-service stopped: no run is opened (503 audit_unavailable)
#   3  session-service stopped: every path with a session is 503 session_state_unavailable
#   4  opa stopped: no preview and no run (503 policy_unavailable)
#   5  the gateway restarted: release.loaded again, the open run is gone (404)
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t19-gateway}"
export L2_PROJECT="$PROJECT"
FILE=services/llm-gateway/compose.test.yaml
C="docker compose -p $PROJECT -f $FILE"
IMAGES="$PROJECT/test $PROJECT/fakes $PROJECT/llm-gateway $PROJECT/opa $PROJECT/keys-init $PROJECT/volumes-init
$PROJECT/python-base"

down() {
  $C --profile test down --volumes --remove-orphans >/dev/null 2>&1
  for image in $IMAGES; do docker image rm "$image" >/dev/null 2>&1; done
  left="$(docker ps -a --filter "label=com.docker.compose.project=$PROJECT" -q | wc -l)"
  volumes="$(docker volume ls --filter "label=com.docker.compose.project=$PROJECT" -q | wc -l)"
  echo "removed the project $PROJECT (containers left: $left, volumes left: $volumes)"
}

if [ "${1:-}" = "down" ]; then down; exit 0; fi

failures=0
ok()   { echo "ok   $*"; }
fail() { echo "FAIL $*"; failures=$((failures + 1)); }
step() { echo; echo "== $*"; }

tests() {   # pytest -m <marker> in a new runner container. Never starts another container.
  local marker="$1"; shift
  $C --progress quiet --profile test run --rm --no-deps -T "$@" test \
    python -m pytest -q -p no:cacheprovider -rs -m "$marker"
}
check() {   # check <what> <command...>
  local what="$1"; shift
  if "$@"; then ok "$what"; else fail "$what"; fi
}
healthy() {  # wait until a service's container is healthy (up to 150 seconds)
  local service="$1" id status n=0
  while [ "$n" -lt 150 ]; do
    id="$($C ps -q "$service" 2>/dev/null | head -n 1)"
    status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$id" 2>/dev/null)"
    [ "$status" = "healthy" ] && return 0
    n=$((n + 1)); sleep 1
  done
  echo "$service is $status after 150 seconds"; return 1
}

step "build and start"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in opa-eu session-service-eu audit-service-eu llm-gateway-eu; do
  check "$service is healthy" healthy "$service"
done
check "the image declares no volume" test "$(docker image inspect "$PROJECT/llm-gateway" --format '{{json .Config.Volumes}}')" = "null"

step "1 the main suite"
check "the main suite" tests "not phase"

step "2 audit-service stopped"
$C stop audit-service-eu >/dev/null 2>&1
check "503 audit_unavailable, no run" tests audit_down
$C start audit-service-eu >/dev/null 2>&1
check "audit-service is back" healthy audit-service-eu

step "3 session-service stopped"
$C stop session-service-eu >/dev/null 2>&1
check "503 session_state_unavailable" tests session_down
$C start session-service-eu >/dev/null 2>&1
check "session-service is back" healthy session-service-eu

step "4 opa stopped"
$C stop opa-eu >/dev/null 2>&1
check "503 policy_unavailable" tests opa_down
$C start opa-eu >/dev/null 2>&1
check "opa is back" healthy opa-eu

step "5 the gateway restarted"
check "a run is open" tests restart_prepare
$C restart llm-gateway-eu >/dev/null 2>&1
check "llm-gateway-eu is healthy again" healthy llm-gateway-eu
check "release.loaded again; the open run is gone" tests restarted
check "stop with exit code 0" sh -c "$C stop llm-gateway-eu >/dev/null 2>&1 && test \"\$(docker inspect --format '{{.State.ExitCode}}' \$($C ps -aq llm-gateway-eu))\" = 0"

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "llm-gateway L2: all steps ok"; exit 0; fi
echo "llm-gateway L2: $failures step(s) FAIL"
exit 1
