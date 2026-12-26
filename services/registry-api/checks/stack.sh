#!/usr/bin/env bash
# The slice check of registry-api against a running stack.
#
#   services/registry-api/checks/stack.sh                 the full stack, cell eu
#   CELL=us services/registry-api/checks/stack.sh         the other cell
#
# It prints one line per check, "ok   ..." or "FAIL ...", and ends with exit code 0 only when
# every line is ok. It stops projection-builder-<cell> for the life of its test build and starts it
# again (see below); it starts and stops nothing else. What it does:
#
#   1. registry-api-<cell> is healthy; "python -m app.cli" prints the slots, builds and queue;
#   2. the image holds the generated files the service needs, and the service is ready;
#   3. with the key of query-api (inside query-api-<cell>) it queues a build, and with the key
#      of projection-builder (inside projection-builder-<cell>) it claims it (a build is
#      registered), takes a slot, reports the tests as passed, switches it live, reads it back
#      as live, resolves it as query-api, then expires it, releases the slot and retires it.
#
# The build is a requested build for a time pair in the year 2000. It takes no standing
# build's place and nothing is left live. If a step fails, what was made is taken back.
# The check needs an empty queue and a builder that is not claiming: it claims in the builder's
# name. If a request waits or is being built it stops before it changes anything. Otherwise it
# stops projection-builder-<cell> before it queues (the running builder claimed the test request
# first, in the same second, on three gates), runs the builder's half of stack_client.py in a
# one-off container of that service ("docker compose run": the builder's image, key and networks,
# not its loop), and starts the builder again at the end on every path (success, failure, Ctrl-C:
# a trap), waiting until it is healthy. The test build ends retired and its slot idle.
#
# Settings (environment):
#   CELL              eu (default) or us
#   COMPOSE           the compose command; default "docker compose" (the full stack, run from
#                     the repository root). The service's own test project:
#                     COMPOSE="docker compose -p b13-registry -f services/registry-api/compose.test.yaml"
#   REGISTRY_SERVICE  default registry-api-<cell>
#   BUILDER_SERVICE   default projection-builder-<cell>
#   QUERY_SERVICE     default query-api-<cell>
#   PROJECTION, WALL_SCOPE   what to build; default: the first projection and the first
#                     one-mandate scope the registry's policy data registers
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

CELL="${CELL:-eu}"
COMPOSE="${COMPOSE:-docker compose}"
REGISTRY_SERVICE="${REGISTRY_SERVICE:-registry-api-$CELL}"
BUILDER_SERVICE="${BUILDER_SERVICE:-projection-builder-$CELL}"
QUERY_SERVICE="${QUERY_SERVICE:-query-api-$CELL}"
URL="http://$REGISTRY_SERVICE:8000"
CLIENT="$here/stack_client.py"

failures=0
ok()   { echo "ok   $*"; }
fail() { echo "FAIL $*"; failures=$((failures + 1)); }
note() { echo "     $*"; }

# in <service> <python code...>: run Python inside a container of the stack.
in_registry() { $COMPOSE exec -T "$REGISTRY_SERVICE" "$@"; }
# client <service> <command> <args...>: run stack_client.py inside a container that holds a key.
client() {
  local service="$1"; shift
  $COMPOSE exec -T "$service" python - "$@" < "$CLIENT" 2>&1
}
# builder <command> <args...>: the same in a one-off container of the builder's service, while the
# builder itself is stopped (its key and networks; stack_client.py in place of its loop).
builder() {
  $COMPOSE run --rm --no-deps -T --entrypoint python "$BUILDER_SERVICE" - "$@" < "$CLIENT" 2>&1
}
builder_container=""
builder_stopped=0
# start_builder: start projection-builder-<cell> again and wait until it is healthy (or 180 s).
start_builder() {
  [ "$builder_stopped" -eq 1 ] || return 0
  builder_stopped=0
  docker start "$builder_container" >/dev/null 2>&1
  local state="" n=0
  while [ "$n" -lt 90 ]; do
    state="$(docker inspect -f '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$builder_container" 2>/dev/null)"
    case "$state" in running/healthy|running/none) break ;; esac
    n=$((n + 1)); sleep 2
  done
  case "$state" in
    running/healthy|running/none) ok "builder started again: $BUILDER_SERVICE is $state" ;;
    *) fail "builder started again: $BUILDER_SERVICE is $state after 180 s" ;;
  esac
}
trap 'start_builder' EXIT
trap 'start_builder; exit 130' INT TERM
# Print the ok/FAIL/note lines of a client run, count its FAIL lines, keep its RESULT lines.
results=""
printed=""
report() {
  local line
  while IFS= read -r line; do
    line="${line%$'\r'}"
    case "$line" in
      "ok   "*) echo "$line"; printed="$printed
