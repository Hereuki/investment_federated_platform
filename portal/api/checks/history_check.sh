#!/usr/bin/env bash
# The full-stack check of branch 32 (feat/portal-history-and-reopen), cell EU, on the running
# platform: follow-ups with history built by ask-service, reopening a stored answer under today's
# rules, feedback (rating and category, the incident of "I should not see this"), the library,
# History, the generated title of a Client agent conversation; the restriction step needs branch 31
# and is reported as xfail until the oversight path answers. Run from the repository root after the
# one command (IFP_LOCAL_ROUTE=stub) and the welcome banner:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d
#   sh portal/api/checks/history_check.sh
#   COMPOSE="docker compose -p ifp-main" sh portal/api/checks/history_check.sh
#
# The browser runs in a throw-away container of ifp/python-base in the network view of `edge`, as in
# slice_check.sh (checks/browser.py and checks/history_check.py on stdin). After it, this script
# reads what only the platform can show:
#   ASK-17   run.opened of turn 2 (the follow-up) has history_turns >= 1: the gateway received the
#            history built by ask-service; the agent's run request names no earlier turn (the
#            agent contract has no history field: api/agent-runtime.md 5.1)
#   ASK-17   (needs 31) run.opened of turn 3 has history_turns <= the number of earlier turns that
#            still reopen as shown (0 when none does): restricted turns are left out
#   ACL-12   feedback.recorded of turn 1: rating down, category should_not_see, incident true
#   ACL-12   ask-service's log has the line feedback_incident for turn 1
#   PRT-11   the portal's table feedback_feedback: one row for turn 1, rating -1, should_not_see
# Last: audit-service-eu verify (the trail is intact).
#
# It changes what three questions, one feedback, one pin and unpin, one archive and restore, the
# sign-ins of rob.risk and clara.client change; with branch 31 also one restriction added and lifted
# (both by two people), which is in the trail. One line "ok" / "FAIL" / "xfail" / "XPASS" per check;
# exit code 0 only when all counted checks are ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp)"
code=0
ok()   { echo "ok    $*"; }
fail() { echo "FAIL  $*"; code=1; }

route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
[ "$route" = "stub" ] || { echo "FAIL  llm-gateway-eu runs LOCAL_ROUTE=${route:-?}: start with IFP_LOCAL_ROUTE=stub"; exit 1; }
edge="$($COMPOSE ps -q edge)"
[ -n "$edge" ] || { echo "FAIL  the platform is not running (no edge container)"; exit 1; }

cat "$here/browser.py" "$here/history_check.py" \
  | docker run --rm -i --network "container:$edge" --read-only --user 10001:10001 --cap-drop ALL \
      --security-opt no-new-privileges:true -e BROWSER_MAP= --entrypoint python ifp/python-base - \
  | tr -d '\r' | tee "$TMP"
[ "${PIPESTATUS[1]}" -eq 0 ] || code=1
value() { sed -n "s/^$1 \(.*\)$/\1/p" "$TMP" | tail -n 1; }
turn1="$(value TURN1)"; turn2="$(value TURN2)"; turn3="$(value TURN3)"; shown3="$(value SHOWN_BEFORE_3)"
rm -f "$TMP"
[ -n "$turn1" ] || { echo "FAIL  no turn 1"; exit 1; }

# The audit store, read as its owner through the local socket of audit-db-eu (read only).
audit() { $COMPOSE exec -T audit-db-eu psql -U postgres -d audit -tA -c "$1" 2>/dev/null | tr -d '\r'; }
portal_db() { $COMPOSE exec -T portal-db-eu psql -U postgres -d portal -tA -c "$1" 2>/dev/null | tr -d '\r'; }

if [ -n "$turn2" ]; then
  h2="$(audit "SELECT fields->>'history_turns' FROM aud.event WHERE event_type = 'run.opened' AND turn_id = '$turn2' ORDER BY seq DESC LIMIT 1")"
  if [ "${h2:-0}" -ge 1 ] 2>/dev/null; then ok "ASK-17: run.opened of the follow-up has history_turns $h2 (history built by ask-service, given to the gateway)"
  else fail "ASK-17: run.opened of the follow-up has history_turns '${h2:-none}'"; fi
fi
if [ -n "$turn3" ]; then
  h3="$(audit "SELECT fields->>'history_turns' FROM aud.event WHERE event_type = 'run.opened' AND turn_id = '$turn3' ORDER BY seq DESC LIMIT 1")"
  if [ -n "$h3" ] && [ "$h3" -le "${shown3:-0}" ] 2>/dev/null; then
    ok "ASK-17: after the restriction the history has $h3 turn(s), at most the $shown3 earlier turn(s) still shown"
  else fail "ASK-17: after the restriction the history has '${h3:-none}' turn(s), more than the ${shown3:-0} still shown"; fi
fi

fb="$(audit "SELECT fields->>'rating' || ' ' || (fields->>'category') || ' ' || (fields->>'incident') FROM aud.event WHERE event_type = 'feedback.recorded' AND turn_id = '$turn1' ORDER BY seq DESC LIMIT 1")"
[ "$fb" = "down should_not_see true" ] && ok "ACL-12: feedback.recorded of turn 1: $fb (an incident)" \
  || fail "ACL-12: feedback.recorded of turn 1: '${fb:-none}' (expected 'down should_not_see true')"
if $COMPOSE logs --no-log-prefix ask-service-eu 2>/dev/null | grep '"feedback_incident"' | grep -q "$turn1"; then
  ok "ACL-12: ask-service's log has feedback_incident for turn 1"
else fail "ACL-12: no feedback_incident line for turn 1 in ask-service's log"; fi

row="$(portal_db "SELECT rating || ' ' || category FROM feedback_feedback WHERE turn_id = '$turn1'")"
[ "$row" = "-1 should_not_see" ] && ok "PRT-11: the portal keeps one row for turn 1: $row (no text column exists)" \
  || fail "PRT-11: the portal's row for turn 1 is '${row:-none}'"
if portal_db "SELECT * FROM feedback_feedback" | grep -q 'HISTCHECK-COMMENT'; then
  fail "PRT-11: the refused comment reached the portal's database"
else ok "PRT-11: the refused comment is nowhere in feedback_feedback"; fi

verify="$($COMPOSE exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r')"
if printf '%s' "$verify" | grep -q '"result": *"intact"'; then ok "audit-service-eu verify: the trail is intact"
else echo "      | $verify" | head -n 5; fail "audit-service-eu verify"; fi

if [ "$code" -eq 0 ]; then echo "history check (branch 32): all ok"; else echo "history check (branch 32): FAIL"; fi
exit "$code"
