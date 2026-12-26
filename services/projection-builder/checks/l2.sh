#!/usr/bin/env bash
# The database and stack tests of projection-builder (levels L2 and L3), in a throw-away Compose
# project.
#
#   services/projection-builder/checks/l2.sh          build, start, test, remove everything again
#   KEEP=1 services/projection-builder/checks/l2.sh   leave the project running at the end
#   services/projection-builder/checks/l2.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes is
# named ifp-t16... and is removed at the end, by name. Another name: L2_PROJECT=<name> ...
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   0  DBS-03: a serving server just started is not ready, then it is healthy
#   1  the platform's jobs (volumes, keys, landing files, ingest-batch-eu) and the services
#   2  DBS-01, 04, 05: the serving server after its first start
#   3  L2: builds made the way the builder makes them, on the real record data (BLD-01 to 13, 22;
#      DBS-06 to 15), builder container stopped
#   4  DBS-02: serving-db restarted, builds intact, first-start scripts not run again
#   5  services start in any order: the builder starts while registry-api is stopped and while
#      catalog-api answers 503 (its release.loaded not recorded yet); it waits and goes on
#   6  first-builds-eu as the platform starts it; L3: the slice check (Risk {M-EU-001} live on a
#      slot, a probe through the supervisor, no M-EU-002 marker), BLD-15, the other builds live
#      or reported failed
#   7  BLD-17 and case 22: rebuild a live scope twice
#   8  BLD-16: a builder whose test form holds a wrong expected value; the old build stays live
#   9  BLD-23: the builder killed in the middle of a build, started again
#   10 case 25: reconcile drops an unknown schema and removes a stray credential file
#   11 the command line: python -m app.cli status
#   12 BLD-05: a row behind two walls (writes a fixture row; last)
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t16}"
export L2_PROJECT="$PROJECT"
FILE=services/projection-builder/compose.test.yaml
C="docker compose -p $PROJECT -f $FILE"
ALL="--profile test --profile builder --profile wrongtest --profile first"
IMAGES="test fakes builder-wrongtest projection-builder first-builds ingest catalog-api registry-api session-service
seed-data keys-init volumes-init postgres opa neo4j-slot python-base"

