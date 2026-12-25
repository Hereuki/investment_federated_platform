#!/bin/sh
# L2 of the Cypher templates of branches 49 to 52, in the throw-away project ifp-t49:
#   sh tests/parity/l2/l2.sh [contract ...]          (from the repository root; default: all five)
#
# Starts one Neo4j instance (memory limit, no published port), builds and runs the runner,
# which loads each build of the generated demo data and runs every .cypher against
# tests/parity/expected/<contract>.yaml. Always ends with `down -v` and removes the runner image.
set -u
PROJECT=ifp-t49
FILE=tests/parity/l2/compose.yaml
COMPOSE="docker compose -p $PROJECT -f $FILE"

cleanup() {
  $COMPOSE down -v --remove-orphans >/dev/null 2>&1
  docker image rm ifp-t49/parity-l2:test >/dev/null 2>&1
}
trap cleanup EXIT INT TERM

$COMPOSE build runner || exit 1
$COMPOSE up -d --wait neo4j || { $COMPOSE logs neo4j | tail -40; exit 1; }
$COMPOSE run --rm runner "$@"
status=$?
echo "parity L2 exit status: $status"
exit $status