$line" ;;
      "FAIL "*) echo "$line"; failures=$((failures + 1)); printed="$printed
$line" ;;
      "RESULT "*) results="$results${line#RESULT }"$'\n' ;;
      "note "*) note "${line#note }" ;;
      "") ;;
      *) note "$line" ;;
    esac
  done
}
value() { printf '%s' "$results" | sed -n "s/^$1=//p" | tail -n 1; }

# ---------------------------------------------------------------- 1. the container and its command line

container="$($COMPOSE ps -q "$REGISTRY_SERVICE" 2>/dev/null | head -n 1)"
if [ -z "$container" ]; then
  fail "$REGISTRY_SERVICE is running (no such container; is the stack up?)"
  echo "registry-api slice check: $failures FAIL"
  exit 1
fi
health="$(docker inspect --format '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container" 2>/dev/null)"
if [ "$health" = "running/healthy" ]; then
  ok "$REGISTRY_SERVICE is running and healthy"
else
  fail "$REGISTRY_SERVICE is running and healthy (it is $health)"
fi

slots_out="$(in_registry python -m app.cli slots 2>&1)"; slots_code=$?
# From branch 44 the table has a POOL column and lists both pools (drawing 07).
slot_rows="$(printf '%s\n' "$slots_out" | grep -c -E '^ontop +[0-9]+ +ontop-slot-[0-9]{2} ')"
graph_rows="$(printf '%s\n' "$slots_out" | grep -c -E '^neo4j +[0-9]+ +neo4j-slot-[0-9]{2} ')"
wanted="$(in_registry printenv REGISTRY_SLOT_COUNT 2>/dev/null | tr -d '\r')"
wanted="${wanted:-10}"
wanted_graph="$(in_registry printenv REGISTRY_GRAPH_SLOT_COUNT 2>/dev/null | tr -d '\r')"
wanted_graph="${wanted_graph:-0}"
if [ "$slots_code" -eq 0 ] && [ "$slot_rows" = "$wanted" ] && [ "$graph_rows" = "$wanted_graph" ]; then
  ok "python -m app.cli slots prints the $wanted Ontop slots and the $wanted_graph Neo4j slots"
else
  fail "python -m app.cli slots prints the $wanted Ontop and $wanted_graph Neo4j slots (exit code $slots_code, $slot_rows and $graph_rows rows)"
fi
printf '%s\n' "$slots_out" | sed 's/^/     /'

builds_out="$(in_registry python -m app.cli builds 2>&1)"; builds_code=$?
if [ "$builds_code" -eq 0 ] && printf '%s\n' "$builds_out" | head -n 1 | grep -q '^BUILD '; then
  ok "python -m app.cli builds prints the build table"
else
  fail "python -m app.cli builds prints the build table (exit code $builds_code)"
fi
queue_out="$(in_registry python -m app.cli queue 2>&1)"; queue_code=$?
if [ "$queue_code" -eq 0 ] && printf '%s\n' "$queue_out" | head -n 1 | grep -q '^REQUEST '; then
  ok "python -m app.cli queue prints the unfinished requests"
else
  fail "python -m app.cli queue prints the unfinished requests (exit code $queue_code)"
fi
waiting="$(printf '%s\n' "$queue_out" | grep -c '^req_')"

# ---------------------------------------------------------------- 2. the generated files, readiness

policy="$(in_registry python -c '
from app.policy import load_policy
from app.config import load_settings
policy = load_policy(load_settings().ifp_cell)
scopes = [s for s in policy.scope_ids() if not policy.scope(s).all_walls]
one_mandate = [s for s in scopes if len(policy.scope(s).walls) == 1] or scopes
print(len(policy.scope_ids()), len(policy.projections), (one_mandate or ["-"])[0], (sorted(policy.projections) or ["-"])[0])
' 2>&1 | tr -d '\r' | tail -n 1)"
set -- $policy
if [ "$#" -eq 4 ] && [ "$1" -gt 0 ] 2>/dev/null && [ "$2" -gt 0 ] 2>/dev/null; then
  ok "the image's policy data registers wall scopes and projections of cell $CELL ($1 scopes, $2 projections)"
  PROJECTION="${PROJECTION:-$4}"; WALL_SCOPE="${WALL_SCOPE:-$3}"
