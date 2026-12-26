#!/usr/bin/env bash
# The L4 cases of branch 30 (ticks, live-db, latest_value) on a RUNNING platform, cell EU. Run from
# the repository root after the one command (with the stub model) and the welcome banner:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d
#   sh services/tick-ingest/checks/stack_check.sh
#   COMPOSE="docker compose -p ifp-main" sh services/tick-ingest/checks/stack_check.sh
#
# EU-only scope: the US stream containers keep their definitions and are not checked here.
#
# Steps:
#   1  networks: TRP-08 (tick-replay reaches no database and not the internet), TIN-11 and
#      stream.md case 19 (tick-ingest reaches no serving-db and no Ontop slot), DBL-12 (the
#      builder, a slot, the portal, an agent and systems-query reach no live-db), DBL-13 (the
#      live network holds live-db, tick-ingest and query-api only)
#   2  live-db as live_reader (stream.md case 17 on the platform, ATR-06 in the store): no wall
#      setting no row; {} the public series; {M-EU-001} the mark too; {M-EU-002} not the mark of
#      M-EU-001
#   3  latest_value as the Trading agent (agent-trading-m001-eu's key and network) in a session
#      of tom.trader that ask-service opens: QRY-16, TIN-12 and the cross-service case of
#      stream.md 8 (a live fact between 43.38 and 53.02, at most 60 seconds old), ATR-06, QRY-17;
#      a session with a fixed time pair: QRY-16 refused, live_needs_latest
#   4  agent turns through ask-service as tom.trader: ATR-04, ATR-05; the routing entry
#      trading-q3 answered (ATR-03 for the live entry: AGENTS=trading of the agents' stack check)
#   5  DBL-14: live-db-eu stopped: a template operation answered, latest_value refused
#      live_db_unavailable; started again, tick-ingest writes the latest values again
#   6  ATR-07: tick-replay-eu stopped for 70 seconds: the old value carries its time and is not
#      fresh (or a refusal with a reason), never a silent stale price; started again
#   7  ATR-08: series_at as the Trading agent for the week of the newest close of EOD-INS-GL-0001
#      equals the record (ts.series_value) at the build's cut-off (the newest row known by its
#      known_at for each point); ticks of TICK-INS-GL-0001 received after the cut-off are in the
#      record and absent from the build. TIN-15: no tick value in the logs of tick-ingest-eu and
#      tick-replay-eu; memory of tick-ingest-eu, tick-replay-eu, live-db-eu within their limits
#
#   ONLY_ATR05_BUILD=1   (branch 37) only the turn of ATR-05 with "Build one": the latest-price
#      question for an earlier date with build_if_missing, on the default route (the real local
#      model). It uses one of tom.trader's requested builds (3 a day) and the cell's one live
#      requested build, so it is not part of the steps above
#
# One line "ok", "xfail" or "FAIL" per check; exit code 0 only when no line says FAIL.
# Written in branch 30; run at integration (phase D) and in branch 37.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
# start_again <service>: start the stopped container with docker start. "docker compose start"
# refuses every service of this project ("no such service: image-<name>", Compose v5): each one
# depends on its image builder, which has scale 0.
start_again() { docker start "$($COMPOSE ps -a -q "$1" | head -n 1)" >/dev/null 2>&1; }
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
SCRIPT="$here/stream_check.py"
AGENTS_SCRIPT="$root/agents/_runtime/checks/teams/stack_check.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
health() { docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$($COMPOSE ps -q "$1" | head -n 1)" 2>/dev/null; }
wait_healthy() { local n=0; while [ "$n" -lt 150 ]; do [ "$(health "$1")" = "healthy" ] && return 0; n=$((n + 1)); sleep 2; done; return 1; }
tally() { tee "$1"; }
rec() { $COMPOSE exec -T record-db-eu psql -U postgres -d record -Atc "$1" | tr -d '\r'; }
count_fail() { failures=$((failures + $(grep -c '^FAIL' "$1"))); }

# reach <container> <host> <port>: 0 when a TCP connection opens. bash /dev/tcp first: a Python
# started inside a 64 MiB container (tick-replay) could take the memory the service needs.
reach() {
  $COMPOSE exec -T "$1" timeout 5 bash -c "exec 3<>/dev/tcp/$2/$3" >/dev/null 2>&1 && return 0
  $COMPOSE exec -T "$1" bash -c "true" >/dev/null 2>&1 && return 1     # bash answered: no route
  $COMPOSE exec -T "$1" python -c "import socket,sys; socket.create_connection(('$2', $3), 3); sys.exit(0)" >/dev/null 2>&1
}
no_route() { local what="$1" from="$2" host="$3" port="$4"
  if reach "$from" "$host" "$port"; then bad "$what: $from reaches $host:$port"; else ok "$what: $from cannot reach $host:$port"; fi; }

if [ "${ONLY_ATR05_BUILD:-0}" = 1 ]; then
  { sed '/^if __name__ == "__main__":/,$d' "$AGENTS_SCRIPT"; cat "$SCRIPT"; } > "$TMP/turns.py"
  step "ATR-05 with Build one (route $($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE | tr -d '\r'))"
  $COMPOSE exec -T -e "CASES=ATR-05-BUILD" portal-eu python - turns < "$TMP/turns.py" | tr -d '\r' | tally "$TMP/build"
  count_fail "$TMP/build"
  echo
  if [ "$failures" -eq 0 ]; then echo "ATR-05 with Build one: no FAIL"; exit 0; fi
  echo "ATR-05 with Build one: $failures FAIL"; exit 1
fi

step "1 networks (TRP-08, TIN-11, case 19, DBL-12, DBL-13)"
check "tick-replay-eu reaches kafka-eu (the control case)" reach tick-replay-eu kafka-eu 9092
for target in "record-db-eu 5432" "live-db-eu 5432" "serving-db-eu 5432" "example.com 443"; do
  no_route "TRP-08" tick-replay-eu $target
done
check "tick-ingest-eu reaches record-db-eu (the control case)" reach tick-ingest-eu record-db-eu 5432
check "tick-ingest-eu reaches live-db-eu (the control case)" reach tick-ingest-eu live-db-eu 5432
no_route "TIN-11 case 19" tick-ingest-eu serving-db-eu 5432
# Every slot of both pools that the project runs (the Ontop pool shrinks and the Neo4j pool grows
# with each agent's switch, topology.md 9.2): read from the project, not listed here.
for slot in $($COMPOSE ps --services 2>/dev/null | tr -d '\r' | grep -E '^(ontop|neo4j)-slot-[0-9]{2}-eu$'); do
  no_route "TIN-11 case 19" tick-ingest-eu "$slot" 8000
done
for from in projection-builder-eu ontop-slot-01-eu portal-eu agent-trading-m001-eu agent-research-public-eu systems-query-eu; do
  if [ -n "$($COMPOSE ps -q "$from" 2>/dev/null)" ]; then
    no_route "DBL-12" "$from" live-db-eu 5432
  else
    echo "xfail DBL-12 $from is not running here (started on demand or in another profile)"
  fi
done
network="$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$($COMPOSE ps -q live-db-eu)" | tr ' ' '\n' | grep 'eu-live-db$' | head -n 1)"
members="$(for id in $(docker network inspect -f '{{range $id, $c := .Containers}}{{$id}} {{end}}' "$network" 2>/dev/null); do
  docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$id"; done | sort | tr '\n' ' ')"