down() {
  $C $ALL down --volumes --remove-orphans >/dev/null 2>&1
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
tests() {   # tests <marker>: pytest in a new runner container
  local marker="$1"; shift
  $C --progress quiet --profile test run --rm --no-deps -T "$@" test \
    python -m pytest -q -p no:cacheprovider -rsxX -m "$marker"
}
check() { local what="$1"; shift; if "$@"; then ok "$what"; else fail "$what"; fi; }
healthy() {
  local service="$1" limit="${2:-300}" id status n=0
  while [ "$n" -lt "$limit" ]; do
    id="$($C $ALL ps -q "$service" 2>/dev/null | head -n 1)"
    status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$id" 2>/dev/null)"
    [ "$status" = "healthy" ] && return 0
    n=$((n + 1)); sleep 1
  done
  echo "$service is $status after $limit seconds"; return 1
}
exit_code() {
  local service="$1" limit="${2:-900}" id state n=0
  while [ "$n" -lt "$limit" ]; do
    id="$($C $ALL ps -a -q "$service" 2>/dev/null | head -n 1)"
    state="$(docker inspect --format '{{.State.Status}}' "$id" 2>/dev/null)"
    if [ "$state" = "exited" ]; then docker inspect --format '{{.State.ExitCode}}' "$id"; return 0; fi
    n=$((n + 1)); sleep 1
  done
  echo "timeout"
}
builder_log() { $C $ALL logs --no-log-prefix "${1:-projection-builder-eu}" 2>/dev/null; }
audit_mode() {   # audit_mode <ok|unavailable> [caller]
  local only="${2:-}"
  $C --progress quiet --profile test run --rm --no-deps -T test python -c \
    "import httpx,sys; sys.exit(httpx.post('http://audit-service-eu:8000/_test/mode', json={'mode': '$1', 'only': ('$only' or None)}).status_code != 200)"
}
embedding_mode() {
  $C --progress quiet --profile test run --rm --no-deps -T test python -c \
    "import httpx,sys; sys.exit(httpx.post('http://embedding-eu:8000/_test/mode', json={'mode': '$1'}).status_code != 200)"
}
cli() { $C $ALL exec -T "${CLI_SERVICE:-projection-builder-eu}" python -m app.cli "$@"; }

step "build"
down >/dev/null
if ! $C --progress quiet $ALL build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
volumes="$(docker image inspect "$PROJECT/projection-builder" --format '{{json .Config.Volumes}}')"
check "the builder image declares no volume (topology.md 5.6): $volumes" test "$volumes" = "null"
volumes="$(docker image inspect "$PROJECT/first-builds" --format '{{json .Config.Volumes}}')"
check "the first-builds image declares no volume: $volumes" test "$volumes" = "null"
forms="$(docker run --rm --network none --entrypoint ls "$PROJECT/projection-builder" /app/generated/questions | tr '\n' ' ')"
check "case 40: the image holds the five test forms and no routing form ($forms)" \
  test "$forms" = "client.tests.json ops.tests.json research.tests.json risk.tests.json trading.tests.json "

step "0 DBS-03: health before and after the first start"
$C --progress quiet up -d --no-deps serving-db-eu >/dev/null 2>&1
if $C exec -T serving-db-eu pg_isready -h 127.0.0.1 -p 5432 -U postgres -d postgres >/dev/null 2>&1; then
  fail "DBS-03: not ready while the first start runs"
else ok "DBS-03: not ready while the first start runs"; fi
check "DBS-03: healthy after the first start" healthy serving-db-eu
shm="$(docker inspect --format '{{.HostConfig.ShmSize}}' "$($C ps -q serving-db-eu)")"
check "DBS-05: serving-db-eu has 256 MB of shared memory ($shm)" test "$shm" = "268435456"
check "DBS-05: the platform's serving-db-eu has shm_size 256m and max_connections 200" \
  sh -c "grep -A13 '^  serving-db-eu:' deploy/compose/cell-eu.yaml | grep -q 'shm_size: \"256m\"' && grep -A3 '^  serving-db-eu:' deploy/compose/cell-eu.yaml | grep -q 'max_connections=200'"

step "1 the platform's jobs and the services"
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in record-db-eu platform-db-eu audit-service-eu catalog-api-eu registry-api-eu session-service-eu \
               opa-eu embedding-eu; do
  check "$service is healthy" healthy "$service"
done
code="$(exit_code ingest-batch-eu)"
if [ "$code" = "0" ]; then ok "ingest-batch-eu ended with exit code 0"; else
  fail "ingest-batch-eu ended with exit code $code"; $C logs --no-log-prefix ingest-batch-eu | tail -n 20; fi
for n in 01 02 03 04 05 06 07 08 09 10; do check "neo4j-slot-$n-eu is healthy (idle)" healthy "neo4j-slot-$n-eu"; done

step "2 the serving server after its first start (DBS-01, 04, 05)"
check "DBS first start" tests first_start

step "3 L2: builds made the way the builder makes them"
check "the L2 suite" tests l2

step "4 DBS-02: serving-db restarted"
$C restart serving-db-eu >/dev/null 2>&1
check "serving-db-eu is healthy again" healthy serving-db-eu
first="$($C logs --no-log-prefix serving-db-eu 2>/dev/null | grep -c 'first start (serving): 01_roles')"
check "the first-start scripts ran once ($first)" test "$first" = "1"
check "the builds are intact" tests restart_check

step "5 services start in any order"
$C stop registry-api-eu >/dev/null 2>&1
check "the audit stand-in refuses catalog-api" audit_mode unavailable catalog-api
$C restart catalog-api-eu >/dev/null 2>&1
check "catalog-api-eu is healthy (its release not recorded: /v1/ answers 503)" healthy catalog-api-eu
$C --progress quiet --profile builder up -d --no-deps projection-builder-eu >/dev/null 2>&1
check "projection-builder-eu is healthy while registry-api is stopped" healthy projection-builder-eu
sleep 8
check "the builder waits for the registry" sh -c "printf '%s\n' \"\$1\" | grep -q '\"event\": \"registry_waiting\"'" _ "$(builder_log)"
$C --progress quiet up -d --no-deps registry-api-eu >/dev/null 2>&1
check "registry-api-eu is healthy" healthy registry-api-eu

step "6 first-builds-eu and the slice check"
$C --progress quiet --profile first up -d --no-deps first-builds-eu >/dev/null 2>&1
sleep 25
check "the builder waited for catalog-api (503 until its release is recorded)" \
  sh -c "printf '%s\n' \"\$1\" | grep '\"event\": \"waiting\"' | grep -q 'catalog'" _ "$(builder_log)"
check "the audit stand-in serves catalog-api again" audit_mode ok
code="$(exit_code first-builds-eu 1200)"
check "first-builds-eu ended with exit code 0 ($code)" test "$code" = "0"
$C $ALL logs --no-log-prefix first-builds-eu 2>/dev/null | grep -v '^{' | sed 's/^/     | /'
check "the L3 suite: slice check, BLD-15, BLD-18/19 (branch 27), DBS-17/18 (L4 in tests/wall/check.sh part 4; non-strict xfail here)" tests l3
out="$($C $ALL exec -T projection-builder-eu python - < services/projection-builder/checks/slice_check.py 2>&1)"; code=$?
printf '%s\n' "$out" | sed 's/^/     | /'
check "checks/slice_check.py, the slice check of the running stack, exits 0 ($code)" test "$code" -eq 0
check "the builder log holds no password, no chunk text and no expected value" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -e 'throw-away' -e 'WALLMARK' -e '710001.11' -e 'holds Cobalt'" _ "$(builder_log)"

step "7 BLD-17 and case 22: rebuild a live scope"
check "rebuild" tests rebuild

step "8 BLD-16: a publish test fails"
$C --profile builder stop projection-builder-eu >/dev/null 2>&1
$C --progress quiet --profile wrongtest up -d --no-deps projection-builder-wrongtest-eu >/dev/null 2>&1
check "the wrong-test builder is healthy" healthy projection-builder-wrongtest-eu
check "BLD-16" tests wrongtest
check "the wrong-test builder logged the failed test id, not its values" \
  sh -c "printf '%s\n' \"\$1\" | grep '\"event\": \"publish_test_failed\"' | grep -q 'risk-slice' && ! printf '%s\n' \"\$1\" | grep -q '9.99'" \
  _ "$(builder_log projection-builder-wrongtest-eu)"
$C --profile wrongtest stop projection-builder-wrongtest-eu >/dev/null 2>&1
$C --progress quiet --profile builder start projection-builder-eu >/dev/null 2>&1
check "projection-builder-eu is healthy again" healthy projection-builder-eu

step "9 BLD-23: the builder killed in the middle of a build"
check "the embedding stand-in answers slowly" embedding_mode slow
before="$(cli status | head -n 1)"
cli rebuild --projection risk --scope eu-m001 | sed 's/^/     | /'
n=0; step_now=""
while [ "$n" -lt 60 ]; do
  step_now="$(cli status | head -n 1)"
  case "$step_now" in *'"step": "embed"'*) break;; esac
  n=$((n + 1)); sleep 1
