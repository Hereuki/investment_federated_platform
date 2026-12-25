#!/usr/bin/env bash
# The L4 cases of branch 25 (the five agents) on a RUNNING platform, cell EU. Run from the
# repository root after the one command (with IFP_LOCAL_ROUTE=stub) and the welcome banner:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d          (the stub model; branch 28 builds llama)
#   sh agents/_runtime/checks/teams/stack_check.sh
#   COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh
#   AGENTS=client,trading sh agents/_runtime/checks/teams/stack_check.sh     (only these agents' suites and cases)
#
# It changes nothing but what turns change: sessions opened and closed, runs at the gateway,
# queries, answers filed (and one session for ACL-15, opened and closed). Steps:
#
#   1  the 16 agent containers of both cells: healthy, /readyz ready with generated true
#   2  JFB-06: 8 standing builds live per cell (16), 8 slots assigned and the rest of both pools
#      idle per cell (2 before any switch, 4 after Research's); the
#      banner says 8 of 8 in each cell
#   3  every test question of every EU agent and scope through ask-service, as the person who
#      owns the context (checks/stack_check.py, phase cases, in portal-eu), and the cases that
#      need more than one entry. A line MAYBE (an operation gave no envelope) is decided here
#      from the agent container's own log: when the query API refused exactly those operations
#      with not_implemented, it is an expected failure (xfail, with the branch that builds the
#      operation: latest_value 30, request_build 27, the other-region form 34; the MCP surface,
#      semantic_search, series_at and catalog_lookup answer since branch 26); any other reason
#      is a FAIL. Once that branch is merged the same entry passes without a change here
#   4  ACL-06 at the US portal (phase us_portal, in portal-us)
#   5  ACL-15 as agent-client-m001-eu itself (phases session, forced, close)
#   5b in agent-research-public-eu and agent-ops-public-eu themselves (phases session, surfaces,
#      close): the MCP tool list is the contract (ARS-10, AOP-09); one operation through the
#      agent's own MCP client and over REST gives the same envelope body (ARS-09)
#   6  ACL-14 in the builds: neither Client build of serving-db-eu holds the marker of the deal
#      event DEAL-EU-0001 (the restricted-list Research build does: the search works); no Client
#      wall scope holds a restricted list
#   7  the one deliberate concurrency step, after the serial part: two turns at once on
#      agent-research-public-eu (MCP), then two at once on agent-client-m001-eu (REST); then the
#      memory of every agent container: the peak (cgroup
#      memory.peak, page cache included, of 128 MiB without swap), how often the kernel took
#      memory back at the limit (memory.events max), and no process killed for memory
#      (memory.events oom_kill 0, not OOM-killed, no restart)
#   8  audit-service-eu: python -m app.cli verify says the trail is intact
#
# Steps 1 to 6 are strictly serial: one agent, one question at a time, each turn followed to its
# `done` before the next is asked, and no turns of two agents overlap. Step 7 is the only place
# where turns run at once, on purpose, to measure memory with two runs in one container.
#
# One line "ok", "xfail" or "FAIL" per check, a summary per case; exit code 0 only when no line
# says FAIL.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../../.." && pwd)"
SCRIPT="$here/stack_check.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
wanted() { [ -z "${AGENTS:-}" ] || case ",$AGENTS," in *",$1,"*) return 0;; *) return 1;; esac; }

route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
if [ "$route" != "stub" ]; then
  echo "FAIL  llm-gateway-eu runs LOCAL_ROUTE=${route:-?}: start the stack with IFP_LOCAL_ROUTE=stub (the llama route is branch 28)"
  exit 1
fi
echo "ok    llm-gateway-eu runs the stub model (LOCAL_ROUTE=stub)"

AGENT_CONTAINERS="agent-research-public agent-research-rl01 agent-risk-m001 agent-risk-m002 agent-client-m001
agent-client-m002 agent-trading-m001 agent-ops-public"

step "1 the 16 agent containers: healthy, ready, the team layer loaded"
for cell in eu us; do
  for name in $AGENT_CONTAINERS; do
    service="$name-$cell"
    id="$($COMPOSE ps -q "$service" 2>/dev/null | head -n 1)"
    health="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$id" 2>/dev/null)"
    ready="$($COMPOSE exec -T "$service" python -c "import httpx; print(httpx.get('http://127.0.0.1:8000/readyz', timeout=10).text)" 2>&1 | tr -d '\r')"
    image="$(docker inspect -f '{{.Config.Image}}' "$id" 2>/dev/null)"
    check "$service ($image): $health, /readyz $ready" \
      test "$health" = "healthy" -a "$ready" = '{"status":"ready","checks":{"keys":true,"generated":true,"query_api":true,"llm_gateway":true}}'
  done
