#!/usr/bin/env bash
# The database tests of session-service (level L2), all steps, in a throw-away Compose project.
#
#   sh services/session-service/checks/l2.sh          build, start, test, remove everything again
#   KEEP=1 sh services/session-service/checks/l2.sh   leave the project running at the end
#   sh services/session-service/checks/l2.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it
# makes is named ifp-t17-session... and is removed at the end, by name. Another name (to run a
# second copy on the same machine): L2_PROJECT=<name> sh services/session-service/checks/l2.sh
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   1  the main suite (pytest, everything not marked "phase")
#   2  SES-21: session-service-eu restarted on the same database
#   3  opa stopped: no session; contexts, state and close still answer
#   4  the database stopped: 503 platform_db_unavailable, the JWKS still answers; started
#      again: the service goes on without a restart
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t17-session}"
export L2_PROJECT="$PROJECT"
FILE=services/session-service/compose.test.yaml
C="docker compose -p $PROJECT -f $FILE"
IMAGES="$PROJECT/test $PROJECT/fake-audit $PROJECT/fake-keycloak $PROJECT/session-service $PROJECT/opa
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
for service in platform-db-eu opa-eu audit-service-eu keycloak session-service-eu session-service-twin-eu; do
  check "$service is healthy" healthy "$service"
done

step "1 the main suite"
check "the main suite" tests "not phase"

step "2 SES-21: a restart on the same database"
$C restart session-service-eu >/dev/null 2>&1
check "session-service-eu is healthy again" healthy session-service-eu
check "migrations applied once; release.loaded written again; sessions kept" tests restarted

step "3 opa stopped"
$C stop opa-eu >/dev/null 2>&1
check "503 policy_unavailable, no row; contexts and state answer" tests opa_down
$C start opa-eu >/dev/null 2>&1
check "opa is back" healthy opa-eu

step "4 the database stopped"
$C stop platform-db-eu >/dev/null 2>&1
check "503 platform_db_unavailable; the JWKS still answers" tests db_down
$C start platform-db-eu >/dev/null 2>&1
check "the database is back" healthy platform-db-eu
check "the service goes on without a restart" tests db_back

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "session-service L2: all steps ok"; exit 0; fi
echo "session-service L2: $failures step(s) FAIL"
exit 1
