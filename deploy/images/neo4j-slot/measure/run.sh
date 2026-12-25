#!/bin/sh
# The measuring run of branch 40 (TESTPLAN.md). Only the throw-away Compose project ifp-t40 is
# touched; every step removes it with its volumes first, one thing is measured at a time.
#
#   sh run.sh slot N            one slot run: load at build_row_cap, FastRP, every algorithm
#   sh run.sh steward N         one steward run: the demo record, no GDS, free-form queries
#   sh run.sh facts             the facts on a loaded slot (after "slot")
#   sh run.sh timeout           fact 6: a slot whose read-only server has db.transaction.timeout=5s
#   sh run.sh determinism N     fact 5: the same load measured twice, and its import's node ids
#   sh run.sh idle              an idle spare's memory
#   sh run.sh cpu               fact 10: CPU sets
#   sh run.sh all               slot 1..3, facts, steward 1..3, idle, cpu, then summarise
#   sh run.sh down              remove the project and its volumes
#
# Settings (environment): NEO4J_HEAP, NEO4J_PAGECACHE, SLOT_MEM (the container limit), and
# MEASURE_OUT (the folder for the results; default: a folder under the system's temp folder).
set -eu
cd "$(dirname "$0")"
export MSYS_NO_PATHCONV=1
C="docker compose -f compose.measure.yaml"
OUT=${MEASURE_OUT:-${TMPDIR:-/tmp}/ifp-t40-results}
mkdir -p "$OUT"
# The extra procedures of the measuring only (projection memory, the tier list); the image check
# (Dockerfile target test) runs the settings unchanged.
export MEASURE_PROCS=${MEASURE_PROCS-gds.graph.list,gds.list,gds.version}
export NEO4J_HEAP=${NEO4J_HEAP:-1g} NEO4J_PAGECACHE=${NEO4J_PAGECACHE:-512m} SLOT_MEM=${SLOT_MEM:-3g}
TAG=${RUN_TAG:-}

collect() {  # name: copy the status files of the slot container to $OUT/<name>-*
  for f in load.json algorithms.json steward.json facts.json timeout.json determinism.json memory.samples times import.out; do
    $C exec -T slot sh -c "cat /slot/status/$f 2>/dev/null" > "$OUT/$1-$f" || true
    [ -s "$OUT/$1-$f" ] || rm -f "$OUT/$1-$f"
  done
  $C exec -T slot sh -c 'echo "memory.peak $(cat /sys/fs/cgroup/memory.peak)"; echo "memory.max $(cat /sys/fs/cgroup/memory.max)";
    grep -E "^(anon|file|kernel|sock|shmem) " /sys/fs/cgroup/memory.stat; grep oom /sys/fs/cgroup/memory.events;
    du -sk /slot/data/databases/neo4j /slot/data/transactions/neo4j /slot/logs /slot/import;
    for p in /proc/[0-9]*; do c=$(tr "\0" " " < $p/cmdline 2>/dev/null | cut -c1-60); case "$c" in *java*) echo "rss ${p#/proc/} $(grep VmRSS $p/status) $(tr "\0" " " < $p/cmdline | grep -o -e CommunityEntryPoint -e "Dapp.name=neo4j" -e AdminTool | head -1)";; esac; done;
    srv=; for p in /proc/[0-9]*; do case "$(head -c 21 $p/cmdline 2>/dev/null)" in /opt/java/openjdk/bin*) grep -q CommunityEntryPoint $p/cmdline && srv=${p#/proc/};; esac; done;
    [ -n "$srv" ] && jcmd "$srv" VM.native_memory summary 2>/dev/null | grep -E "^(Total|-)|committed=" | grep -v "^ *[(]" | head -30' > "$OUT/$1-cgroup.txt" || true
  echo "collected $1 into $OUT"
}

fresh() {  # kind
  export SLOT_KIND=$1
  $C down -v --remove-orphans >/dev/null 2>&1 || true
  $C up -d slot
  $C run --rm --no-deps runner gen --kind "$1"
}