done

step "2 JFB-06: 16 builds live, 8 slots assigned and the rest of both pools idle per cell"
for cell in eu us; do
  password="$($COMPOSE exec -T "registry-api-$cell" printenv IFP_PW_REGISTRY_APP | tr -d '\r')"
  reg() { $COMPOSE exec -T -e "PGPASSWORD=$password" "platform-db-$cell" psql -h 127.0.0.1 -U registry_app -d registry -Atc "$1" | tr -d '\r'; }
  live="$(reg "SELECT projection || '/' || wall_scope FROM reg.build WHERE status = 'live' AND kind = 'standing' AND time_mode = 'latest' ORDER BY 1" | tr '\n' ' ')"
  slots="$(reg "SELECT state || ' ' || count(*) FROM reg.slot GROUP BY state ORDER BY state" | tr '\n' ',')"
  expected="client/$cell-m001 client/$cell-m002 ops/$cell-public research/$cell-public research/$cell-rl01 risk/$cell-m001 risk/$cell-m002 trading/$cell-m001 "
  check "JFB-06 $cell: the eight standing builds live: $live" test "$live" = "$expected"
  # The two pools of registry-api.md 3 (until branch 54): every slot row of both pools; the
  # 8 standing builds hold 8 of them, the rest are idle (2 Ontop spares before any switch; after
  # Research's switch 2 Ontop spares and 2 Neo4j extra spares).
  total=$(( $($COMPOSE exec -T "registry-api-$cell" printenv REGISTRY_SLOT_COUNT | tr -d '\r') \
          + $($COMPOSE exec -T "registry-api-$cell" printenv REGISTRY_GRAPH_SLOT_COUNT 2>/dev/null | tr -d '\r' || echo 0) ))
  check "JFB-06 $cell: slots $slots (of $total in both pools)" test "$slots" = "assigned 8,idle $(( total - 8 )),"
done
welcome="$($COMPOSE ps -a -q welcome)"
banner="$(docker logs "$welcome" 2>/dev/null | tr -d '\r' | grep 'Views built:')"
check "JFB-06 the banner: '$(echo $banner)'" sh -c "printf '%s' \"\$1\" | grep -q 'EU 8 of 8 live    US 8 of 8 live'" _ "$banner"

step "3 every test question of the EU agents, through ask-service, as the person who owns the context"
forms() {   # forms <suffix>: {"<agent>": <generated/questions/<agent><suffix>>, ...}
  printf '{'
  first=1
  for agent in research risk client trading ops; do
    [ "$first" = 1 ] || printf ','
    first=0
    printf '"%s":' "$agent"
    cat "$root/generated/questions/$agent$1"
  done
  printf '}'
}
{
  printf 'FORMS_JSON = r"""'; forms .tests.json; printf '"""\n'      # the test forms: publish tests
  printf 'ROUTING_JSON = r"""'; forms .json; printf '"""\n'          # the routing forms: every routing entry
  cat "$SCRIPT"
} > "$TMP/cases.py"
$COMPOSE exec -T -e "AGENTS=${AGENTS:-}" portal-eu python - cases < "$TMP/cases.py" | tr -d '\r' | tee "$TMP/cases"
grep -cE '^(FAIL|Traceback)' "$TMP/cases" > "$TMP/n" ; failures=$((failures + $(cat "$TMP/n")))

askpw="$($COMPOSE exec -T ask-service-eu printenv IFP_PW_ASK_APP | tr -d '\r')"
branch_of() {   # branch_of <container> <operation>: the branch that builds what answered 501
  case "$2" in latest_value) echo 30;; request_build) echo 27;; *__other_region) echo 34;; *) echo "?";; esac
}
grep '^MAYBE ' "$TMP/cases" | while read -r _ case entry turn container operations; do
  run="$($COMPOSE exec -T -e "PGPASSWORD=$askpw" platform-db-eu psql -h 127.0.0.1 -U ask_app -d ask -Atc \
    "SELECT coalesce(run_id, '-') FROM ask.turn WHERE turn_id = '$turn'" < /dev/null | tr -d '\r')"
  service="${container%-eu}-eu"
  $COMPOSE logs --no-log-prefix "$service" 2>/dev/null < /dev/null | grep '"operation_called"' | grep "\"$run\"" > "$TMP/run" || true
  all=1; branches=""; surface="rest"
  case "$container" in agent-research-*|agent-ops-*) surface="mcp";; esac
  for operation in ${operations//,/ }; do
    if grep "\"operation\": \"$operation\"" "$TMP/run" | grep -q '"error_code": "not_implemented"'; then
      b="$(branch_of "$container" "$operation")"
      case " $branches " in *" $b "*) ;; *) branches="$branches $b";; esac
    else
      all=0
    fi
  done
  if [ "$all" = 1 ] && [ -n "$operations" ]; then
    echo "xfail $case $entry: $operations over $surface answered 501 not_implemented at query-api-eu (run $run): until branch$branches"
  else
    echo "FAIL  $case $entry: no envelope of $operations and not an expected 501 (run $run; the agent's log: $(tr '\n' ' ' < "$TMP/run" | cut -c1-300))"
  fi
