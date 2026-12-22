#!/usr/bin/env bash
# The database tests of catalog-api (level L2), all steps, in a throw-away Compose project.
#
#   services/catalog-api/checks/l2.sh          build, start, test, remove everything again
#   KEEP=1 services/catalog-api/checks/l2.sh   leave the project running at the end
#   services/catalog-api/checks/l2.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes
# is named ifp-t11... and is removed at the end, by name. Another name (to run a second copy on
# the same machine): L2_PROJECT=<name> services/catalog-api/checks/l2.sh
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   1  the main suite (pytest, everything not marked "phase"), on a project just started
#   2  the audit stand-in stopped: an instance started meanwhile is healthy, not ready, 503
#   3  the database stopped: 503 on every route; the command line ends with exit code 1;
#      started again: data intact, the service goes on (DBP-02)
#   4  catalog-api-eu restarted on its database: no migration again, release.loaded again (CAT-14)
#   5  the command line prints one line per product (api/catalog-api.md, section 8)
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t11}"
export L2_PROJECT="$PROJECT"   # compose.test.yaml names the project and its images with it
FILE=services/catalog-api/compose.test.yaml
C="docker compose -p $PROJECT -f $FILE"
IMAGES="$PROJECT/test $PROJECT/fake-audit $PROJECT/catalog-api $PROJECT/keys-init $PROJECT/volumes-init
$PROJECT/postgres $PROJECT/python-base"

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
    python -m pytest -q -p no:cacheprovider -rsxX -m "$marker"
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
# DBP-03: the health check of the database server (pg_isready) turns healthy.
for service in platform-db-eu platform-db-scratch-eu audit-service-eu catalog-api-eu catalog-api-twin-eu; do
  check "$service is healthy" healthy "$service"
done
volumes="$(docker image inspect "$PROJECT/catalog-api" --format '{{json .Config.Volumes}}')"
check "the image declares no volume (topology.md 5.6): $volumes" test "$volumes" = "null"

step "1 the main suite"
check "the main suite" tests "not phase" -e L2_FRESH=1

step "2 the audit stand-in stopped"
$C stop audit-service-eu >/dev/null 2>&1
$C restart catalog-api-twin-eu >/dev/null 2>&1
check "the second instance starts without the audit service" healthy catalog-api-twin-eu
check "healthy, not ready, 503 on every route" tests audit_down
$C start audit-service-eu >/dev/null 2>&1
check "the audit stand-in is back" healthy audit-service-eu
check "the waiting instance writes release.loaded and serves" tests audit_back

step "3 the database stopped"
check "a catalog to find again" tests db_prepare
$C stop platform-db-eu >/dev/null 2>&1
check "503 on every route while the database is down" tests db_down
cli_out="$($C exec -T catalog-api-eu python -m app.cli products 2>&1)"; cli_code=$?
if [ "$cli_code" -eq 1 ] && [ "$(printf '%s\n' "$cli_out" | wc -l)" -eq 1 ]; then
  ok "python -m app.cli ends with exit code 1 and one sentence: $cli_out"
else
  fail "python -m app.cli ends with exit code 1 and one sentence (exit code $cli_code): $cli_out"
fi
$C start platform-db-eu >/dev/null 2>&1
check "the database is back" healthy platform-db-eu
check "DBP-02: the data is intact and the service goes on without a restart" tests db_back

step "4 catalog-api-eu restarted on its database"
check "the state before" tests restart_prepare
$C restart catalog-api-eu >/dev/null 2>&1
check "catalog-api-eu is healthy again" healthy catalog-api-eu
check "CAT-14: no migration again; release.loaded written again" tests restart_check

step "5 the command line"
cli_out="$($C exec -T catalog-api-eu python -m app.cli products 2>&1)"; cli_code=$?
lines="$(printf '%s\n' "$cli_out" | wc -l)"
if [ "$cli_code" -eq 0 ] && [ "$lines" -eq 22 ] && printf '%s\n' "$cli_out" | grep -q '^internal.holdings  *M-EU-001,M-EU-002 '; then
  ok "python -m app.cli products: a header and 21 lines, exit code 0"
else
  fail "python -m app.cli products (exit code $cli_code, $lines lines)"; printf '%s\n' "$cli_out" | sed 's/^/     | /'
fi

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "catalog-api L2: all steps ok"; exit 0; fi
echo "catalog-api L2: $failures step(s) FAIL"
exit 1