case "${1:-all}" in
  build)
    $C build ;;
  slot)
    fresh slot
    $C run --rm --no-deps runner load --kind slot
    $C run --rm --no-deps runner algorithms --run "${2:-1}"
    collect "slot${TAG}-${2:-1}" ;;
  facts)
    $C run --rm --no-deps runner facts
    $C exec -T slot sh -c 'echo "== files holding a marker (logs, data, transaction logs):";
      grep -rl -e T40MARK /slot/logs /slot/data 2>/dev/null || echo none;
      echo "== log files:"; ls -la /slot/logs;
      echo "== query.log lines: $(wc -l < /slot/logs/query.log)";
      echo "== debug.log lines naming a failed query (text of the query):";
      grep -n -e "1 / 0" -e "MATCH (n:Issuer" -e "yens.stream" /slot/logs/debug.log | cut -c1-300 || echo none;
      echo "== debug.log lines of the last minutes with ERROR or WARN:";
      grep -n -e " ERROR " -e " WARN " /slot/logs/debug.log | tail -15 | cut -c1-300' > "$OUT/facts-logs.txt"
    collect "facts" ;;
  timeout)
    export EXTRA_CONF_RO="db.transaction.timeout=5s"
    fresh slot
    $C run --rm --no-deps runner load --kind slot
    $C run --rm --no-deps runner timeout
    $C exec -T slot sh -c 'echo "== files holding the marker:"; grep -rl -e T40MARK /slot/logs /slot/data 2>/dev/null || echo none;
      echo "== debug.log about the ended transaction:"; grep -n -i -e "terminat" -e "timeout" -e "timed out" /slot/logs/debug.log | tail -8 | cut -c1-400' > "$OUT/timeout-logs.txt"
    collect timeout ;;
  determinism)
    fresh slot
    $C run --rm --no-deps runner load --kind slot
    $C run --rm --no-deps runner determinism
    collect "determinism${TAG}-${2:-1}" ;;
  steward)
    fresh steward
    $C run --rm --no-deps runner load --kind steward
    $C run --rm --no-deps runner steward
    collect "steward${TAG}-${2:-1}" ;;
  idle)
    $C down -v --remove-orphans >/dev/null 2>&1 || true
    $C --profile idle up -d idle
    sleep 30
    { docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' ifp-t40-idle-1
      $C exec -T idle sh -c 'echo "memory.current $(cat /sys/fs/cgroup/memory.current)"; echo "memory.peak $(cat /sys/fs/cgroup/memory.peak)";
        grep -E "^(anon|file|kernel) " /sys/fs/cgroup/memory.stat; ps -o pid,rss,args 2>/dev/null || ls /proc | grep -c "^[0-9]"'
    } > "$OUT/idle.txt" 2>&1
    $C --profile idle down -v ;;
  cpu)
    $C down -v --remove-orphans >/dev/null 2>&1 || true
    n=$(docker info --format '{{.NCPU}}')
    { echo "== Docker reports $n CPUs"
      echo "== a CPU set the host does not have (0-63):"
      PROBE_CPUSET=0-63 $C --profile probe run --rm cpuset-probe 2>&1 | tail -3 || true
      echo "== a CPU set the host has (0-3):"
      PROBE_CPUSET=0-3 $C --profile probe run --rm cpuset-probe 2>&1 | tail -3 || true
      echo "== inside a container with no CPU set, uid 10001, every capability dropped: taskset to all CPUs but 0-3"
      $C --profile idle up -d idle >/dev/null 2>&1
      $C exec -T idle sh -c 'last=$(($(nproc --all) - 1)); echo "nproc --all: $(nproc --all)";
        taskset -c "4-$last" sh -c "grep Cpus_allowed_list /proc/self/status; java -XshowSettings:system -version 2>&1 | grep -i -e cpu -e processors"' 2>&1
      echo "== the same, asking for CPUs 0-3 only (what local-llm would hold):"
      $C exec -T idle sh -c 'taskset -c 0-3 sh -c "grep Cpus_allowed_list /proc/self/status"' 2>&1
      $C --profile idle down -v >/dev/null 2>&1
    } > "$OUT/cpu.txt" 2>&1 ;;
  down)
    $C --profile idle --profile probe --profile run down -v --remove-orphans ;;
  all)
    $C build
    for i in 1 2 3; do sh "$0" slot "$i"; done
    sh "$0" facts
    sh "$0" timeout
    for i in 1 2 3; do sh "$0" steward "$i"; done
    sh "$0" idle
    sh "$0" cpu
    sh "$0" down
    python summarise.py "$OUT" || python3 summarise.py "$OUT" ;;
  *)
    sed -n '2,16p' "$0"; exit 2 ;;
esac
