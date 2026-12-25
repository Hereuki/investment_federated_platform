#!/usr/bin/env bash
# The refusals of WEB-15 that need a part of the platform old, missing or stopped (branch 37;
# no_model_permitted since branch 39). For each case this script causes the condition, runs that one case of the browser suite
# with WEB15_CAUSED=<case>, and puts the platform back. Run it from the repository root on a
# platform NOBODY ELSE USES (it stops services for a minute each), with the same IFP_LOCAL_ROUTE
# (and no ANTHROPIC_API_KEY) the platform was started with:
#
#   sh tests/e2e/checks/web15_refusals.sh
#   COMPOSE="docker compose -p ifp-main" sh tests/e2e/checks/web15_refusals.sh
#   CASES="feed_not_running not_recorded" sh tests/e2e/checks/web15_refusals.sh
#   CASES=no_model_permitted sh tests/e2e/checks/web15_refusals.sh
#
#   view_too_stale      projection-builder-eu stopped (no refresh); as the database superuser in
#                       platform-db-eu, published_at of the live Risk build of eu-m001 moved back
#                       8 days (the Risk contract allows 168 hours) with the guard trigger of
#                       reg.build disabled for that statement; afterwards written back, the guard
#                       enabled, the builder started again
#   feed_not_running    live-db-eu stopped; tom.trader asks the latest price; started again
#   not_recorded        ask-service-eu taken off the network eu-control (its only way to
#                       audit-service-eu) once the gateway's run is opened (its log says
#                       run_opened), while the model writes: the answer cannot be filed and is
#                       never shown (fix A3); connected again afterwards with its aliases and
#                       address. (Stopping audit-service itself does not show it: the gateway's
#                       run fails first, audit_unavailable, by design.)
#
#   no_model_permitted  (branch 39) local-llm-eu stopped: llm-gateway-eu's health check of the local
#                       model notices it (log line local_route_unavailable, within
#                       LOCAL_HEALTH_INTERVAL_SECONDS) and reports the local route unavailable,
#                       so no permitted model is available (api/llm-gateway.md 5.3); rob.risk
#                       asks and is refused; local-llm-eu started again, healthy, and the gateway
#                       reports the route available again by itself (local_route_available).
#                       Needs the platform started with the real local model (IFP_LOCAL_ROUTE
#                       unset: llama); with the stub route the local route is always available
#                       and the case cannot be caused (one FAIL line says so).
#
# Every service it stops is started again with docker start ("docker compose start" refuses the
# services of this project, Compose v5) and waited for until healthy. One line "ok" or "FAIL" per
# check; exit code 0 only when every case passed and everything is back.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
cd "$root" || exit 1
CASES="${CASES:-view_too_stale feed_not_running not_recorded no_model_permitted}"
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
cid() { $COMPOSE ps -a -q "$1" | head -n 1; }
health() { docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$(cid "$1")" 2>/dev/null; }
wait_healthy() { for _ in $(seq 1 90); do [ "$(health "$1")" = healthy ] && return 0; sleep 2; done; return 1; }
stop() { $COMPOSE stop "$1" >/dev/null 2>&1; }
start() { docker start "$(cid "$1")" >/dev/null 2>&1; check "$1 started again and healthy" wait_healthy "$1"; }
suite() {   # suite <case>: that one case of the browser suite, with the case named as caused
  $COMPOSE --profile test run --rm -T -e "WEB15_CAUSED=$1" e2e -k "stopped_part and $1" 2>&1 | tr -d '\r' > "$TMP/$1"
  local rc=${PIPESTATUS[0]}
  grep -E "passed|failed|skipped|error|assert" "$TMP/$1" | tail -n 4 | sed 's/^/      | /'
  check "WEB-15 $1: the browser shows the refusal (suite exit $rc)" sh -c "[ $rc = 0 ] && grep -q '1 passed' '$TMP/$1'"
}
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

for case in $CASES; do
  echo; echo "== WEB-15 $case"
  case "$case" in
    view_too_stale)
      pw="$($COMPOSE exec -T platform-db-eu printenv POSTGRES_PASSWORD | tr -d '\r')"
      sql() { $COMPOSE exec -T -e "PGPASSWORD=$pw" platform-db-eu psql -h 127.0.0.1 -U postgres -d registry -v ON_ERROR_STOP=1 -Atc "$1" | tr -d '\r'; }
      line="$(sql "SELECT build_id || ' ' || to_char(published_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"') FROM reg.build WHERE projection = 'risk' AND wall_scope = 'eu-m001' AND status = 'live' AND time_mode = 'latest' ORDER BY live_at DESC LIMIT 1")"
      build="${line%% *}"; published="${line#* }"
      [ -n "$build" ] || { bad "no live Risk build of eu-m001"; continue; }
      stop projection-builder-eu
      sql "BEGIN; ALTER TABLE reg.build DISABLE TRIGGER build_guard; UPDATE reg.build SET published_at = published_at - interval '8 days' WHERE build_id = '$build'; ALTER TABLE reg.build ENABLE TRIGGER build_guard; COMMIT;" >/dev/null
      ok "the refresh stopped; build $build now reads as published $(sql "SELECT published_at FROM reg.build WHERE build_id = '$build'")"
      suite view_too_stale
      sql "BEGIN; ALTER TABLE reg.build DISABLE TRIGGER build_guard; UPDATE reg.build SET published_at = '$published' WHERE build_id = '$build'; ALTER TABLE reg.build ENABLE TRIGGER build_guard; COMMIT;" >/dev/null
      back="$(sql "SELECT to_char(published_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"') FROM reg.build WHERE build_id = '$build'")"
      check "published_at written back ($back) and the guard enabled" sh -c \
        "[ '$back' = '$published' ] && [ '$(sql "SELECT tgenabled FROM pg_trigger WHERE tgname = 'build_guard'")' = O ]"
      start projection-builder-eu ;;
    feed_not_running)
      stop live-db-eu
      suite feed_not_running
      start live-db-eu ;;
    not_recorded)
      ask="$(cid ask-service-eu)"; gateway="$(cid llm-gateway-eu)"; since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
      net="$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$ask" | tr ' ' '\n' | grep -- '_eu-control$')"
      ip="$(docker inspect -f "{{(index .NetworkSettings.Networks \"$net\").IPAddress}}" "$ask")"
      name="$(docker inspect -f '{{.Name}}' "$ask" | sed 's|^/||')"
      ( for _ in $(seq 1 1500); do
          if docker logs --since "$since" "$gateway" 2>&1 | grep -q '"event": "run_opened"'; then
            sleep "${NOT_RECORDED_DELAY:-1}"; docker network disconnect "$net" "$ask" >/dev/null 2>&1; exit 0
          fi
          sleep 0.2
        done ) &
      watcher=$!
      suite not_recorded
      wait "$watcher"
      docker network connect --alias ask-service-eu --alias "$name" --ip "$ip" "$net" "$ask" >/dev/null 2>&1
      check "ask-service-eu is on $net again ($ip)" sh -c \
        "docker inspect -f '{{range \$k, \$v := .NetworkSettings.Networks}}{{\$k}} {{end}}' '$ask' | grep -q -- '$net'"
      check "ask-service-eu reaches audit-service-eu again (/readyz)" sh -c \
        "$COMPOSE exec -T ask-service-eu python -c \"import httpx,sys; sys.exit(0 if httpx.get('http://127.0.0.1:8000/readyz', timeout=10).status_code == 200 else 1)\"" ;;
    no_model_permitted)
      route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
      if [ "$route" != llama ]; then
        bad "WEB-15 no_model_permitted needs LOCAL_ROUTE=llama (llm-gateway-eu runs ${route:-?}: the stub route is always available)"
        continue
      fi
      gateway="$(cid llm-gateway-eu)"; since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
      stop local-llm-eu
      noticed=no
      for _ in $(seq 1 30); do
        if docker logs --since "$since" "$gateway" 2>&1 | grep -q '"event": "local_route_unavailable"'; then noticed=yes; break; fi
        sleep 1
      done
      check "llm-gateway-eu noticed the stopped local model by its health check (local_route_unavailable)" test "$noticed" = yes
      suite no_model_permitted
      since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
      start local-llm-eu
      back=no
      for _ in $(seq 1 60); do
        if docker logs --since "$since" "$gateway" 2>&1 | grep -q '"event": "local_route_available"'; then back=yes; break; fi
        sleep 2
      done
      check "llm-gateway-eu reports the local route available again by itself (local_route_available)" test "$back" = yes ;;
    *) bad "unknown case $case" ;;
  esac
done

echo
if [ "$failures" -eq 0 ]; then echo "WEB-15 refusals caused on the platform: all ok"; exit 0; fi
echo "WEB-15 refusals caused on the platform: $failures FAIL"
exit 1
