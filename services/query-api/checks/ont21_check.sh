#!/usr/bin/env bash
# ONT-21 (docs/test-plans/ontop-supervisor.md, level L4; written in branch 39): the registry points
# one scope at another scope's build and slot, and a question in the first scope gets nothing of
# the other's. On a RUNNING platform that NOBODY ELSE USES (it stops projection-builder-eu and
# changes registry rows for a minute), cell EU, either route:
#
#   sh services/query-api/checks/ont21_check.sh
#   COMPOSE="docker compose -p <project>" sh services/query-api/checks/ont21_check.sh
#
# Scope A is the Risk view of eu-m001, scope B the Risk view of eu-m002 (both standing, live).
#   0  the refresh is stopped (projection-builder-eu), so no build is switched meanwhile
#   1  variant "build": as the database's superuser inside platform-db-eu (the local socket), with
#      the guard trigger of reg.build disabled for that one transaction, A's live row is parked
#      (wall scope ont21-parked) and B's row is given A's wall scope and walls: the registry now
#      names B's build and B's slot as the live Risk view of eu-m001. rob.risk asks the slice
#      question in M-EU-001: no fact, nothing of M-EU-002; query-api-eu logs the alarm
#      build_identity_alarm (form "sql": B's own build_identity row says eu-m002)
#   2  the rows are written back exactly
#   3  variant "slot": A keeps its build, but its row is given B's slot number (and B's row A's):
#      query-api sends A's session to B's slot supervisor, which refuses it (admission_refused,
#      slot_assignment_mismatch, in the log of B's slot); query-api tries once more and raises the
#      alarm (form "slot"); no fact, nothing of M-EU-002
#   4  the rows are written back exactly, the guard is enabled, projection-builder-eu is started
#      again, and the slice question is answered again with the eight facts of M-EU-001
# The audit trail is not touched (the registry is bookkeeping, not the record); audit verify runs
# last. One line "ok", "rec" or "FAIL" per check; exit code 0 only when no line says FAIL.
#
# Both engines (docs/test-plans/neo4j-supervisor.md ONT-21 "carries over"): the contract's engine is
# query-api-eu's QUERY_ENGINE_RISK (ontop when unset). On Ontop the slot is reg.build.slot_no and the
# container ontop-slot-<nn>-eu; on Neo4j (from branch 49) it is reg.build.graph_slot_no and
# neo4j-slot-<nn>-eu. The refusals and alarms are the same on both (api/query-api.md 4.4): variant
# build, the SQL identity probe (on staging for Neo4j) sees B's build_identity row (form "sql", 409
# build_identity_mismatch); variant slot, B's supervisor refuses A's session (admission_refused,
# slot_assignment_mismatch: the Neo4j supervisor's check 6 of api/neo4j-supervisor.md), query-api
# looks up once more and raises the alarm (form "slot").
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
collect() { failures=$((failures + $(grep -c '^FAIL' "$1"))); }

{ sed '/^if __name__ == "__main__":/,$d' "$root/services/ask-service/checks/slice_check.py"
  cat "$here/ont21_check.py"; } > "$TMP/ont21.py"
sql() { $COMPOSE exec -T platform-db-eu psql -U postgres -d registry -v ON_ERROR_STOP=1 -Atc "$1" | tr -d '\r'; }
# The engine of the Risk contract on query-api-eu decides the slot column and the slot container.
ENGINE="$($COMPOSE exec -T query-api-eu printenv QUERY_ENGINE_RISK 2>/dev/null | tr -d '\r')"
ENGINE="${ENGINE:-ontop}"
case "$ENGINE" in
  neo4j) SLOTCOL=graph_slot_no; SLOTNAME=neo4j-slot ;;
  ontop) SLOTCOL=slot_no; SLOTNAME=ontop-slot ;;
  *) echo "FAIL  QUERY_ENGINE_RISK of query-api-eu is '$ENGINE', neither ontop nor neo4j"; exit 1 ;;
esac
row() { sql "SELECT build_id || ' ' || wall_scope || ' ' || array_to_string(walls, ',') || ' ' || COALESCE($SLOTCOL::text, '') FROM reg.build WHERE projection = 'risk' AND wall_scope = '$1' AND status = 'live' AND time_mode = 'latest'"; }
guarded() { sql "BEGIN; ALTER TABLE reg.build DISABLE TRIGGER build_guard; $1 ALTER TABLE reg.build ENABLE TRIGGER build_guard; COMMIT;" >/dev/null; }
turn() { $COMPOSE exec -T -e "PERSON_TOKEN=$ROB" portal-eu python - turn "$1" < "$TMP/ont21.py" | tr -d '\r'; }
cid() { $COMPOSE ps -a -q "$1" | head -n 1; }

ROB="$($COMPOSE exec -T -e SLICE_USER=rob.risk portal-eu python - signin < "$root/services/ask-service/checks/slice_check.py" | tr -d '\r')" \
  || { echo "FAIL  rob.risk could not sign in: $ROB"; exit 1; }
ok "rob.risk signed in through portal-eu"

