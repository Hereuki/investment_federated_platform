#!/usr/bin/env bash
# The database tests of registry-api (level L2), all steps, in a throw-away Compose project.
#
#   services/registry-api/checks/l2.sh          build, start, test, remove everything again
#   KEEP=1 services/registry-api/checks/l2.sh   leave the project running at the end
#   services/registry-api/checks/l2.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it
# makes is named b13-registry... and is removed at the end, by name. Another name (to run a
# second copy on the same machine): L2_PROJECT=<name> services/registry-api/checks/l2.sh
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   1  the main suite (pytest, everything not marked "phase")
#   2  the audit stand-in stopped: no audited change; an instance started meanwhile serves nothing
#   3  the database stopped: 503 on every route; started again: data intact, service goes on
#   4  REG-18: the service stopped (SIGTERM) during a switch, started again
#   5  REG-18: the service killed (SIGKILL) during a switch, started again
#   6  checks/stack.sh against this project (the slice check, all lines ok)
#   7  checks/stack.sh against the image without release.json, target bare (expected: FAIL lines)
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-b13-registry}"
export L2_PROJECT="$PROJECT"   # compose.test.yaml names the project and its images with it
FILE=services/registry-api/compose.test.yaml
C="docker compose -p $PROJECT -f $FILE"
IMAGES="$PROJECT/test $PROJECT/fake-audit $PROJECT/registry-api-demo $PROJECT/registry-api-bare $PROJECT/registry-api
$PROJECT/keys-init $PROJECT/volumes-init $PROJECT/postgres $PROJECT/python-base"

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

# pytest -m <marker> in a new runner container. Never starts or restarts another container.
tests() {
  local marker="$1"; shift
  $C --progress quiet --profile test run --rm --no-deps -T "$@" test \
    python -m pytest -q -p no:cacheprovider -rsP -m "$marker"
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
for service in platform-db-eu platform-db-scratch-eu audit-service-eu registry-api-eu registry-api-twin-eu registry-api-graph-eu registry-api-bare-eu; do
  check "$service is healthy" healthy "$service"
done

step "1 the main suite"
check "the main suite" tests "not phase" -e L2_FRESH=1

step "2 the audit stand-in stopped"
check "a state to work on" tests audit_prepare
$C stop audit-service-eu >/dev/null 2>&1
$C restart registry-api-twin-eu >/dev/null 2>&1
check "the second instance starts without the audit service" healthy registry-api-twin-eu
check "no audited change while the audit service is down" tests audit_down
$C start audit-service-eu >/dev/null 2>&1
check "the audit stand-in is back" healthy audit-service-eu
check "the waiting instance serves again; the changes are made" tests audit_back

step "3 the database stopped"
check "a state to find again" tests db_prepare
$C stop platform-db-eu >/dev/null 2>&1
check "503 on every route while the database is down" tests db_down
cli_out="$($C exec -T registry-api-eu python -m app.cli slots 2>&1)"; cli_code=$?
if [ "$cli_code" -eq 1 ] && [ "$(printf '%s\n' "$cli_out" | wc -l)" -eq 1 ]; then
  ok "python -m app.cli ends with exit code 1 and one sentence: $cli_out"
else
  fail "python -m app.cli ends with exit code 1 and one sentence (exit code $cli_code): $cli_out"
fi
$C start platform-db-eu >/dev/null 2>&1
check "the database is back" healthy platform-db-eu
check "the data is intact and the service goes on without a restart" tests db_back

for how in "stopped (SIGTERM)" "killed (SIGKILL)"; do
  if [ "$how" = "stopped (SIGTERM)" ]; then number=4; else number=5; fi
  step "$number REG-18: the service $how during a switch"
  check "a switch that waits for its audit event" tests kill_prepare
  if [ "$number" = 4 ]; then
    $C stop -t 25 registry-api-eu >/dev/null 2>&1
  else
    $C kill -s KILL registry-api-eu >/dev/null 2>&1
  fi
  id="$($C ps -a -q registry-api-eu | head -n 1)"
  echo "     registry-api-eu: $(docker inspect --format '{{.State.Status}}, exit code {{.State.ExitCode}}' "$id" 2>/dev/null)"
  check "the state is fully old" tests kill_check
  $C start registry-api-eu >/dev/null 2>&1
  check "registry-api-eu starts again" healthy registry-api-eu
  check "it serves the old build; the switch can be made: fully new" tests kill_after
done

step "6 checks/stack.sh against this project"
check "an empty registry" tests reset_only
COMPOSE="$C" CELL=eu "$here/stack.sh"; stack_code=$?
if [ "$stack_code" -eq 0 ]; then ok "checks/stack.sh: every line ok, exit code 0"; else fail "checks/stack.sh (exit code $stack_code)"; fi

step "7 checks/stack.sh against the image without release.json (target bare; FAIL lines are expected here)"
bare_out="$(COMPOSE="$C" CELL=eu REGISTRY_SERVICE=registry-api-bare-eu "$here/stack.sh")"; bare_code=$?
printf '%s\n' "$bare_out" | sed 's/^/     | /'
bare_fail="$(printf '%s\n' "$bare_out" | grep -c '^FAIL ')"
bare_ok="$(printf '%s\n' "$bare_out" | grep -c '^ok   ')"
# The image holds the generated policy data (5 scopes, 5 projections: one ok line more than
# before the compiler wrote it); only release.json is taken away.
if [ "$bare_code" -eq 1 ] && [ "$bare_fail" -eq 14 ] && [ "$bare_ok" -eq 5 ]; then
  ok "without release.json: 5 lines ok, 14 lines FAIL, exit code 1, nothing changed"
else
  fail "without release.json: expected 5 ok and 14 FAIL, got $bare_ok ok and $bare_fail FAIL (exit code $bare_code)"
fi

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "registry-api L2: all steps ok"; exit 0; fi
echo "registry-api L2: $failures step(s) FAIL"
exit 1
