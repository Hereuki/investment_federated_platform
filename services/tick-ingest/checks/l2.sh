#!/usr/bin/env bash
# The L2 tests of tick-ingest and of the live database server, all steps, in a throw-away
# Compose project (services/tick-ingest/compose.test.yaml).
#
#   services/tick-ingest/checks/l2.sh          build, start, test, remove everything again
#   KEEP=1 services/tick-ingest/checks/l2.sh   leave the project running at the end
#   services/tick-ingest/checks/l2.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes
# is named ifp-t30... and is removed at the end, by name. Another name (to run a second copy on
# the same machine): L2_PROJECT=<name> services/tick-ingest/checks/l2.sh
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   0  DBL-03: a live server just started is not ready, then it is healthy
#   1  the project as the platform starts it; tick-ingest-eu healthy; its image declares no volume
#   2  the main suite (cases 7 to 13, 17, 18, 20; TIN-01 to TIN-06, TIN-08, TIN-10; DBL-01, DBL-04
#      to DBL-11; freshness)
#   3  audit-service refuses every event (case 14, TIN-09)
#   4  live-db-eu stopped, then started (case 16)
#   5  live-db-eu stopped, tick-ingest-eu killed after the record commit, both started (case 15, TIN-07)
#   6  kafka-eu restarted (TIN-14)
#   7  tick-ingest-eu and live-db-eu restarted: migrations once, first-start scripts once (case 20, DBL-02)
#   8  the logs of tick-ingest-eu hold no tick value (case 21, TIN-15); memory within 128 MiB (DBL-05)
#
# Written in branch 30; first run at the integration of phase D: all steps ok (278 s).
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t30}"
export L2_PROJECT="$PROJECT"
FILE=services/tick-ingest/compose.test.yaml
C="docker compose -p $PROJECT -f $FILE"
IMAGES="$PROJECT/runner $PROJECT/fake-control $PROJECT/tick-ingest $PROJECT/keys-init $PROJECT/volumes-init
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
tests() {   # pytest -m <marker> in a new runner container; never starts another container
  local marker="$1"; shift
  $C --progress quiet --profile test run --rm --no-deps -T "$@" test \
    python -m pytest -q -p no:cacheprovider -rsxX -m "$marker"
}
check() { local what="$1"; shift; if "$@"; then ok "$what"; else fail "$what"; fi; }
healthy() {  # wait until a service's container is healthy (up to 300 seconds)
  local service="$1" id status n=0
  while [ "$n" -lt 300 ]; do
    id="$($C ps -q "$service" 2>/dev/null | head -n 1)"
    status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$id" 2>/dev/null)"
    [ "$status" = "healthy" ] && return 0
    n=$((n + 1)); sleep 1
  done
  echo "$service is $status after 300 seconds"; return 1
}

step "build"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
volumes="$(docker image inspect "$PROJECT/tick-ingest" --format '{{json .Config.Volumes}}')"
check "the image declares no volume (topology.md 5.6): $volumes" test "$volumes" = "null"

step "0 DBL-03: health before and after the first start"
$C --progress quiet up -d --no-deps live-db-eu >/dev/null 2>&1
if $C exec -T live-db-eu pg_isready -h 127.0.0.1 -p 5432 -U postgres -d postgres >/dev/null 2>&1; then
  fail "DBL-03: not ready while the first start runs"
else
  ok "DBL-03: not ready while the first start runs"
fi
check "DBL-03: healthy after the first start" healthy live-db-eu

step "1 the project as the platform starts it"
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 60; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in kafka-eu record-db-eu live-db-eu audit-service-eu catalog-api-eu tick-ingest-eu; do
  check "$service is healthy" healthy "$service"
done
code="$(docker inspect --format '{{.State.ExitCode}}' "$($C ps -a -q record-prepare-eu)")"
check "record-prepare-eu ended with exit code 0 ($code)" test "$code" = "0"
check "tick-ingest logged its migrations once" \
  sh -c "$C logs --no-log-prefix tick-ingest-eu | grep '\"live_db_migrations\"' | grep -q '0001_latest_value.sql'"

step "2 the main suite"
check "the main suite" tests main

step "3 audit-service refuses every event (case 14, TIN-09)"
check "nothing committed, offsets not committed, not ready" tests audit_down
check "after it returns: stored once" tests audit_back

step "4 live-db down (case 16)"
$C stop live-db-eu >/dev/null 2>&1
check "history committed, offsets wait" tests live_down
$C start live-db-eu >/dev/null 2>&1
check "live-db-eu is healthy again" healthy live-db-eu
check "the latest values, then the offsets" tests live_back

step "5 a crash after the record commit (case 15, TIN-07)"
$C stop live-db-eu >/dev/null 2>&1
check "published; the history is committed, the offsets are not" tests crash_publish
$C kill -s SIGKILL tick-ingest-eu >/dev/null 2>&1
$C start live-db-eu >/dev/null 2>&1
check "live-db-eu is healthy again" healthy live-db-eu
$C start tick-ingest-eu >/dev/null 2>&1
check "tick-ingest-eu is healthy again" healthy tick-ingest-eu
check "no duplicate; the latest values are right" tests crash_check

step "6 the broker restarted (TIN-14)"
$C restart kafka-eu >/dev/null 2>&1
check "kafka-eu is healthy again" healthy kafka-eu
check "the consumer goes on from its committed offset" tests broker_check

step "7 restarts (case 20, DBL-02)"
$C restart live-db-eu >/dev/null 2>&1
check "live-db-eu is healthy again" healthy live-db-eu
first_start="$($C logs --no-log-prefix live-db-eu 2>/dev/null | grep -c 'first start (live): 01_roles')"
check "DBL-02: the first-start scripts ran once ($first_start)" test "$first_start" = "1"
$C restart tick-ingest-eu >/dev/null 2>&1
check "tick-ingest-eu is healthy again" healthy tick-ingest-eu
check "the migrations were not applied again" \
  sh -c "$C logs --no-log-prefix tick-ingest-eu | grep '\"live_db_migrations\"' | tail -n 1 | grep -Eq '\"applied\": ?\[\]'"
check "migrations once, data intact" tests restart_check

step "8 logs and memory (case 21, TIN-15, DBL-05)"
lines="$($C logs --no-log-prefix tick-ingest-eu 2>/dev/null)"
check "case 21, TIN-15: the logs hold no tick value, series or payload" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -e 'TICK-INS-GL' -e 'MARK-PRT' -e '\"value\"' -e '710000' -e 'this is not json'" _ "$lines"
limit="$(docker inspect --format '{{.HostConfig.Memory}}' "$($C ps -q live-db-eu)")"
check "DBL-05: live-db-eu runs within 128 MiB ($limit)" test "$limit" = "134217728"
check "DBL-05: live-db-eu was never killed for memory" \
  test "$(docker inspect --format '{{.State.OOMKilled}}' "$($C ps -q live-db-eu)")" = "false"
check "tick-ingest-eu was never killed for memory" \
  test "$(docker inspect --format '{{.State.OOMKilled}}' "$($C ps -q tick-ingest-eu)")" = "false"
docker stats --no-stream --format '     | {{.Name}} {{.MemUsage}}' $($C ps -q tick-ingest-eu live-db-eu kafka-eu) 2>/dev/null

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "tick-ingest L2: all steps ok"; exit 0; fi
echo "tick-ingest L2: $failures step(s) FAIL"
exit 1