done | tee "$TMP/maybe"
failures=$((failures + $(grep -cE '^(FAIL|Traceback)' "$TMP/maybe")))

if wanted client; then
  step "4 ACL-06: an EU client manager at the US portal"
  $COMPOSE exec -T -e CHECK_CELL=us portal-us python - us_portal < "$SCRIPT" | tr -d '\r' | tee "$TMP/us"
  failures=$((failures + $(grep -cE '^(FAIL|Traceback)' "$TMP/us")))

  step "5 ACL-15: the Client agent calls a Research operation and one outside its contract"
  person="$($COMPOSE exec -T -e CHECK_USER=clara.client portal-eu python - signin < "$SCRIPT" | tr -d '\r')"
  session="$($COMPOSE exec -T -e "PERSON_TOKEN=$person" ask-service-eu python - session < "$SCRIPT" | tr -d '\r')"
  sid="${session%% *}"; token="${session#* }"
  if [ -n "$sid" ] && [ "${#token}" -gt 100 ]; then
    ok "ACL-15 a session of the Client agent in eu-m001 for clara.client, as ask-service opens one ($sid)"
    $COMPOSE exec -T -e "SESSION_TOKEN=$token" agent-client-m001-eu python - forced < "$SCRIPT" | tr -d '\r' | tee "$TMP/forced"
    failures=$((failures + $(grep -cE '^(FAIL|Traceback)' "$TMP/forced")))
    $COMPOSE exec -T -e "SID=$sid" ask-service-eu python - close < "$SCRIPT" | tr -d '\r' | tee "$TMP/close"
    failures=$((failures + $(grep -cE '^(FAIL|Traceback)' "$TMP/close")))
  else
    bad "ACL-15 no session: $(printf '%s' "$session" | cut -c1-200)"
  fi

  :
fi

for agent in research ops; do
  wanted "$agent" || continue
  case "$agent" in
    research) who=ravi.research; question="Who are the peers of Northwind Energy SE?";;
    ops) who=olga.ops; question="Which funds are domiciled in Luxembourg?";;
  esac
  step "5b the two surfaces as agent-$agent-public-eu (ARS-09, ARS-10, AOP-09)"
  person="$($COMPOSE exec -T -e "CHECK_USER=$who" portal-eu python - signin < "$SCRIPT" | tr -d '\r')"
  session="$($COMPOSE exec -T -e "PERSON_TOKEN=$person" -e "CHECK_AGENT=$agent" -e CHECK_CONTEXT=eu-public \
    -e "CHECK_QUESTION=$question" ask-service-eu python - session < "$SCRIPT" | tr -d '\r')"
  sid="${session%% *}"; token="${session#* }"
  if [ -n "$sid" ] && [ "${#token}" -gt 100 ]; then
    $COMPOSE exec -T -e "SESSION_TOKEN=$token" "agent-$agent-public-eu" python - surfaces < "$SCRIPT" | tr -d '\r' | tee "$TMP/surfaces-$agent"
    failures=$((failures + $(grep -cE '^(FAIL|Traceback)' "$TMP/surfaces-$agent")))
    $COMPOSE exec -T -e "SID=$sid" -e CHECK_CASE=surfaces ask-service-eu python - close < "$SCRIPT" | tr -d '\r' | tee "$TMP/close"
    failures=$((failures + $(grep -cE '^(FAIL|Traceback)' "$TMP/close")))
  else
    bad "surfaces: no session for $agent: $(printf '%s' "$session" | cut -c1-200)"
  fi
done