done
check "the build is in step embed ($step_now)" sh -c "case '$step_now' in *embed*) exit 0;; *) exit 1;; esac"
$C --profile builder kill -s SIGKILL projection-builder-eu >/dev/null 2>&1
check "the embedding stand-in answers normally" embedding_mode ok
$C --progress quiet --profile builder up -d --no-deps projection-builder-eu >/dev/null 2>&1
check "projection-builder-eu is healthy after the restart" healthy projection-builder-eu
n=0
while [ "$n" -lt 240 ]; do
  case "$(cli status | head -n 1)" in *'"step": "idle"'*) break;; esac
  n=$((n + 1)); sleep 1
done
check "the claim was resumed and its half-made schema dropped" \
  sh -c "printf '%s\n' \"\$1\" | grep '\"event\": \"build_resumed\"' | grep -q '\"dropped\": true'" _ "$(builder_log)"
check "BLD-23: one build live, nothing half made, nothing claimed" tests resumed
echo "     | before: $before"

step "10 case 25: reconcile"
orphan="b_$(printf '0%.0s' $(seq 1 31))f"
stray="b_$(printf '0%.0s' $(seq 1 31))e"
$C exec -T projection-builder-eu python -c "
import os, psycopg
c = psycopg.connect(host='serving-db-eu', dbname='serving', user='builder', password=os.environ['IFP_PW_BUILDER'], autocommit=True)
c.execute('CREATE SCHEMA $orphan')
open('/run/ifp/build-creds/$stray.json', 'w').write('{}')
" >/dev/null 2>&1
out="$(cli reconcile 2>/dev/null)"
check "an unknown schema is dropped ($out)" sh -c "printf '%s' \"\$1\" | grep -q '$orphan'" _ "$out"
check "a stray credential file is removed" sh -c "printf '%s' \"\$1\" | grep -q '$stray'" _ "$out"

step "11 the command line"
out="$(cli status 2>&1)"; code=$?
check "python -m app.cli status: exit 0, the step and ten slot lines" \
  sh -c "[ $code -eq 0 ] && [ \"\$(printf '%s\n' \"\$1\" | grep -c '^slot-')\" = 10 ]" _ "$out"
printf '%s\n' "$out" | sed 's/^/     | /'

step "12 BLD-05: a row behind two walls"
$C --profile builder stop projection-builder-eu >/dev/null 2>&1
check "BLD-05" tests twowall

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "projection-builder L2/L3: all steps ok"; exit 0; fi
echo "projection-builder L2/L3: $failures step(s) FAIL"
exit 1
