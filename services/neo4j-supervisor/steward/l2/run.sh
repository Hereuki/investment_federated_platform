#!/usr/bin/env bash
# The steward route's L2 (branch 46) in the throw-away project ifp-t46. Builds the test image of
# steward mode and the runner, starts a record database, then one Neo4j steward instance at a
# time, runs the phases of tests/test_l2.py in order, searches the instance's files for the log
# marker, and removes the project with its volumes and the images it built.
#
#   sh services/neo4j-supervisor/steward/l2/run.sh          everything, then down -v
#   KEEP=1 sh services/neo4j-supervisor/steward/l2/run.sh   leave the project running
#   sh services/neo4j-supervisor/steward/l2/run.sh down     only remove the project and images
set -u
export MSYS_NO_PATHCONV=1
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../../.."
C="docker compose -p ifp-t46 -f services/neo4j-supervisor/steward/l2/compose.l2.yaml"
IMAGES="ifp-t46/neo4j-steward ifp-t46/steward-runner"
failures=0

down() {
  $C --profile run --profile ro --profile allwalls down --volumes --remove-orphans >/dev/null 2>&1
  for image in $IMAGES; do docker image rm "$image" >/dev/null 2>&1; done
  echo "removed the project ifp-t46"
}
if [ "${1:-}" = "down" ]; then down; exit 0; fi

phase() {   # phase <marker>
  echo; echo "== $1"
  if $C --progress quiet run --rm --no-deps -T runner python -m pytest -q -p no:cacheprovider -rxX -m "$1"; then
    echo "ok   $1"
  else
    echo "FAIL $1"; failures=$((failures + 1))
  fi
}

echo "== build"
docker build -q -f services/neo4j-supervisor/steward/l2/Dockerfile --target runtime -t ifp-t46/neo4j-steward . || exit 1
docker build -q -f services/neo4j-supervisor/steward/l2/runner.Dockerfile --target runner -t ifp-t46/steward-runner . || exit 1

$C up -d --wait record-db || { echo "FAIL record-db"; down; exit 1; }
$C --progress quiet run --rm --no-deps -T volinit || { echo "FAIL volinit"; down; exit 1; }
phase setup
phase loader

echo; echo "== steward_ro instance"
$C --profile ro up -d neo4j-steward-a
phase instance
echo; echo "== the log test: no marker in any file of the instance"
if $C --profile ro exec -T neo4j-steward-a sh -c "grep -rl 'LOGMARK-T46-Q1' /slot /tmp 2>/dev/null" | grep -q .; then
  echo "FAIL log test: the marker is in a file"; failures=$((failures + 1))
else
  echo "ok   log test"
fi
phase role
phase reload
$C --profile ro stop neo4j-steward-a >/dev/null 2>&1
$C --profile ro rm -f neo4j-steward-a >/dev/null 2>&1

echo; echo "== allwalls instance"
$C --profile allwalls up -d neo4j-steward-allwalls-a
phase allwalls
echo; echo "== memory at the end (one instance)"
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' | grep ifp-t46 || true

[ -n "${KEEP:-}" ] || down
echo
if [ "$failures" -eq 0 ]; then echo "L2: all ok"; else echo "L2: $failures FAIL"; fi
exit "$failures"
