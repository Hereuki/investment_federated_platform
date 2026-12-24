#!/bin/sh
# L2 of ifp/ontop: build the throw-away project, run the tests, read the slot's memory figure
# (ONT-17), then remove everything again. Usage, from the repository root:
#   sh deploy/images/ontop/l2/run.sh
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /sys/... in the docker exec argument
project="${L2_PROJECT:-ifp-t14}"
file=deploy/images/ontop/compose.test.yaml
compose() { docker compose -p "$project" -f "$file" --profile test "$@"; }
compose build || exit 1
compose run --rm test
code=$?
# ONT-17: the slot that answered the 50 queries stayed under its 1 GiB limit and was never killed.
slot="$(compose ps -q ontop-slot-03-eu)"
peak="$(docker exec "$slot" cat /sys/fs/cgroup/memory.peak 2>/dev/null)"
oom="$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$slot")"
echo "ONT-17: ontop-slot-03-eu memory.peak=${peak:-unknown} bytes, limit 1073741824; OOMKilled and restarts: $oom"
if [ -z "$peak" ] || [ "$peak" -ge 1073741824 ] || [ "$oom" != "false 0" ]; then
  echo "ONT-17: FAILED"; code=1
else
  echo "ONT-17: passed"
fi
# Stop (to-do 4.5 of branch 14): the slot still serves build A with its Java child; on SIGTERM
# the supervisor stops the child first and ends with exit code 0.
docker stop -t 30 "$slot" >/dev/null
stopped="$(docker inspect --format '{{.State.ExitCode}}' "$slot")"
echo "Stop: ontop-slot-03-eu exit code $stopped"
[ "$stopped" = "0" ] || code=1
compose down --volumes --remove-orphans
exit $code
