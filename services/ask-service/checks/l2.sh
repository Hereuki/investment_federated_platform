#!/usr/bin/env bash
# The database tests of ask-service (level L2), all steps, in a throw-away Compose project.
#
#   sh services/ask-service/checks/l2.sh          build, start, test, remove everything again
#   KEEP=1 sh services/ask-service/checks/l2.sh   leave the project running at the end
#   sh services/ask-service/checks/l2.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes
# is named ifp-t21-ask... and is removed at the end, by name. Another name (to run a second copy
# on the same machine): L2_PROJECT=<name> sh services/ask-service/checks/l2.sh
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   0  build; ifp/ask-service declares no volume (4.5); it holds no test form of the questions
#   1  ASK-25: two instances started together on one database: the migrations applied once
#      (advisory lock 7204), release.loaded written by each start
#   2  the main suite (ASK-03, ASK-04, a whole turn on the real database, follow-up, twin)
#   3  ASK-22 for real: a restart during a turn: interrupted; release.loaded again; nothing applied
#   4  the database stopped: 503 platform_db_unavailable; started again: goes on without a restart
#   5  memory under the 256 MiB of the topology, no restart; read-only root; stop with exit code 0
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t21-ask}"
export L2_PROJECT="$PROJECT"
FILE=services/ask-service/compose.test.yaml
C="docker compose -p $PROJECT -f $FILE"
IMAGES="$PROJECT/test $PROJECT/fakes $PROJECT/ask-service $PROJECT/keys-init $PROJECT/volumes-init $PROJECT/postgres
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
check() { local what="$1"; shift; if "$@"; then ok "$what"; else fail "$what"; fi; }
tests() {   # pytest -m <marker> in a new runner container. Never starts another container.
  local marker="$1"; shift
  $C --progress quiet --profile test run --rm --no-deps -T "$@" test \
    python -m pytest -q -p no:cacheprovider -rs -m "$marker"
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
cid() { $C ps -a -q "$1" | head -n 1; }

step "0 build"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
volumes="$(docker image inspect "$PROJECT/ask-service" --format '{{json .Config.Volumes}}')"
check "ifp/ask-service declares no volume (topology.md 5.6): $volumes" test "$volumes" = "null"
held="$(docker run --rm --entrypoint ls "$PROJECT/ask-service" /app/generated/questions | tr -d '\r' | tr '\n' ' ')"
check "the image holds the five routing forms and no test form: $held" \
  test "$held" = "client.json ops.json research.json risk.json trading.json "

step "1 ASK-25: two instances start together on one database"
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in platform-db-eu fakes ask-service-eu ask-service-twin-eu; do
  check "$service is healthy" healthy "$service"
done
check "ASK-25 first start: migrations once, release.loaded per start" tests "after_start"
check "both logs name the migrations they applied (one 1, the other 0)" sh -c \
  "$(printf '%s' "$C") logs --no-log-prefix ask-service-eu ask-service-twin-eu 2>/dev/null | grep '\"start_prepared\"' | grep -o '\"migrations_applied\": [0-9]*' | sort | tr '\n' ' ' | grep -q '\"migrations_applied\": 0 \"migrations_applied\": 1'"

step "2 the main suite"
check "the main suite" tests "not phase"

step "3 ASK-22: a restart during a turn"
check "a turn is running" tests "before_restart"
$C restart ask-service-eu >/dev/null 2>&1
check "ask-service-eu is healthy again" healthy ask-service-eu
check "the turn is interrupted, release.loaded again, nothing applied again" tests "after_restart"

step "4 the database stopped and started again"
$C stop platform-db-eu >/dev/null 2>&1
check "503 platform_db_unavailable while the database is stopped" tests "db_down"
$C start platform-db-eu >/dev/null 2>&1
check "platform-db-eu is healthy again" healthy platform-db-eu
sleep 2
check "a turn is answered again, without a restart of ask-service" tests "after_restarts"

step "5 memory, file system, stop"
peak="$(docker exec "$(cid ask-service-eu)" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
echo "     | ask-service-eu memory peak: $(( ${peak:-0} / 1048576 )) MiB of 256 (no swap)"
check "the memory peak stays under 256 MiB" test "${peak:-0}" -gt 0 -a "${peak:-0}" -lt 268435456
check "nothing was killed or restarted" test \
  "$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$(cid ask-service-eu)")" = "false 0"
out="$(docker exec "$(cid ask-service-eu)" python -c "open('/app/probe', 'w')" 2>&1)"
check "the root file system is read-only" sh -c "printf '%s' \"\$1\" | grep -q 'Read-only file system'" _ "$out"
logs="$($C logs --no-log-prefix ask-service-eu ask-service-twin-eu 2>/dev/null)"
check "no question, answer text, fact value or token in the logs" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -i -e 'factor exposures moved' -e 'changed by' -e 'PRT-EU-M001' -e '-0.31' -e 'eyJ'" _ "$logs"
$C stop ask-service-eu ask-service-twin-eu >/dev/null 2>&1
check "ask-service-eu stops with exit code 0" test "$(docker inspect --format '{{.State.ExitCode}}' "$(cid ask-service-eu)")" = "0"
check "ask-service-twin-eu stops with exit code 0" test \
  "$(docker inspect --format '{{.State.ExitCode}}' "$(cid ask-service-twin-eu)")" = "0"

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "ask-service L2: all steps ok"; exit 0; fi
echo "ask-service L2: $failures step(s) FAIL"
exit 1
