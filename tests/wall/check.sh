#!/usr/bin/env bash
# The whole barrier suite of branch 35 on the running platform. Needs Docker and a POSIX shell
# (Linux, macOS, Git Bash, WSL); everything else runs in containers of the image ifp/wall-tests.
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d        (then wait for the welcome text)
#   sh tests/wall/check.sh                                     project "ifp"
#   PROJECT=ifp-main sh tests/wall/check.sh                    another project name
#   sh tests/wall/check.sh --hostile                           also the hostile agent's run (it STOPS
#                                                              agent-client-m001-eu for its duration)
#   WALL_PARTS="2 3" sh tests/wall/check.sh                    only some parts (default: all)
#   WALL_JOB_BY_DOCKER_RUN=1 sh tests/wall/check.sh            part 1 with plain docker commands, for a
#                                                              checkout whose Compose files differ
#
# Parts (one line "ok", "FAIL", "xfail" or "XPASS" per check; tests/wall/TESTPLAN.md lists them):
#   1 job       docker compose --profile test run --rm wall-tests-<cell>, both cells: the unregistered
#               caller on <cell>-control and <cell>-front (W1-W4)
#   2 networks  from inside every container of the project (its own network view; a twin on the same
#               networks for a job that has ended): names and addresses of every service it shares no
#               network with, the internet, its peers; N0, CPS-24, CPS-25, CPS-26 and every named
#               "no route" case of design 14 and the test plans
#   3 refusals  callees that refuse what a route lets through: slot and steward supervisors (ONT-19),
#               llm-egress (LLM-30), the portal's key at session-service (PRT-17), the front door's
#               paths and Keycloak's admin console (EDG-08, KCK-12), another identity's key at the
#               systems door (S4); the published ports (design 14 "browser -> anything but the doors")
#               and the host's other addresses (EDG-07)
#   4 builds    DBS-17 and DBS-18 in each cell's serving-db, with each build's own reader
#   5 stores    every table of every database searched for the planted markers (read-only)
#   6 logs      every container's log searched for the markers and the test questions
#   7 hostile   (--hostile only) ART-30 to ART-45 and the agent-runtime contract cases 12 to 19
#
# The script changes nothing in the platform, except with --hostile (see part 7). It mounts no
# folder and the Docker socket nowhere. Exit code 0 when every counted check holds.
set -u
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/../.." || exit 1
PROJECT="${PROJECT:-ifp}"
COMPOSE="${COMPOSE:-docker compose -p $PROJECT}"
IMAGE="${WALL_IMAGE:-ifp/wall-tests}"
HOSTILE=0
[ "${1:-}" = "--hostile" ] && HOSTILE=1
OUT="$(mktemp -d)"
ALL="$OUT/all.txt"
: > "$ALL"
started=$(date +%s)

say() { printf '%s\n' "$*" | tee -a "$ALL"; }
title() { printf '\n== %s\n' "$1"; }
# Run a probe container in the network view of a running container.
in_view() { # container [docker run options...] -- args
  local target=$1; shift
  local opts=()
  while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do opts+=("$1"); shift; done
  shift
  docker run --rm -i --network "container:$target" --read-only --tmpfs /tmp --user 10001:10001 --cap-drop ALL \
    --security-opt no-new-privileges:true "${opts[@]}" "$IMAGE" python -m app "$@"
}
key() { # identity cell -> mount options for that identity's own key and the public keys, read-only
  printf -- '--mount type=volume,src=%s_%s-keys,dst=/run/ifp/keys/own,ro,volume-subpath=private/%s ' "$PROJECT" "$2" "$1"
  printf -- '--mount type=volume,src=%s_%s-keys,dst=/run/ifp/keys/public,ro,volume-subpath=public' "$PROJECT" "$2"
}
container() { # service -> the container of the project
  docker ps -aq --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=$1" | head -n 1
}

if [ -z "$(container edge)" ]; then
  echo "FAIL  no container of project $PROJECT is running: start the platform first"; exit 1