check "DBL-13 the containers on $network: $members" test "$members" = "live-db-eu query-api-eu tick-ingest-eu "

step "2 live-db as live_reader (case 17, ATR-06 in the store)"
as_reader() { $COMPOSE exec -T live-db-eu psql -U postgres -d live -Atc "BEGIN; SET LOCAL ROLE live_reader; $1 SELECT string_agg(series_id, ' ' ORDER BY series_id) FROM live.latest_value; COMMIT;" | tr -d '\r' | grep -v -e '^BEGIN' -e '^SET' -e '^COMMIT' -e '^$'; }
none="$(as_reader "")"
check "no wall setting: no row ('$none')" test -z "$none"
public="$(as_reader "SET LOCAL ifp.walls = '{}';")"
check "walls {}: the five public series, not the mark ($public)" \
  test "$public" = "TICK-INS-GL-0001 TICK-INS-GL-0002 TICK-INS-GL-0003 TICK-INS-GL-0004 TICK-INS-GL-0005"
m001="$(as_reader "SET LOCAL ifp.walls = '{M-EU-001}';")"
check "walls {M-EU-001}: all six ($m001)" \
  test "$m001" = "MARK-PRT-EU-M001 TICK-INS-GL-0001 TICK-INS-GL-0002 TICK-INS-GL-0003 TICK-INS-GL-0004 TICK-INS-GL-0005"