if wanted client; then
  step "6 ACL-14: the marker of DEAL-EU-0001 in no Client build"
  password="$($COMPOSE exec -T registry-api-eu printenv IFP_PW_REGISTRY_APP | tr -d '\r')"
  reg() { $COMPOSE exec -T -e "PGPASSWORD=$password" platform-db-eu psql -h 127.0.0.1 -U registry_app -d registry -Atc "$1" | tr -d '\r'; }
  marker="WALLMARK-RLEU01-D8T5"
  for scope in eu-m001 eu-m002 eu-rl01; do
    projection=client; [ "$scope" = eu-rl01 ] && projection=research
    row="$(reg "SELECT build_id || ' ' || array_to_string(walls, ',') FROM reg.build WHERE projection = '$projection' AND wall_scope = '$scope' AND status = 'live' AND kind = 'standing'")"
    build="${row%% *}"; walls="${row#* }"
    found="$($COMPOSE exec -T serving-db-eu pg_dump -U postgres -d serving -n "$build" --data-only 2>/dev/null | grep -c "$marker")"
    if [ "$projection" = client ]; then
      check "ACL-14 the Client build of $scope ($build, walls $walls) holds the marker $found times, no restricted list among its walls" \
        sh -c "[ '$found' = 0 ] && [ -n '$build' ] && ! printf '%s' '$walls' | grep -q 'RL-'"
    else
      check "ACL-14 the search works: the Research build of $scope ($build) holds it $found times" test "${found:-0}" -gt 0
    fi
  done
fi

step "7 THE ONE CONCURRENCY STEP (after the serial part): two turns at once on agent-research-public-eu (MCP) and two on agent-client-m001-eu (REST), then the memory of the agent containers (cgroup memory.peak; limit 128 MiB, no swap)"
for agent in research client; do
  wanted "$agent" || continue
  $COMPOSE exec -T -e "AGENT=$agent" portal-eu python - pair < "$SCRIPT" | tr -d '\r' | tee "$TMP/pair-$agent"
  failures=$((failures + $(grep -cE '^(FAIL|Traceback)' "$TMP/pair-$agent")))
done
for cell in eu us; do
  for name in $AGENT_CONTAINERS; do
    service="$name-$cell"
    peak="$($COMPOSE exec -T "$service" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
    events="$($COMPOSE exec -T "$service" cat /sys/fs/cgroup/memory.events 2>/dev/null | tr -d '\r' | tr '\n' ' ')"
    oom_kills="$(printf '%s' "$events" | sed -n 's/.*oom_kill \([0-9]*\).*/\1/p')"
    at_limit="$(printf '%s' "$events" | sed -n 's/.*max \([0-9]*\).*/\1/p')"
    id="$($COMPOSE ps -q "$service" | head -n 1)"
    state="$(docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' "$id")"
    # memory.peak counts the page cache too, which the kernel takes back at the limit
    # (memory.events "max"); a process killed for memory would be "oom_kill".
    check "$service: peak $(( ${peak:-0} / 1048576 )) MiB of 128 (page cache included; at the limit $at_limit times); oom_kill ${oom_kills:-?}; OOM-killed, restarts: $state" \
      test "${peak:-0}" -gt 0 -a "${oom_kills:-1}" = 0 -a "$state" = "false 0"
  done
done

step "8 the audit trail"
verify="$($COMPOSE exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r')"
echo "      | $(printf '%s' "$verify" | head -c 300)"
check "audit-service-eu: python -m app.cli verify says the trail is intact" \
  sh -c "printf '%s' \"\$1\" | grep -q '\"result\": *\"intact\"'" _ "$verify"

step "summary per case (ok / xfail / FAIL lines)"
cat "$TMP"/cases "$TMP"/maybe "$TMP"/us "$TMP"/forced "$TMP"/close "$TMP"/surfaces-* 2>/dev/null > "$TMP/all"
for case in ARS-03 ARS-04 ARS-05 ARS-07 ARS-09 ARS-10 ACL-03 ACL-04 ACL-05 ACL-06 ACL-10 ACL-14 ACL-15 ATR-03 ATR-11 \
            AOP-03 AOP-05 AOP-06 AOP-07 AOP-09 ARK-04 ARK-05 ARK-06 ARK-07 ARK-10; do
  pattern="([A-Z]{3}-[0-9]{2},)*$case[ ,:]"
  n_ok="$(grep -cE "^ok    $pattern" "$TMP/all")"; n_x="$(grep -cE "^xfail $pattern" "$TMP/all")"
  n_f="$(grep -cE "^FAIL  $pattern" "$TMP/all")"
  [ "$n_ok$n_x$n_f" = "000" ] && continue
  printf '      %-7s ok %3s   xfail %3s   FAIL %3s\n' "$case" "$n_ok" "$n_x" "$n_f"
done

echo
if [ "$failures" -eq 0 ]; then echo "agents stack check (branch 25): no FAIL"; exit 0; fi
echo "agents stack check (branch 25): $failures FAIL"
exit 1