else
  fail "the image's policy data registers wall scopes and projections of cell $CELL (generated/policy/data.json is the placeholder or cannot be read: $policy)"
  PROJECTION="${PROJECTION:-risk}"; WALL_SCOPE="${WALL_SCOPE:-$CELL-m001}"
fi

if in_registry test -f /app/generated/release.json; then
  ok "the image holds /app/generated/release.json"
else
  fail "the image holds /app/generated/release.json (the compiler writes it; without it release.loaded is not written and no /v1/ route is served)"
fi

ready="$(in_registry python -c '
import json, urllib.request, urllib.error
try:
    answer = urllib.request.urlopen("http://127.0.0.1:8000/readyz", timeout=10)
    print(answer.status, json.dumps(json.load(answer)["checks"], sort_keys=True))
except urllib.error.HTTPError as error:
    print(error.code, json.dumps(json.load(error)["checks"], sort_keys=True))
' 2>&1 | tr -d '\r' | tail -n 1)"
case "$ready" in
  "200 "*) ok "registry-api is ready: the database answers and release.loaded is in the audit trail" ; is_ready=1 ;;
  *) fail "registry-api is ready: the database answers and release.loaded is in the audit trail (/readyz: $ready)" ; is_ready=0 ;;
esac

# ---------------------------------------------------------------- 3. the life of one build

STEPS="query-api queues a build
projection-builder claims the request: a build is registered
the build gets a slot and is under test
a publish without passed tests is refused
the tests are reported as passed and the build is switched live
the build is read back as live
query-api resolves the time pair to that build
the build is expired and listed as due for retire
its slot is released
the build is retired
the slot is idle again
python -m app.cli builds shows the build as retired"

# Every step of STEPS that has no line yet gets a FAIL line "not run".
not_run() {
  local step
  while IFS= read -r step; do
    case "$printed" in
      *"$step"*) ;;
      *) fail "$step (not run: $1)" ;;
    esac
  done <<EOF_STEPS
$STEPS
EOF_STEPS
}

skip=""
if [ "$is_ready" -ne 1 ]; then
  skip="registry-api is not ready"
elif [ "$waiting" -ne 0 ]; then
  skip="$waiting request(s) wait or are being built; this check claims in the builder's name and would take them"
else
  builder_container="$($COMPOSE ps -q "$BUILDER_SERVICE" 2>/dev/null | head -n 1)"
  if [ -n "$builder_container" ]; then
    builder_stopped=1
    $COMPOSE stop "$BUILDER_SERVICE" >/dev/null 2>&1
    stopped="$(docker inspect -f '{{.State.Status}}' "$builder_container" 2>/dev/null)"
    if [ "$stopped" = "exited" ]; then ok "builder stopped: $BUILDER_SERVICE is exited"
    else fail "builder stopped: $BUILDER_SERVICE is $stopped"; fi
  else
    note "$BUILDER_SERVICE is not running: nothing to stop"
  fi
  # The builder may have claimed a request between the look at the queue and its stop.
  waiting="$(in_registry python -m app.cli queue 2>&1 | grep -c '^req_')"
  [ "$waiting" -ne 0 ] && skip="$waiting request(s) wait or were being built when the builder stopped"
fi
if [ -n "$skip" ]; then
  not_run "$skip"
else
  person="stack-check-$(date +%s)-$$"
  report < <(client "$QUERY_SERVICE" queue "$URL" "$PROJECTION" "$WALL_SCOPE" "$person")
  request_id="$(value request_id)"
  if [ -n "$request_id" ]; then
    report < <(builder build "$URL" "$request_id")
    build_id="$(value build_id)"
    if [ -n "$build_id" ] && [ "$(value live)" = "yes" ]; then
      report < <(client "$QUERY_SERVICE" resolve "$URL" "$PROJECTION" "$WALL_SCOPE" "$build_id")
      report < <(builder retire "$URL" "$build_id")
      shown="$(in_registry python -m app.cli builds --status retired 2>&1 | grep -c "^$build_id ")"
      if [ "$shown" = "1" ]; then
        ok "python -m app.cli builds shows the build as retired"
      else
        fail "python -m app.cli builds shows the build as retired"
      fi
      printed="$printed
python -m app.cli builds shows the build as retired"
    fi
    if [ "$(value retired)" != "yes" ]; then
      note "taking back what this check made"
      report < <(builder cleanup "$URL" "$request_id")
    fi
  fi
  not_run "an earlier step failed"
fi
start_builder

echo
if [ "$failures" -eq 0 ]; then
  echo "registry-api slice check: all checks ok"
  exit 0
fi
echo "registry-api slice check: $failures FAIL"
exit 1