m002="$(as_reader "SET LOCAL ifp.walls = '{M-EU-002}';")"
check "walls {M-EU-002}: not the mark of M-EU-001 ($m002)" sh -c "! printf '%s' '$m002' | grep -q MARK-PRT-EU-M001"

step "3 latest_value as the Trading agent (QRY-16, QRY-17, TIN-12, ATR-06)"
person="$($COMPOSE exec -T -e CHECK_USER=tom.trader portal-eu python - signin < "$AGENTS_SCRIPT" | tr -d '\r')"
session="$($COMPOSE exec -T -e "PERSON_TOKEN=$person" -e TIME=latest ask-service-eu python - session < "$SCRIPT" | tr -d '\r')"
sid="${session%% *}"; token="${session#* }"
if [ "${#token}" -gt 100 ]; then
  ok "a Trading session of tom.trader in eu-m001, latest ($sid)"
  $COMPOSE exec -T -e "SESSION_TOKEN=$token" -e EXPECT=normal agent-trading-m001-eu python - live < "$SCRIPT" | tr -d '\r' | tally "$TMP/live"
  count_fail "$TMP/live"
  $COMPOSE exec -T -e "SID=$sid" ask-service-eu python - close < "$SCRIPT" | tr -d '\r'
else
  bad "no Trading session: $(printf '%s' "$session" | cut -c1-200)"
fi
session="$($COMPOSE exec -T -e "PERSON_TOKEN=$person" -e TIME=fixed ask-service-eu python - session < "$SCRIPT" | tr -d '\r')"
sid="${session%% *}"; token="${session#* }"
if [ "${#token}" -gt 100 ]; then
  $COMPOSE exec -T -e "SESSION_TOKEN=$token" agent-trading-m001-eu python - fixed < "$SCRIPT" | tr -d '\r' | tally "$TMP/fixed"
  count_fail "$TMP/fixed"
  $COMPOSE exec -T -e "SID=$sid" ask-service-eu python - close < "$SCRIPT" | tr -d '\r'
else
  case "$session" in
    REFUSED*) echo "xfail QRY-16 (fixed half) on the stack: session-service refused a fixed time pair without a build ($session); the refusal itself is covered at L1 (services/query-api/tests/test_latest_value.py) - a build for an earlier date is branch 27" ;;
    *) bad "no fixed-time Trading session: $(printf '%s' "$session" | cut -c1-200)" ;;
  esac
fi

turns() {  # turns <cases>: the phase turns of stream_check.py, after the agents' check without its main
  { sed '/^if __name__ == "__main__":/,$d' "$AGENTS_SCRIPT"; cat "$SCRIPT"; } > "$TMP/turns.py"
  $COMPOSE exec -T -e "CASES=$1" portal-eu python - turns < "$TMP/turns.py" | tr -d '\r'
}

step "4 agent turns (ATR-04, ATR-05)"
turns "ATR-04,ATR-05" | tally "$TMP/turns"
count_fail "$TMP/turns"

step "5 DBL-14: live-db stopped"
$COMPOSE stop live-db-eu >/dev/null 2>&1
session="$($COMPOSE exec -T -e "PERSON_TOKEN=$person" -e TIME=latest ask-service-eu python - session < "$SCRIPT" | tr -d '\r')"
sid="${session%% *}"; token="${session#* }"
$COMPOSE exec -T -e "SESSION_TOKEN=$token" -e EXPECT=live_down agent-trading-m001-eu python - live < "$SCRIPT" | tr -d '\r' | tally "$TMP/down"
count_fail "$TMP/down"
$COMPOSE exec -T -e "SID=$sid" ask-service-eu python - close < "$SCRIPT" | tr -d '\r' >/dev/null
start_again live-db-eu
check "live-db-eu is healthy again" wait_healthy live-db-eu
sleep 15
fresh="$($COMPOSE exec -T live-db-eu psql -U postgres -d live -Atc "SELECT count(*) FROM live.latest_value WHERE updated_at > now() - interval '15 seconds'" | tr -d '\r')"
check "tick-ingest writes the latest values again ($fresh rows updated in the last 15 s)" test "${fresh:-0}" -gt 0