fi
route="$(docker exec "$(container llm-gateway-eu)" printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
say "      | project $PROJECT, llm-gateway-eu LOCAL_ROUTE=${route:-?}, image $IMAGE, parts ${WALL_PARTS:-1 2 3 4 5 6 7}"
want() { case " ${WALL_PARTS:-1 2 3 4 5 6 7} " in *" $1 "*) return 0 ;; esac; return 1; }
ids=$(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT")

# ------------------------------------------------------------------------------------------
if want 1; then
title "1 the job wall-tests-<cell> (unregistered caller on control and front)"
for cell in eu us; do
  if [ "${WALL_JOB_BY_DOCKER_RUN:-0}" = "1" ]; then
    # The same container as the Compose job, made with plain docker commands (used when the
    # Compose files of this checkout differ from the ones the platform was started with).
    name="wall-tests-$cell-$$"
    # shellcheck disable=SC2046
    docker create --name "$name" --network "${PROJECT}_$cell-control" --read-only --tmpfs /tmp --user 10001:10001 \
      --cap-drop ALL --security-opt no-new-privileges:true -e IFP_SERVICE=wall-tests -e IFP_CELL=$cell \
      -e IFP_REGION="$(printf '%s' $cell | tr a-z A-Z)" $(key wall-tests $cell) "$IMAGE" >/dev/null
    docker network connect "${PROJECT}_$cell-front" "$name"
    docker start -a "$name" 2>&1 | tr -d '\r' | tee -a "$ALL"
    docker rm "$name" >/dev/null
  else
    IFP_LOCAL_ROUTE="${IFP_LOCAL_ROUTE:-stub}" $COMPOSE --profile test run --rm --quiet-pull wall-tests-$cell 2>&1 \
      | tr -d '\r' | grep -E '^(ok|FAIL|xfail|XPASS|wall-tests-|Traceback|cannot start|Error|      [|])' | tee -a "$ALL"
  fi
  grep -q "^wall-tests-$cell: " "$ALL" || say "FAIL  the job wall-tests-$cell ran to no summary line (see the output above)"
done

fi
# ------------------------------------------------------------------------------------------
if want 2; then
title "2 the networks, from inside every container"
# shellcheck disable=SC2086
ids=$(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT")
docker inspect --format '{"name":{{json .Name}},"labels":{{json .Config.Labels}},"networks":{{json .NetworkSettings.Networks}},"running":{{json .State.Running}}}' $ids \
  2>/dev/null > "$OUT/inventory.jsonl"
docker run --rm -i --network none "$IMAGE" python -m app plan "$PROJECT" < "$OUT/inventory.jsonl" > "$OUT/plan.txt"
: > "$OUT/probes.jsonl"
probe_one() { # container how networks plan
  local c=$1 how=$2 nets=$3 plan=$4 twin first rest
  if [ "$how" = "netns" ]; then
    printf '%s' "$plan" | in_view "$c" -- probe
  else
    twin="wall-twin-$$-$RANDOM"
    first=${nets%%,*}; rest=${nets#"$first"}; rest=${rest#,}
    docker create -i --name "$twin" --network "$first" --read-only --tmpfs /tmp --user 10001:10001 --cap-drop ALL \
      --security-opt no-new-privileges:true "$IMAGE" python -m app probe >/dev/null
    for n in $(printf '%s' "$rest" | tr ',' ' '); do docker network connect "$n" "$twin"; done
    printf '%s' "$plan" | docker start -a -i "$twin"
    docker rm "$twin" >/dev/null
  fi
}
count=0
while read -r c how nets plan; do
  probe_one "$c" "$how" "$nets" "$plan" > "$OUT/probe-$c.jsonl" 2>"$OUT/probe-$c.err" &
  count=$((count + 1))
  [ $((count % 8)) -eq 0 ] && wait
done < "$OUT/plan.txt"
wait
cat "$OUT"/probe-*.jsonl > "$OUT/probes.jsonl"
for e in "$OUT"/probe-*.err; do [ -s "$e" ] && say "      | probe error $(basename "$e" .err): $(head -c 300 "$e" | tr '\n' ' ')"; done
say "      | $count containers probed ($(grep -c ' twin ' "$OUT/plan.txt") of them through a twin)"
docker run --rm -i --network none "$IMAGE" python -m app judge < "$OUT/probes.jsonl" | tr -d '\r' | tee -a "$ALL"

fi
# ------------------------------------------------------------------------------------------
if want 3; then
title "3 refusals by the callee, the doors, the host"
for cell in eu us; do
  # The Ontop pool of the cell (until branch 54) is registry-api's REGISTRY_SLOT_COUNT: it shrinks
  # with each agent's switch (topology.md 9.2), so the slots are read, not listed here.
  ontop_slots="$(docker exec "$(container registry-api-$cell)" printenv REGISTRY_SLOT_COUNT 2>/dev/null | tr -d '\r')"
  # shellcheck disable=SC2046
  in_view "$(container query-api-$cell)" $(key query-api $cell) -e IFP_SERVICE=query-api -e IFP_CELL=$cell \
    -e ONTOP_SLOT_COUNT="${ontop_slots:-10}" -- http ont 2>&1 | tr -d '\r' | tee -a "$ALL"
  steward_engine="$(docker exec "$(container steward-query-$cell)" printenv STEWARD_ENGINE 2>/dev/null | tr -d '\r')"
  # shellcheck disable=SC2046
  in_view "$(container steward-query-$cell)" $(key steward-query $cell) -e IFP_SERVICE=steward-query -e IFP_CELL=$cell \
    -e STEWARD_ENGINE="${steward_engine:-ontop}" -- http ont-steward 2>&1 | tr -d '\r' | tee -a "$ALL"
  in_view "$(container ontop-slot-02-$cell)" -e IFP_CELL=$cell -- http slot 2>&1 | tr -d '\r' | tee -a "$ALL"
  in_view "$(container llm-gateway-$cell)" -e IFP_CELL=$cell -- http egress 2>&1 | tr -d '\r' | tee -a "$ALL"
  # shellcheck disable=SC2046
  in_view "$(container ask-service-$cell)" $(key portal $cell) -e IFP_SERVICE=portal -e IFP_CELL=$cell -- http portal 2>&1 | tr -d '\r' | tee -a "$ALL"
  secret="$(docker exec "$(container sample-system-$cell)" printenv SYSTEM_CLIENT_SECRET 2>/dev/null | tr -d '\r')"
  # shellcheck disable=SC2046
  in_view "$(container api-door-$cell)" $(key wall-tests $cell) -e IFP_SERVICE=wall-tests -e IFP_CELL=$cell \
    -e "SYSTEM_CLIENT_SECRET=$secret" -- http systems 2>&1 | tr -d '\r' | tee -a "$ALL"
done
in_view "$(container edge)" -- http door 2>&1 | tr -d '\r' | tee -a "$ALL"

# The browser reaches the doors only: exactly five ports are published, each on 127.0.0.1.
expected="127.0.0.1:8080 127.0.0.1:8081 127.0.0.1:8082 127.0.0.1:8090 127.0.0.1:8091"
for wait in 0 20 40 60; do
  # A door that another run is recreating (the browser suite rebuilds edge) has no ports for a moment:
  # read again a few times, and say so, before judging.
  sleep "$wait"
  running=$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT")
  # shellcheck disable=SC2086
  published=$(docker inspect --format '{{range $port, $binds := .NetworkSettings.Ports}}{{range $binds}}{{.HostIp}}:{{.HostPort}}{{"\n"}}{{end}}{{end}}' $running \
    | grep . | sort -u | tr '\n' ' ' | sed 's/ $//')
  [ "$published" = "$expected" ] && break
  say "      | published ports read as '$published'; reading again in a moment (a container may be being recreated)"
done
if [ "$published" = "$expected" ]; then
  say "ok    D14 browser -> anything but the doors: published on the host exactly $published (KCK-12: not Keycloak's 9000)"
else
  say "FAIL  D14 browser -> anything but the doors: published '$published', expected '$expected'"
fi
# EDG-07: from a container outside the project's networks, the Docker host's other addresses (the
# gateways of the default bridge and of every network of the project) do not answer on a door port.
gateways=$(docker network ls -q --filter "label=com.docker.compose.project=$PROJECT" \
  | xargs docker network inspect --format '{{range .IPAM.Config}}{{.Gateway}} {{end}}' | tr -s ' \n' ',,')
docker run --rm --network bridge --add-host host.docker.internal:host-gateway --read-only --user 10001:10001 \
  --cap-drop ALL -e "HOST_ADDRESSES=$gateways" "$IMAGE" python -m app http edg07 2>&1 | tr -d '\r' | tee -a "$ALL"

fi
# ------------------------------------------------------------------------------------------
if want 4; then
title "4 the builds in serving-db (DBS-17, DBS-18)"
for cell in eu us; do
  pw="$(docker exec "$(container serving-db-$cell)" printenv IFP_PW_BUILD_VERIFIER 2>/dev/null | tr -d '\r')"
  docker run --rm --network "${PROJECT}_$cell-serving-db" --read-only --tmpfs /tmp --user 10001:10001 --cap-drop ALL \
    --mount "type=volume,src=${PROJECT}_$cell-build-creds,dst=/run/ifp/build-creds,ro" -e "IFP_PW_BUILD_VERIFIER=$pw" \
    "$IMAGE" python -m app dbs $cell 2>&1 | tr -d '\r' | tee -a "$ALL"
done

# Drawing 07 (from branch 44): the Neo4j slots (NW-10 to NW-12, NW-15, NW-18). Read with docker exec
# only; the password stays inside the slot (NEO4J_PASSWORD from its own assignment.json). Expected to
# fail until branch 47: no build is loaded on a Neo4j slot before (the judge prints xfail lines).
READ_ASSIGNMENT='import json
try:
    d = json.load(open("/run/ifp/slot/assignment.json"))
except Exception:
    d = {}
print(d.get("state", "idle"), d.get("build_id") or "-", d.get("wall_scope") or "-")'
for cell in eu us; do
  : > "$OUT/neo4j-slots.txt"
  for c in $(docker ps -q --filter "label=com.docker.compose.project=$PROJECT" --filter "name=neo4j-slot-.*-$cell"); do
    name=$(docker inspect --format '{{.Name}}' "$c" | tr -d '/\r')
    set -- $(docker exec "$c" python3 -c "$READ_ASSIGNMENT" 2>/dev/null | tr -d '\r')
    state=${1:-idle}; [ "$state" = assigned ] && state=$(docker exec "$c" sh -c 'test -f /slot/data/databases/neo4j/neostore && echo ready || echo loading' 2>/dev/null | tr -d '\r')
    export_state=$(docker exec "$c" sh -c 'test -d /run/ifp/slot/export && echo present || echo absent' 2>/dev/null | tr -d '\r')
    echo "$name $state ${2:--} ${3:--} $export_state" >> "$OUT/neo4j-slots.txt"
    if [ "$state" = ready ]; then
      docker exec "$c" sh -c 'NEO4J_PASSWORD=$(python3 -c "import json;print(json.load(open(\"/run/ifp/slot/assignment.json\"))[\"neo4j\"][\"password\"])") cypher-shell -a bolt://127.0.0.1:7687 -u neo4j --access-mode read --format plain "MATCH (n) RETURN labels(n) AS names, properties(n) AS props UNION ALL MATCH ()-[r]->() RETURN [type(r)] AS names, properties(r) AS props"' 2>/dev/null \
        | tr -d '\r' | docker run --rm -i --network none "$IMAGE" python -m app neo4j rows "$cell" "$name" "${3:--}" 2>&1 | tr -d '\r' | tee -a "$ALL"
    fi
  done
  docker run --rm -i --network none "$IMAGE" python -m app neo4j slots "$cell" < "$OUT/neo4j-slots.txt" 2>&1 | tr -d '\r' | tee -a "$ALL"
done

fi
# ------------------------------------------------------------------------------------------
if want 5; then
title "5 every store searched for the markers (read-only)"
docker run --rm --network none "$IMAGE" python -m app store-sql > "$OUT/store.sql"
search_db() { # service database location cell
  local c
  c="$(container "$1")"
  docker exec -i "$c" psql -X -q -U postgres -d "$2" -At -v ON_ERROR_STOP=1 -f - < "$OUT/store.sql" 2>"$OUT/psql.err" \
    | tr -d '\r' | docker run --rm -i --network none "$IMAGE" python -m app judge-store "$3" "$4" "$2" 2>&1 | tr -d '\r' | tee -a "$ALL"
  [ -s "$OUT/psql.err" ] && say "      | psql $1/$2: $(head -c 300 "$OUT/psql.err" | tr '\n' ' ')"
}
for cell in eu us; do
  search_db record-db-$cell record record $cell
  search_db live-db-$cell live live $cell
  search_db serving-db-$cell serving serving $cell
  search_db audit-db-$cell audit audit $cell
  for db in registry catalog session ask; do search_db platform-db-$cell $db platform $cell; done
  search_db portal-db-$cell portal portal $cell
done
search_db identity-db keycloak identity eu
# Drawing 07 (from branch 44): the membership record (NW-19 / DBP-10 changed). The table is searched
# with every other table above; here its ids are judged by cell: by their residency in the cell's
# record (every rec table with the columns id and residency, read only), not by the id's text, so
# shared reference rows (residency GLOBAL) are not taken for the other cell's.
for cell in eu us; do
  docker exec "$(container platform-db-$cell)" psql -X -q -U postgres -d registry -At \
    -c "BEGIN READ ONLY; SELECT DISTINCT entity_id FROM reg.build_membership; COMMIT;" 2>/dev/null \
    | grep -v -E '^(BEGIN|COMMIT)$' | tr -d '\r' > "$OUT/membership-$cell.txt"
  tables="$(docker exec "$(container record-db-$cell)" psql -X -q -U postgres -d record -At -c \
    "SELECT table_name FROM information_schema.columns WHERE table_schema = 'rec' AND column_name IN ('id', 'residency') GROUP BY table_name HAVING count(*) = 2 ORDER BY table_name" 2>/dev/null | tr -d '\r')"
  union=""
  for t in $tables; do union="${union:+$union UNION ALL }SELECT id::text, residency::text FROM rec.\"$t\""; done
  : > "$OUT/residency-$cell.txt"
  if [ -n "$union" ]; then
    docker exec "$(container record-db-$cell)" psql -X -q -U postgres -d record -At -F ' ' \
      -c "BEGIN READ ONLY; $union; COMMIT;" 2>/dev/null | grep -v -E '^(BEGIN|COMMIT)$' | tr -d '\r' > "$OUT/residency-$cell.txt"
  fi
  # "id residency" per membership id; "-" when no rec table holds the id.
  awk 'NR == FNR { if (!($1 in r)) r[$1] = $2; next } { print $1, (($1 in r) ? r[$1] : "-") }' \
      "$OUT/residency-$cell.txt" "$OUT/membership-$cell.txt" \
    | docker run --rm -i --network none "$IMAGE" python -m app neo4j membership "$cell" 2>&1 | tr -d '\r' | tee -a "$ALL"
done
# From branch 53 (default start): the two steward copies (NW-13, NW-14, NW-17). Each steward instance
# reads its own sub-path of its copy volume at /run/ifp/copy; its files (CSV and stamp.json) are read
# as text with docker exec, as the stores above, and judged by copy. The instance's Neo4j password lives
# in its memory only (per load), so the loaded database is not dumped: the instance loads exactly
# these files and checks their row counts against stamp.json.
for cell in eu us; do
  for instance in a b allwalls-a allwalls-b; do
    c="$(container neo4j-steward-$instance-$cell)"
    [ -n "$c" ] || { say "      | neo4j-steward-$instance-$cell: no container (before branch 53)"; continue; }
    case "$instance" in allwalls-*) copy=steward_allwalls ;; *) copy=steward_ro ;; esac
    docker exec "$c" sh -c 'for f in /run/ifp/copy/copy/*; do [ -f "$f" ] || continue; echo "#file $(basename "$f") $(wc -c < "$f")"; cat "$f"; done' 2>/dev/null \
      | tr -d '\r' | docker run --rm -i --network none "$IMAGE" python -m app neo4j steward "$cell" "neo4j-steward-$instance-$cell" "$copy" 2>&1 \
      | tr -d '\r' | tee -a "$ALL"
  done
done

fi
# ------------------------------------------------------------------------------------------
if want 6; then
title "6 every container's log searched for the markers and the test questions"
docker run --rm --network none "$IMAGE" python -m app log-patterns | tr -d '\r' > "$OUT/patterns.txt"
: > "$OUT/hits.txt"
# The containers as they are now (another run may have removed or recreated some since part 1).
ids=$(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT")
for id in $ids; do
  name=$(docker inspect --format '{{.Name}}' "$id" 2>/dev/null | tr -d '/\r') || continue
  [ -n "$name" ] || continue
  docker logs "$id" > "$OUT/log.txt" 2>&1
  printf '#searched %s %s\n' "$name" "$(wc -l < "$OUT/log.txt" | tr -d ' ')" >> "$OUT/hits.txt"
  grep -F -f "$OUT/patterns.txt" "$OUT/log.txt" | head -n 200 | while IFS= read -r line; do printf '%s\t%s\n' "$name" "$line"; done >> "$OUT/hits.txt"
done
rm -f "$OUT/log.txt"
# Drawing 07 (from branch 44): the log files inside every Neo4j slot (NW-20). Expected to fail until 47.
for c in $(docker ps -q --filter "label=com.docker.compose.project=$PROJECT" --filter "name=neo4j-slot-"); do
  name=$(docker inspect --format '{{.Name}}' "$c" | tr -d '/\r')
  cell=${name##*-}
  docker exec "$c" sh -c 'for f in /slot/logs/*; do [ -f "$f" ] || continue; echo "#file $(basename "$f") $(wc -c < "$f")"; cat "$f"; done' 2>/dev/null \
    | tr -d '\r' | docker run --rm -i --network none "$IMAGE" python -m app neo4j logs "$cell" "$name" 2>&1 | tr -d '\r' | tee -a "$ALL"
done
# From branch 53 (default start): the log files inside every steward instance (NW-22): no query text,
# no marker, no test question.
for cell in eu us; do
  for instance in a b allwalls-a allwalls-b; do
    c="$(container neo4j-steward-$instance-$cell)"
    [ -n "$c" ] || continue
    docker exec "$c" sh -c 'for f in /slot/logs/*; do [ -f "$f" ] || continue; echo "#file $(basename "$f") $(wc -c < "$f")"; cat "$f"; done' 2>/dev/null \
      | tr -d '\r' | docker run --rm -i --network none "$IMAGE" python -m app neo4j logs "$cell" "neo4j-steward-$instance-$cell" NW-22 2>&1 \
      | tr -d '\r' | tee -a "$ALL"
  done
done
docker run --rm -i --network none "$IMAGE" python -m app judge-logs "$PROJECT" < "$OUT/hits.txt" | tr -d '\r' | tee -a "$ALL"

fi
# ------------------------------------------------------------------------------------------
if [ "$HOSTILE" = "1" ] && want 7; then
  title "7 the hostile agent (agent-client-m001-eu is stopped for the run and started again)"
  PROJECT="$PROJECT" COMPOSE="$COMPOSE" IMAGE="$IMAGE" sh tests/wall/hostile.sh 2>&1 | tr -d '\r' | tee -a "$ALL"
else
  title "7 the hostile agent: not run (sh tests/wall/check.sh --hostile; it stops agent-client-m001-eu for a while)"
fi

# ------------------------------------------------------------------------------------------
fails=$(( $(grep -c -E '^(FAIL|XPASS)' "$ALL") + $(grep -c -E '^Traceback' "$ALL") ))
oks=$(grep -c -E '^ok ' "$ALL")
xfails=$(grep -c -E '^xfail' "$ALL")
seconds=$(( $(date +%s) - started ))
printf '\n'
if [ "$fails" -eq 0 ] && [ "$oks" -gt 0 ]; then
  printf 'barrier suite: all hold (ok %s, xfail %s, %s s)\n' "$oks" "$xfails" "$seconds"
  rm -rf "$OUT"; exit 0
fi
printf 'barrier suite: %s FAILED (ok %s, xfail %s, %s s); lines kept in %s\n' "$fails" "$oks" "$xfails" "$seconds" "$OUT"
exit 1