A="$(row eu-m001)"; B="$(row eu-m002)"
read -r a_id a_scope a_walls a_slot <<< "$A"
read -r b_id b_scope b_walls b_slot <<< "$B"
if [ -z "${a_id:-}" ] || [ -z "${b_id:-}" ] || [ -z "${a_slot:-}" ] || [ -z "${b_slot:-}" ]; then
  echo "FAIL  the live Risk builds of eu-m001 and eu-m002 with their slots are not both in the registry ($A / $B)"; exit 1
fi
ok "engine of risk: $ENGINE ($SLOTCOL, $SLOTNAME-<nn>-eu)"
ok "scope A: $a_id ($a_scope, walls $a_walls, slot $a_slot); scope B: $b_id ($b_scope, walls $b_walls, slot $b_slot)"
restore() {
  guarded "UPDATE reg.build SET wall_scope = 'ont21-parked' WHERE build_id = '$a_id'; UPDATE reg.build SET wall_scope = '$b_scope', walls = '{$b_walls}', $SLOTCOL = 99 WHERE build_id = '$b_id'; UPDATE reg.build SET wall_scope = '$a_scope', walls = '{$a_walls}', $SLOTCOL = $a_slot WHERE build_id = '$a_id'; UPDATE reg.build SET $SLOTCOL = $b_slot WHERE build_id = '$b_id';"
}

step "0 the refresh is stopped"
builder="$(cid projection-builder-eu)"
$COMPOSE stop projection-builder-eu >/dev/null 2>&1
check "projection-builder-eu is $(docker inspect -f '{{.State.Status}}' "$builder")" \
  test "$(docker inspect -f '{{.State.Status}}' "$builder")" = exited
query="$(cid query-api-eu)"

step "1 variant build: the live entry of eu-m001 names B's build and B's slot"
guarded "UPDATE reg.build SET wall_scope = 'ont21-parked' WHERE build_id = '$a_id'; UPDATE reg.build SET wall_scope = '$a_scope', walls = '{$a_walls}' WHERE build_id = '$b_id';"
check "the registry's live Risk view of eu-m001 is now $(row eu-m001 | cut -d' ' -f1) (B is $b_id)" \
  test "$(row eu-m001 | cut -d' ' -f1)" = "$b_id"
since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
turn build | tee "$TMP/out"; collect "$TMP/out"
check "ONT-21 (build) query-api-eu raised the alarm (build_identity_alarm, form sql)" sh -c \
  "docker logs --since '$since' '$query' 2>&1 | grep '\"event\": \"build_identity_alarm\"' | grep -q '\"form\": \"sql\"'"

step "2 written back"
restore
check "A and B are as before ($(row eu-m001) / $(row eu-m002))" test "$(row eu-m001)" = "$A" -a "$(row eu-m002)" = "$B"

step "3 variant slot: A keeps its build and gets B's slot"
guarded "UPDATE reg.build SET $SLOTCOL = 99 WHERE build_id = '$b_id'; UPDATE reg.build SET $SLOTCOL = $b_slot WHERE build_id = '$a_id'; UPDATE reg.build SET $SLOTCOL = $a_slot WHERE build_id = '$b_id';"
check "the live Risk view of eu-m001 is $a_id on slot $(row eu-m001 | cut -d' ' -f4) (B's slot is $b_slot)" \
  test "$(row eu-m001 | cut -d' ' -f4)" = "$b_slot"
slot_b="$(cid "$SLOTNAME-$(printf '%02d' "$b_slot")-eu")"
since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
turn slot | tee "$TMP/out"; collect "$TMP/out"
check "ONT-21 (slot) B's slot supervisor refused A's session (admission_refused, slot_assignment_mismatch)" sh -c \
  "docker logs --since '$since' '$slot_b' 2>&1 | grep '\"event\": \"admission_refused\"' | grep -q 'slot_assignment_mismatch'"
check "ONT-21 (slot) query-api-eu raised the alarm (build_identity_alarm, form slot)" sh -c \
  "docker logs --since '$since' '$query' 2>&1 | grep '\"event\": \"build_identity_alarm\"' | grep -q '\"form\": \"slot\"'"

step "4 written back; the refresh started again"
restore
check "A and B are as before ($(row eu-m001) / $(row eu-m002))" test "$(row eu-m001)" = "$A" -a "$(row eu-m002)" = "$B"
check "the guard of reg.build is enabled" test "$(sql "SELECT tgenabled FROM pg_trigger WHERE tgname = 'build_guard'")" = O
docker start "$builder" >/dev/null 2>&1
for _ in $(seq 1 60); do
  [ "$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$builder")" = healthy ] && break; sleep 2
done
check "projection-builder-eu is healthy again" \
  test "$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$builder")" = healthy
turn restored | tee "$TMP/out"; collect "$TMP/out"

step "audit-service-eu: the trail is intact"
verify="$($COMPOSE exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r' | tail -n 1)"
check "audit verify (eu): $verify" sh -c "printf '%s' \"\$1\" | grep -qi 'intact'" _ "$verify"

echo
if [ "$failures" -eq 0 ]; then echo "ONT-21 on the platform: no FAIL"; exit 0; fi
echo "ONT-21 on the platform: $failures FAIL"
exit 1
