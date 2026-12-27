#!/bin/sh
# L2 of ifp/neo4j-slot: build the throw-away project ifp-t42, run the tests, read the slot's
# memory figure (ONT-17) and its logs (the log test, supervisor half), stop it (exit code 0),
# then remove everything again, volumes included. Usage, from the repository root:
#   sh deploy/images/neo4j-slot/l2/run.sh
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /sys/... in the docker exec argument
file=deploy/images/neo4j-slot/l2/compose.l2.yaml
compose() { docker compose -p ifp-t42 -f "$file" --profile test "$@"; }
compose build || exit 1
compose run --rm test
code=$?
# ONT-87: the builder's own S1n to S8n (projection-builder's code) against the slot, after the tests.
compose run --rm builder-publish || code=1
slot="$(compose ps -q neo4j-slot-03-eu)"
# ONT-17: the slot stayed under its 2,048 MiB limit and was never killed.
peak="$(docker exec "$slot" cat /sys/fs/cgroup/memory.peak 2>/dev/null)"
oom="$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$slot")"
echo "ONT-17: neo4j-slot-03-eu memory.peak=${peak:-unknown} bytes, limit 2147483648; OOMKilled and restarts: $oom"
if [ -z "$peak" ] || [ "$peak" -ge 2147483648 ] || [ "$oom" != "false 0" ]; then
  echo "ONT-17: FAILED"; code=1
else
  echo "ONT-17: passed"
fi
# ONT-89 (after ONT-17: a restart starts a new memory count): a restart of the container keeps
# the build. Build A loaded as generation 8, export/ deleted as the builder does after step 7, the
# slot restarted: ready again with the same build and answers, resumed from its data volume with no
# import (one slot_resumed line, no new import_finished line); then freed (generation 9).
ont89() { compose run --rm --entrypoint python test /opt/ifp/l2/ont89.py "$1"; }
if ont89 load; then
  imports="$(docker logs "$slot" 2>&1 | grep -c '"import_finished"')"
  docker restart -t 40 "$slot" >/dev/null
  if ont89 check; then
    after="$(docker logs "$slot" 2>&1 | grep -c '"import_finished"')"
    resumed="$(docker logs "$slot" 2>&1 | grep -c '"slot_resumed"')"
    echo "ONT-89: import_finished lines before the restart $imports, after $after; slot_resumed lines $resumed"
    if [ "$after" = "$imports" ] && [ "$resumed" = "1" ]; then echo "ONT-89: passed"; else echo "ONT-89: FAILED"; code=1; fi
  else
    echo "ONT-89: FAILED"; code=1
  fi
  ont89 free || code=1
else
  echo "ONT-89: FAILED"; code=1
fi
# ONT-45 (after ONT-17 and ONT-89: a restart starts a new memory count): the former slot audience within one
# token lifetime of the supervisor's start, then refused. The restart starts the supervisor again
# (its window opens again); the slot is idle.
docker restart -t 40 "$slot" >/dev/null
compose run --rm --entrypoint python test /opt/ifp/l2/ont45.py || code=1
# ONT-40, supervisor half: the container log holds no deny marker, no password, no parameter.
if docker logs "$slot" 2>&1 | grep -E -q 'ENT-RESTRICTED-L2-MARKER|l2-neo4j-password|DETACH DELETE'; then
  echo "ONT-40 (container log): FAILED"; code=1
else
  echo "ONT-40 (container log): passed"
fi
# ONT-42: the freed slot runs no Java.
java="$(docker exec "$slot" sh -c 'for f in /proc/[0-9]*/cmdline; do head -c 300 "$f" 2>/dev/null | tr "\000" "\n" | head -n 1; done' | grep -c '/java$')"
echo "ONT-42: Java processes in the freed slot: ${java:-unknown}"
[ "$java" = "0" ] || code=1
# Stop: on SIGTERM the supervisor stops Neo4j first and ends with exit code 0.
docker stop -t 40 "$slot" >/dev/null
stopped="$(docker inspect --format '{{.State.ExitCode}}' "$slot")"
echo "Stop: neo4j-slot-03-eu exit code $stopped"
[ "$stopped" = "0" ] || code=1
compose down --volumes --remove-orphans
echo "L2 result: $( [ $code -eq 0 ] && echo passed || echo FAILED )"
exit $code