step "6 ATR-07: the feed stopped"
$COMPOSE stop tick-replay-eu >/dev/null 2>&1
sleep 70
turns "ATR-07" | tally "$TMP/stale"
count_fail "$TMP/stale"
start_again tick-replay-eu
check "tick-replay-eu is healthy again" wait_healthy tick-replay-eu

step "7 ATR-08, logs, memory"
session="$($COMPOSE exec -T -e "PERSON_TOKEN=$person" -e TIME=latest ask-service-eu python - session < "$SCRIPT" | tr -d '\r')"
sid="${session%% *}"; token="${session#* }"
if [ "${#token}" -gt 100 ]; then
  week="$($COMPOSE exec -T -e "SESSION_TOKEN=$token" agent-trading-m001-eu python - week < "$SCRIPT" | tr -d '\r' | tail -n 1)"
  $COMPOSE exec -T -e "SID=$sid" ask-service-eu python - close < "$SCRIPT" | tr -d '\r' >/dev/null
  case "$week" in
    "{"*)
      # the record at the build's cut-off: the newest row known by then for each point of the week
      known="$(printf '%s' "$week" | sed 's/.*"known_at": "\([^"]*\)".*/\1/')"
      wfrom="$(printf '%s' "$week" | sed 's/.*"from": "\([^"]*\)".*/\1/')"
      wto="$(printf '%s' "$week" | sed 's/.*"to": "\([^"]*\)".*/\1/')"
      as_of="$(printf '%s' "$week" | sed 's/.*"as_of": "\([^"]*\)".*/\1/')"
      record="$(rec "SELECT to_char(ts AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') || '|' || value FROM (
        SELECT DISTINCT ON (ts) ts, value FROM ts.series_value
        WHERE series_id = 'EOD-INS-GL-0001' AND known_at <= '$known'
          AND ts >= '$wfrom'::date AT TIME ZONE 'UTC' AND ts < ('$wto'::date + 1) AT TIME ZONE 'UTC'
          AND ts < ('$as_of'::date + 1) AT TIME ZONE 'UTC'
        ORDER BY ts, known_at DESC, recorded_at DESC) AS week ORDER BY ts DESC")"
      late="$(rec "SELECT count(*) FROM ts.tick WHERE series_id = 'TICK-INS-GL-0001' AND known_at > '$known'")"
      $COMPOSE exec -T -e "WEEK=$week" -e "RECORD=$record" -e "LATE=$late" ask-service-eu python - week_compare < "$SCRIPT" \
        | tr -d '\r' | tally "$TMP/week"
      count_fail "$TMP/week" ;;
    *) bad "ATR-08 series_at for a week: $(printf '%s' "$week" | cut -c1-200)" ;;
  esac
else
  bad "ATR-08 no Trading session: $(printf '%s' "$session" | cut -c1-200)"
fi
logs="$($COMPOSE logs --no-log-prefix tick-ingest-eu tick-replay-eu 2>/dev/null)"
check "TIN-15: no series, tick value or payload in the logs of tick-ingest-eu and tick-replay-eu" \
  sh -c "! printf '%s\n' \"\$1\" | grep -q -e 'TICK-INS-GL' -e 'MARK-PRT' -e '\"value\"' -e '7104[0-9][0-9]\\.'" _ "$logs"
for service in tick-ingest-eu tick-replay-eu live-db-eu kafka-eu; do
  id="$($COMPOSE ps -q "$service" | head -n 1)"
  check "$service was never killed for memory, never restarted ($(docker stats --no-stream --format '{{.MemUsage}}' "$id"))" \
    test "$(docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' "$id")" = "false 0"
done

echo
if [ "$failures" -eq 0 ]; then echo "branch 30 L4: no check FAIL"; exit 0; fi
echo "branch 30 L4: $failures check(s) FAIL"
exit 1
