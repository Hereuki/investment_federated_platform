#!/bin/sh
# The parity harness of the Research agent on a real slot (branches 47 and 48), L2 in the
# throw-away project ifp-t47. agents/research/TESTPLAN.md, cases RNP-*.
#
#   sh tests/parity/research/run_l2.sh <builds folder>
#
# <builds folder>: the output of export.py --out (the four Research builds of the demo data as
# slot files). For each build: the load sequence's steps 1 to 4 (import with one thread, start,
# constraints, FastRP), then neo4j_check.py check, once with the stand-in generator's Cypher and
# once with the compiler's own output (generated/templates/research). eu-public is loaded twice and the two runs'
# answers compared (two loads of one build give the same answers). The project is removed with
# its volume at the end, also on failure.
set -eu
cd "$(dirname "$0")"
export MSYS_NO_PATHCONV=1
BUILDS=${1:?the folder export.py wrote}
C="docker compose -f compose.l2.yaml"
trap '$C --profile run down -v --remove-orphans >/dev/null 2>&1 || true' EXIT
$C --profile run down -v --remove-orphans >/dev/null 2>&1 || true
$C --profile run build
$C up -d slot
SLOT=$($C ps -q slot)
$C exec -T slot sh -c 'mkdir -p /slot/conf /slot/import /slot/logs /slot/results /tmp/neo4j-run &&
  cp /opt/ifp/neo4j-slot/neo4j.conf /slot/conf/neo4j.conf &&
  printf "server.memory.heap.initial_size=768m\nserver.memory.heap.max_size=768m\nserver.memory.pagecache.size=64m\n" >> /slot/conf/neo4j.conf'
status=0
load() {  # build
  $C exec -T slot sh -c 'neo4j stop >/dev/null 2>&1 || true; rm -rf /slot/import/*'
  docker cp "$BUILDS/$1/." "$SLOT:/slot/import/"
  $C exec -T slot sh -c 'HEAP_SIZE=512m neo4j-admin database import full neo4j --overwrite-destination=true --id-type=string \
      --array-delimiter=";" --ignore-empty-strings=true --threads=1 --max-off-heap-memory=256m \
      --report-file=/slot/logs/import.report \
      $(tr "\n" " " < /slot/import/import.args) > /slot/logs/import.out 2>&1 || { cat /slot/logs/import.out; exit 1; }
    neo4j-admin dbms set-initial-password t47-throw-away-password >/dev/null 2>&1 || true
    neo4j start >/dev/null'
  $C run --rm --no-deps runner load --build "$1"
}
for b in eu-public eu-rl01 us-public us-rl01; do
  load "$b"
  for src in standin compiled; do
    $C run --rm --no-deps runner check --build "$b" --run 1 --source $src || status=1
  done
done
load eu-public
for src in standin compiled; do
  $C run --rm --no-deps runner check --build eu-public --run 2 --source $src || status=1
  $C run --rm --no-deps runner same --build eu-public --source $src || status=1
done
echo "== logs: no deny-list id in any log file of the slot (query log and parameter logging off)"
$C exec -T slot sh -c 'grep -rl "ISS-GL-0003" /slot/logs/*.log 2>/dev/null && exit 1 || echo "none"' || status=1
[ $status = 0 ] && echo "RESULT: parity holds" || echo "RESULT: FAILED"
exit $status
