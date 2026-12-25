#!/bin/sh
# The process half of the load sequence of drawing 07 (slot supervisor, steps 1 to 7), for the
# measuring run only; branch 41 onwards the supervisor does this. The Cypher half (indexes,
# FastRP, the :Build check) is run by the measuring runner, which shares this container's
# network (Neo4j listens on 127.0.0.1 only) and the slot volume. They hand over by files in
# /slot/status. A memory sampler reads the container's cgroup every 0.5 s all along.
#
#   1 neo4j-admin database import full (CSV sorted by id)   2 start writable on loopback
#   3 indexes and constraints (runner)   4 gds.fastRP.write (runner; slots only)
#   5 stop, set server.databases.read_only, start again   6 check :Build (runner)   7 ready
#
# Settings (environment): NEO4J_PASSWORD; NEO4J_HEAP (initial = max), NEO4J_PAGECACHE;
# IMPORT_HEAP, IMPORT_OFF_HEAP, IMPORT_THREADS (the import JVM; threads 1 by default, fact 5); SLOT_KIND slot | steward (steward: no GDS);
# MEASURE_PROCS (extra procedures allowed for the measuring only, comma separated; empty = the
# image's settings unchanged); EXTRA_CONF (more lines for the configuration, separated by "|");
# EXTRA_CONF_RO (the same, added at step 5 only: for the read-only server).
set -eu

S=/slot
ST=$S/status
mkdir -p "$ST" "$S/conf" "$S/logs" /tmp/neo4j-run
rm -f "$ST"/*
now() { date +%s.%N; }
stamp() { echo "$1=$(now)" >> "$ST/times"; }
phase() { echo "$1" > "$ST/phase"; }

# ---- the memory sampler: cgroup v2 memory.current, anon and file, the phase, every 0.5 s
(
  while :; do
    read -r cur < /sys/fs/cgroup/memory.current
    anon=0; file=0
    while read -r k v; do
      case "$k" in anon) anon=$v;; file) file=$v;; esac
    done < /sys/fs/cgroup/memory.stat
    read -r ph < "$ST/phase" 2>/dev/null || ph=none
    echo "$(date +%s.%N) $ph $cur $anon $file" >> "$ST/memory.samples"
    sleep 0.5
  done
) &

phase start
# ---- the configuration: the image's file, then memory, then the measuring-only lines
cp /opt/ifp/neo4j-slot/neo4j.conf "$S/conf/neo4j.conf"
if [ -n "${MEASURE_PROCS:-}" ]; then
  sed -i "s/^\(dbms.security.procedures.allowlist=.*\)$/\1,$MEASURE_PROCS/; s/^\(dbms.security.procedures.unrestricted=.*\)$/\1,$MEASURE_PROCS/" "$S/conf/neo4j.conf"
fi
if [ "${SLOT_KIND:-slot}" = steward ]; then
  mkdir -p /tmp/no-plugins
  sed -i 's#^server.directories.plugins=.*#server.directories.plugins=/tmp/no-plugins#' "$S/conf/neo4j.conf"
fi
# setconf "key=value|key=value": a key already in the file is replaced (strict validation refuses
# a setting written twice), except server.jvm.additional, which may repeat.
setconf() {
  echo "$1" | tr '|' '\n' | while IFS= read -r line; do
    [ -n "$line" ] || continue
    key=${line%%=*}
    [ "$key" = server.jvm.additional ] || sed -i "/^$(echo "$key" | sed 's/\./\\./g')=/d" "$S/conf/neo4j.conf"
    echo "$line" >> "$S/conf/neo4j.conf"
  done
}
setconf "server.memory.heap.initial_size=${NEO4J_HEAP:-1g}|server.memory.heap.max_size=${NEO4J_HEAP:-1g}|server.memory.pagecache.size=${NEO4J_PAGECACHE:-512m}"
setconf "${EXTRA_CONF:-}"
export NEO4J_CONF="$S/conf"

# How the server JVM is started. console: "neo4j console", Neo4j's own launcher, which keeps a
# second, small JVM (the boot loader) running beside the server. direct: the server's command line
# as "neo4j console --dry-run" prints it, run without the boot loader (LAUNCH=direct).
launch() {
  if [ "${LAUNCH:-console}" = direct ]; then
    cmd=$(neo4j console --dry-run 2>/dev/null | head -n 1)
    set -f
    # shellcheck disable=SC2086
    $cmd > "$1" 2>&1 &
    NEO=$!
    set +f
  else
    neo4j console > "$1" 2>&1 &
    NEO=$!
  fi
}

# ---- step 1: import (its own JVM), then the password
until [ -f "$S/import/import.args" ]; do sleep 0.5; done
args=$(tr '\n' ' ' < "$S/import/import.args")
phase import
stamp import_begin
# shellcheck disable=SC2086
# The database name comes first: --nodes and --relationships take one or more files each, so a
# name after them is read as one more file (fact 9). One import thread: with more, two imports of
# the same sorted files give other internal node ids, and FastRP and the communities differ (fact 5).
HEAP_SIZE=${IMPORT_HEAP:-512m} neo4j-admin database import full neo4j --overwrite-destination=true --id-type=string \
  --array-delimiter=';' --ignore-empty-strings=true --threads="${IMPORT_THREADS:-1}" \
  --max-off-heap-memory="${IMPORT_OFF_HEAP:-256m}" --report-file="$ST/import.report" $args > "$ST/import.out" 2>&1 \
  || { phase failed; cat "$ST/import.out"; exit 1; }
stamp import_end
neo4j-admin dbms set-initial-password "$NEO4J_PASSWORD" > /dev/null

# ---- step 2: start writable on the loopback address
phase start1
stamp start1_launch
launch "$ST/console1.out"
echo "$NEO" > "$ST/neo4j.pid"
touch "$ST/started1"

# ---- steps 3 and 4 are the runner's; it writes "loaded" when done
until [ -f "$ST/loaded" ]; do
  kill -0 "$NEO" 2>/dev/null || { phase failed; cat "$ST/console1.out"; exit 1; }
  sleep 0.2
done

# ---- step 5: stop, read-only, start again (Community has no dynamic way; fact 3)
phase stop
stamp stop_begin
kill -TERM "$NEO"; wait "$NEO" || true
stamp stop_end
setconf "server.databases.read_only=neo4j|${EXTRA_CONF_RO:-}"
phase start2
stamp start2_launch
launch "$ST/console2.out"
echo "$NEO" > "$ST/neo4j.pid"
touch "$ST/started2"

# ---- steps 6 and 7: the runner checks :Build and measures; Neo4j keeps running until stopped
trap 'kill -TERM "$NEO" 2>/dev/null; wait "$NEO"; exit 0' TERM INT
wait "$NEO" || { phase failed; tail -20 "$ST/console2.out"; exit 1; }
