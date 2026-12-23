#!/usr/bin/env bash
# The full-stack check of branch 31 (steward route and oversight), cell EU, on a running platform.
# Run from the repository root after the one command and the welcome banner:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d
#   sh services/oversight-service/checks/stack_check.sh
#   COMPOSE="docker compose -p ifp-main" sh services/oversight-service/checks/stack_check.sh
#
# It changes the platform's state the way the oversight area does: an all-walls window is asked,
# approved and cancelled; a restriction on ISS-GL-0042 / INS-GL-0042 is added and lifted again (the
# standing notice stays on the builds made before, by design: demo-world.md 7.7); a throw-away data
# subject (person:stack-check-<hex>, or ERASE_SUBJECT) is erased. The phases run in the containers
# that hold the right key and network (checks/stack_check.py):
#
#   portal-eu        the sign-ins of stella.steward, carl.compliance, cora.compliance, rob.risk, and
#                    every call as the portal makes it (through ask-service and oversight-service)
#   portal-eu        ARS-08: research-q2 while the restriction is in force (needs the stub model)
#   portal-eu        ACL-07: client-q2 by clara.client; audit-db-eu: pg_dump of schema aud holds no name
#                    in clear. ACL-08 with ACL08=1 only (irreversible): the contact's key destroyed
#   portal-eu        OVS-15: no route from the portal to oversight-service
#   platform-db-eu   case 16: no steward session is left open (ses.session, as session_app)
#   audit-service-eu python -m app.cli verify: the trail is intact after it all
#
# One line "ok" or "FAIL" per check; exit code 0 only when all are ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$here/stack_check.py"
TMP="$(mktemp)"
code=0

signin() {
  $COMPOSE exec -T -e "STACK_USER=$1" portal-eu python - signin < "$SCRIPT" | tr -d '\r'
}
STELLA="$(signin stella.steward)" || { echo "FAIL  stella.steward could not sign in"; exit 1; }
CARL="$(signin carl.compliance)" || { echo "FAIL  carl.compliance could not sign in"; exit 1; }
CORA="$(signin cora.compliance)" || { echo "FAIL  cora.compliance could not sign in"; exit 1; }
ROB="$(signin rob.risk)" || { echo "FAIL  rob.risk could not sign in"; exit 1; }
echo "ok    stella.steward, carl.compliance, cora.compliance and rob.risk signed in through ifp-portal-eu"
TOKENS="-e STELLA=$STELLA -e CARL=$CARL -e CORA=$CORA -e ROB=$ROB"
route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"

# shellcheck disable=SC2086
$COMPOSE exec -T $TOKENS portal-eu python - run < "$SCRIPT" | tr -d '\r' | tee "$TMP"
[ "${PIPESTATUS[0]}" -eq 0 ] || code=1
restriction="$(sed -n 's/^RESTRICTION \(rst_[0-9a-f]\{32\}\)$/\1/p' "$TMP" | tail -n 1)"
rm -f "$TMP"

if [ -n "$restriction" ]; then
  if [ "$route" = "stub" ]; then
    # shellcheck disable=SC2086
    $COMPOSE exec -T $TOKENS portal-eu python - turn < "$SCRIPT" | tr -d '\r' || code=1
  else
    echo "skip  ARS-08: llm-gateway-eu runs LOCAL_ROUTE=${route:-?}; start with IFP_LOCAL_ROUTE=stub to run it"
  fi
  # shellcheck disable=SC2086
  $COMPOSE exec -T $TOKENS -e PHASE_PART=after -e "RESTRICTION_ID=$restriction" portal-eu python - run \
    < "$SCRIPT" | tr -d '\r' || code=1
else
  echo "FAIL  no restriction was added: lift, erasure and ARS-08 not run"
  code=1
fi

# ACL-07: an answer naming a client person; its audit payloads hold no name in clear. ACL-08 (with
# ACL08=1 only, irreversible on this stack): the contact's key destroyed, the answer unreadable.
if [ "${route:-}" = "stub" ]; then
  CLARA="$(signin clara.client)" || { echo "FAIL  clara.client could not sign in"; code=1; }
  TMP="$(mktemp)"
  # shellcheck disable=SC2086
  $COMPOSE exec -T -e "CLARA=$CLARA" portal-eu python - client < "$SCRIPT" | tr -d '\r' | tee "$TMP" || code=1
  turn_id="$(sed -n 's/^TURN \(trn_[0-9a-f]\{32\}\)$/\1/p' "$TMP" | tail -n 1)"
  rm -f "$TMP"
  owner="$($COMPOSE exec -T audit-service-eu printenv IFP_PW_AUDIT_OWNER | tr -d '\r')"
  clear="$($COMPOSE exec -T -e "PGPASSWORD=$owner" audit-db-eu pg_dump -h 127.0.0.1 -U audit_owner -d audit \
    --data-only --schema aud 2>/dev/null | grep -c -e 'Maja Lindqvist' -e 'Lindqvist Pension Trust')"
  if [ -n "$turn_id" ] && [ "${clear:-1}" = "0" ]; then
    echo "ok    ACL-07: no column of the audit database holds the client's or the contact's name in clear"
  else
    echo "FAIL  ACL-07: names in clear in the audit database: ${clear:-?} (turn ${turn_id:-none})"
    code=1
  fi
  if [ "${ACL08:-0}" = "1" ] && [ -n "$turn_id" ]; then
    # shellcheck disable=SC2086
    $COMPOSE exec -T $TOKENS -e "CLARA=$CLARA" -e "TURN_ID=$turn_id" portal-eu python - erase-contact \
      < "$SCRIPT" | tr -d '\r' || code=1
  else
    echo "skip  ACL-08: destroys the key of CCT-EU-0001 for good; run with ACL08=1 on a stack you can reset"
  fi
else
  echo "skip  ACL-07, ACL-08: need the stub model (IFP_LOCAL_ROUTE=stub)"
fi

# OVS-15: the portal has no network to oversight-service; only ask-service passes requests on.
if $COMPOSE exec -T portal-eu bash -c 'exec 3<>/dev/tcp/oversight-service-eu/8000' >/dev/null 2>&1; then
  echo "FAIL  OVS-15: portal-eu reaches oversight-service-eu directly"
  code=1
else
  echo "ok    OVS-15: portal-eu has no route to oversight-service-eu"
fi

password="$($COMPOSE exec -T session-service-eu printenv IFP_PW_SESSION_APP | tr -d '\r')"
left="$($COMPOSE exec -T -e "PGPASSWORD=$password" platform-db-eu psql -h 127.0.0.1 -U session_app -d session -Atc \
  "SELECT count(*) FROM ses.session WHERE kind = 'steward' AND closed_at IS NULL AND expires_at > now()" \
  | tr -d '\r')"
if [ "$left" = "0" ]; then
  echo "ok    case 16: every steward session opened by these requests is closed (ses.session)"
else
  echo "FAIL  case 16: $left steward sessions are still open"
  code=1
fi

verify="$($COMPOSE exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r')"
if printf '%s' "$verify" | grep -q '"result": *"intact"'; then
  echo "ok    audit-service-eu: python -m app.cli verify says the trail is intact"
else
  echo "FAIL  audit-service-eu: python -m app.cli verify"
  echo "      | $verify" | head -n 5
  code=1
fi

if [ "$code" -eq 0 ]; then echo "branch 31 stack check: all ok"; else echo "branch 31 stack check: FAIL"; fi
exit "$code"
