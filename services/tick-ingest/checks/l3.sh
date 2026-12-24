#!/usr/bin/env bash
# The L3 cases of the stream (branch 30) on a RUNNING platform, cell EU: the tick replay into the
# real broker with the real consumer, record-db and live-db.
#
#   docker compose up --build -d                  (the one command; wait for the welcome banner)
#   sh services/tick-ingest/checks/l3.sh
#   COMPOSE="docker compose -p ifp-main" sh services/tick-ingest/checks/l3.sh
#
# Steps:
#   1  tick-replay-eu, tick-ingest-eu, live-db-eu, kafka-eu healthy; /readyz of both ready
#   2  tick-replay-eu stopped (its last report is logged); tick-ingest-eu catches up
#   3  one replay "as fast as possible" (RATE=500, LIMIT=600, the awkward cases on) in a one-off
#      container of the tick-replay image; tick-ingest-eu catches up again
#   4  TRP-07: the windows of tick-ingest over exactly those offsets read what the replay sent;
#      rejected = the planted bad tick, the unknown instrument and the malformed message;
#      duplicate = the repeated tick
#   5  TIN-13: every series of the run is complete in ts.tick (100 ticks each, in event-time order
#      by seq; only the planted bad tick is missing, the late tick is there besides), and the
#      latest values are the run's last ticks
#   6  tick-replay-eu started again; ticks flow (the committed offset grows)
#
# One line "ok" or "FAIL" per check; exit code 0 only when no line says FAIL. It changes nothing
# but ticks: 604 extra messages in the topic, their rows in ts.tick and the quarantine.
# Written in branch 30; not run yet (the owner's decision: L3 runs at integration).
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
# start_again <service>: start the stopped container with docker start. "docker compose start"
# refuses every service of this project ("no such service: image-<name>", Compose v5): each one
# depends on its image builder, which has scale 0.
start_again() { docker start "$($COMPOSE ps -a -q "$1" | head -n 1)" >/dev/null 2>&1; }
here="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$here/stream_check.py"
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
health() { docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$($COMPOSE ps -q "$1" | head -n 1)" 2>/dev/null; }
# /readyz with bash /dev/tcp: no Python started inside a 64 MiB container
ready() { $COMPOSE exec -T "$1" bash -c "exec 3<>/dev/tcp/127.0.0.1/8000 && printf 'GET /readyz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n' >&3 && read -r _ code _ <&3 && echo \$code" 2>/dev/null | tr -d '\r'; }
# One-off containers of the tick-ingest image (its networks and settings, its own memory), so no
# Kafka client is started inside the running tick-ingest-eu (128 MiB).
oneoff() { $COMPOSE run --rm --no-deps -T tick-ingest-eu "$@"; }
offsets() { oneoff python - offsets < "$SCRIPT" | tr -d '\r' | tail -n 1; }
caught_up() {  # wait until the committed offset reaches the end (up to 180 s); prints the end
  local n=0 c e
  while [ "$n" -lt 90 ]; do
    read -r c e <<<"$(offsets)"
    if [ -n "${e:-}" ] && [ "$c" = "$e" ]; then echo "$e"; return 0; fi
    n=$((n + 1)); sleep 2
  done
  echo "${c:-?}/${e:-?}"; return 1
}
rec() { $COMPOSE exec -T record-db-eu psql -U postgres -d record -Atc "$1" | tr -d '\r'; }
livedb() { $COMPOSE exec -T live-db-eu psql -U postgres -d live -Atc "$1" | tr -d '\r'; }

step "1 the stream containers"
for service in kafka-eu tick-replay-eu tick-ingest-eu live-db-eu; do
  check "$service is healthy" test "$(health "$service")" = "healthy"
done
check "tick-replay-eu /readyz 200" test "$(ready tick-replay-eu)" = "200"
check "tick-ingest-eu /readyz 200" test "$(ready tick-ingest-eu)" = "200"

step "2 the platform's replay stopped; the consumer catches up"
$COMPOSE stop tick-replay-eu >/dev/null 2>&1
report="$($COMPOSE logs --no-log-prefix tick-replay-eu 2>/dev/null | grep '"tick_replay.report"' | grep '"final": true' | tail -n 1)"
check "the replay wrote its last report at the stop: $(printf '%s' "$report" | cut -c1-160)" test -n "$report"
start="$(caught_up)"; check "tick-ingest-eu caught up (end offset $start)" test "${start#*/}" = "$start"

step "3 one replay as fast as possible, the awkward cases on"
run="$($COMPOSE run --rm --no-deps -T -e RATE=500 -e LIMIT=600 -e AWKWARD=true tick-replay-eu python - replay < "$SCRIPT" | tr -d '\r' | tail -n 1)"
echo "     | $run"
sent="$(printf '%s' "$run" | sed -n 's/.*"sent": \([0-9]*\).*/\1/p')"
start_ms="$(printf '%s' "$run" | sed -n 's/.*"start_ms": \([0-9]*\).*/\1/p')"
check "the replay sent 604 messages (600 ticks and 4 awkward ones): $sent" test "$sent" = "604"
end="$(caught_up)"; check "tick-ingest-eu caught up again (end offset $end)" test "${end#*/}" = "$end"

step "4 TRP-07: what the consumer read is what the replay sent"
sums="$($COMPOSE logs --no-log-prefix tick-ingest-eu 2>/dev/null | grep '"event": "tick.window"' | oneoff python -c "
import json, sys
start, end = int(sys.argv[1]), int(sys.argv[2])
read = stored = dup = rej = 0
for line in sys.stdin:
    d = json.loads(line)['detail']
    if d['first_offset'] >= start and d['last_offset'] < end:
        read += d['read']; stored += d['stored']; dup += d['duplicate']; rej += d['rejected']
print(read, stored, dup, rej)" "$start" "$end" 2>/dev/null)"
read -r n_read n_stored n_dup n_rej <<<"$sums"
check "TRP-07 the windows over the run's offsets read $n_read of $sent sent" test "${n_read:-x}" = "$sent"
check "TRP-07 rejected $n_rej (the planted bad tick, the unknown instrument, the malformed message)" test "${n_rej:-x}" = "3"
check "TRP-07 duplicate $n_dup (the repeated tick), stored $n_stored" test "${n_dup:-x}" = "1" -a "${n_stored:-x}" = "600"

step "5 TIN-13: event-time order, complete history, the last ticks as latest values"
for series in TICK-INS-GL-0001 TICK-INS-GL-0002 TICK-INS-GL-0003 TICK-INS-GL-0004 TICK-INS-GL-0005 MARK-PRT-EU-M001; do
  expected=100; [ "$series" = "TICK-INS-GL-0002" ] && expected=99   # its 9th tick is the 50th overall: value -1
  got="$(rec "SELECT count(*) FROM ts.tick WHERE series_id = '$series' AND seq BETWEEN $((start_ms + 1)) AND $((start_ms + 100)) AND ts >= to_timestamp($start_ms / 1000.0) - interval '1 second'")"
  check "TIN-13 $series: $got of $expected ticks of the run in ts.tick" test "$got" = "$expected"
  ordered="$(rec "SELECT bool_and(ok) FROM (SELECT ts >= lag(ts, 1, ts) OVER (ORDER BY seq) AS ok FROM ts.tick WHERE series_id = '$series' AND seq BETWEEN $((start_ms + 1)) AND $((start_ms + 100)) AND ts >= to_timestamp($start_ms / 1000.0) - interval '1 second') x")"
  check "TIN-13 $series: event time never goes back with seq ($ordered)" test "$ordered" = "t"
  last="$(livedb "SELECT seq FROM live.latest_value WHERE series_id = '$series'")"
  check "TIN-13 $series: the latest value is the run's last tick ($last)" test "$last" = "$((start_ms + 100))"
done
bad_rows="$(rec "SELECT count(*) FROM quarantine.rejected_record WHERE payload->>'value' = '-1' AND (payload->>'seq')::bigint = $((start_ms + 9))")"
check "the planted bad tick is quarantined ($bad_rows)" test "$bad_rows" = "1"

step "6 the platform's replay again"
start_again tick-replay-eu
sleep 20
read -r c e <<<"$(offsets)"
check "ticks flow again (end offset $e > $end, committed $c)" test "${e:-0}" -gt "$end"

echo
if [ "$failures" -eq 0 ]; then echo "stream L3: all checks ok"; exit 0; fi
echo "stream L3: $failures check(s) FAIL"
exit 1
