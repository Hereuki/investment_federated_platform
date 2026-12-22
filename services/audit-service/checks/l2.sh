#!/bin/sh
# The L2 tests of audit-service and audit-anchor, from nothing to nothing.
#
#   sh services/audit-service/checks/l2.sh
#
# Needs Docker and a POSIX shell (Linux, macOS, Git Bash, WSL). The platform does not have to
# run and nothing of it is touched: the script builds its own base image (b10-python-base)
# and its own Compose project (b10-audit, services/audit-service/compose.test.yaml) and
# removes both at the end, with their volumes and images. About 10 minutes.
#
#   1  start         everything is built and turns healthy; two instances of audit-service
#                    started at the same moment applied each migration file once (AUD-21);
#                    the health check of the database is healthy (DBA-03)
#   2  tests         the pytest cases of services/audit-service/tests in the test runner;
#                    then the memory counters of both instances of audit-service (160 MiB,
#                    no swap): no kill for lack of memory, and the highest use
#   3  command line  docker compose exec audit-service python -m app.cli verify / head (AUD-19)
#   4  slice check   checks/stack.sh against this project: twice where every check holds,
#                    four times where one cannot hold (it must say FAIL and why)
#   5  db restart    audit-db is restarted on its volume: the first-start scripts do not run
#                    again, no event is lost, an event can be written, verify says intact (DBA-02)
#   6  anchor down   audit-anchor is stopped: events are still accepted, /readyz reports
#                    anchor false; both instances are killed with an event that has no anchor;
#                    verify says intact at first and anchor_lag after the period; the next
#                    start anchors the event
#   7  crash         both instances are killed after audit-anchor acknowledged a line and
#                    before the row was committed: verify says intact while the line is
#                    younger than 30 seconds, anchor_missing after that; the next start
#                    writes the missing row (log line anchor_repaired) and verify says intact
#
# Settings (environment variables):
#   PARTS       which parts to run. Default: "1 2 3 4 5 6 7". Part 1 is always run.
#   KEEP        1 leaves the project up and the images in place at the end. Default: 0
#   PROJECT     the Compose project name. Default: b10-audit
#   BASE_IMAGE  the name the script gives its base image. Default: b10-python-base
#               (two runs side by side on one machine need two names each)
#
# Exit code 0 when every check holds, 1 otherwise.

set -u

cd "$(dirname "$0")/../../.." || exit 1

# Git Bash would turn "/app" in an argument into a Windows path.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

PARTS=${PARTS:-1 2 3 4 5 6 7}
KEEP=${KEEP:-0}
PROJECT=${PROJECT:-b10-audit}
BASE_IMAGE=${BASE_IMAGE:-b10-python-base}
export B10_BASE_IMAGE="$BASE_IMAGE"
FILE=services/audit-service/compose.test.yaml
DC="docker compose -p $PROJECT -f $FILE --profile test"
CRASH=${PROJECT}-crash-step
STEPS=/app/tests/l2_steps.py

failed=0
ok() { printf 'ok    %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; failed=$((failed + 1)); }
note() { printf '      %s\n' "$1"; }
title() { printf '\n== %s\n' "$1"; }
wants() { case " $PARTS " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }
value() { printf '%s\n' "$1" | tr -d '\r' | sed -n "s/^$2=//p" | head -n 1; }
last() { printf '%s\n' "$1" | tr -d '\r' | sed '/^[[:space:]]*$/d' | tail -n 1; }

cleanup() {
    docker rm -f "$CRASH" >/dev/null 2>&1
    [ "$KEEP" = "1" ] && return
    $DC down --volumes --rmi local --remove-orphans >/dev/null 2>&1
    docker image rm "$BASE_IMAGE" >/dev/null 2>&1
}
trap cleanup EXIT
trap 'exit 1' INT TERM

# step <name>: one step of tests/l2_steps.py in a test runner container (output and errors).
step() { $DC run --rm --no-deps -T tests python "$STEPS" "$1" 2>&1; }

# verify_here: the command line in a test runner container, for the time audit-service is
# down. Prints the findings and the summary; the exit code is the one of the command.
verify_here() { $DC run --rm --no-deps -T tests python -m app.cli verify 2>/dev/null; }

# expect_verify <what> <exit code> <text the output must hold>
expect_verify() {
    out=$(verify_here)
    code=$?
    case "$out" in
    *"$3"*) found=1 ;;
    *) found=0 ;;
    esac
    if [ "$code" = "$2" ] && [ "$found" = "1" ]; then
        ok "$1: exit code $code, $(last "$out")"
        # The findings themselves, when there are any.
        [ "$code" = "0" ] || printf '%s\n' "$out" | tr -d '\r' | sed '$d' | sed 's/^/      /'
    else
        fail "$1: expected exit code $2 and $3, got exit code $code"
        printf '%s\n' "$out" | head -n 10 | sed 's/^/      /'
    fi
}

logs_count() { $DC logs --no-log-prefix audit-service audit-service-b 2>/dev/null | grep -c "$1"; }

# ---------------------------------------------------------------- 1: start

title "1 start"
if docker build -q -f deploy/images/python-base/Dockerfile -t "$BASE_IMAGE" . >/dev/null; then
    ok "base image built"
else
    fail "base image not built"
    exit 1
fi
if $DC up -d --build --wait audit-service audit-service-b ask-service session-service >/dev/null 2>&1; then
    ok "audit-db, audit-anchor (64 MiB, no swap) and two instances of audit-service (160 MiB, no swap) are healthy"
else
    fail "the project did not turn healthy"
    $DC ps -a
    exit 1
fi
applied=$(logs_count '"event": "migration_applied"')
done_lines=$(logs_count '"event": "migrations_done"')
files=$(ls services/audit-service/migrations/*.sql | wc -l | tr -d ' ')
if [ "$applied" = "$files" ] && [ "$done_lines" = "2" ]; then
    ok "AUD-21 two instances started at once: $files migration file(s), applied $applied time(s) in all, both instances finished"
else
    fail "AUD-21 migrations: $files file(s), 'migration_applied' logged $applied time(s), 'migrations_done' $done_lines time(s)"
fi
health=$(docker inspect --format '{{.State.Health.Status}}' "${PROJECT}-audit-db-1" 2>/dev/null)
if [ "$health" = "healthy" ]; then
    ok "DBA-03 the health check of audit-db (pg_isready) is healthy"
else
    fail "DBA-03 the health check of audit-db says: $health"
fi

# ---------------------------------------------------------------- 2: tests

if wants 2; then
    title "2 tests"
    out=$($DC run --rm -T tests 2>&1)
    code=$?
    if [ "$code" = "0" ]; then
        ok "pytest in the test runner: $(last "$out")"
    else
        fail "pytest in the test runner ended with exit code $code: $(last "$out")"
        printf '%s\n' "$out" | tail -n 60
    fi
    # The tests posted three events of the largest size at once. On a host without swap that
    # ended the service before requests of that size were worked on one at a time.
    for one in audit-service audit-service-b; do
        peak=$($DC exec -T "$one" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')
        kills=$($DC exec -T "$one" sed -n 's/^oom_kill //p' /sys/fs/cgroup/memory.events 2>/dev/null | tr -d '\r')
        swap=$($DC exec -T "$one" cat /sys/fs/cgroup/memory.swap.max 2>/dev/null | tr -d '\r')
        killed=$(docker inspect --format '{{.State.OOMKilled}}' "${PROJECT}-${one}-1" 2>/dev/null)
        if [ -n "$peak" ] && [ "$kills" = "0" ] && [ "$killed" = "false" ] && [ "$swap" = "0" ]; then
            ok "$one after the tests: highest memory use $((peak / 1048576)) MiB of 160, swap allowed $swap, kills for lack of memory 0"
        else
            fail "$one after the tests: memory.peak '$peak', oom_kill '$kills', OOMKilled '$killed', memory.swap.max '$swap'"
        fi
    done
fi

# ---------------------------------------------------------------- 3: command line

if wants 3; then
    title "3 command line"
    out=$($DC exec -T audit-service python -m app.cli verify 2>/dev/null)
    code=$?
    case "$(last "$out")" in
    *'"result": "intact"'*) intact=1 ;;
    *) intact=0 ;;
    esac
    if [ "$code" = "0" ] && [ "$intact" = "1" ]; then
        ok "AUD-19 docker compose exec audit-service python -m app.cli verify: exit code 0, $(last "$out")"
    else
        fail "AUD-19 verify inside audit-service: exit code $code, $(last "$out")"
    fi
    out=$($DC exec -T audit-service python -m app.cli head 2>/dev/null)
    code=$?
    case "$out" in
    *'"seq": '*'"hash": "'*'"anchor": {'*) shape=1 ;;
    *) shape=0 ;;
    esac
    if [ "$code" = "0" ] && [ "$shape" = "1" ]; then
        ok "AUD-19 docker compose exec audit-service python -m app.cli head: $(last "$out")"
    else
        fail "AUD-19 head inside audit-service: exit code $code, $(last "$out")"
    fi
    $DC exec -T audit-service python -m app.cli nonsense >/dev/null 2>&1
    code=$?
    if [ "$code" = "2" ]; then
        ok "an unknown command ends with exit code 2"
    else
        fail "an unknown command ended with exit code $code, not 2"
    fi
fi

# ---------------------------------------------------------------- 4: slice check

if wants 4; then
    title "4 slice check (checks/stack.sh against this project)"
    # slice <what> <exit code> <number of ok lines> <text the output must hold> [NAME=value ...]
    slice() {
        what=$1
        want_code=$2
        want_oks=$3
        want_text=$4
        shift 4
        out=$(env COMPOSE="$DC" AUDIT_SERVICE=audit-service ASK_SERVICE=ask-service SESSION_SERVICE=session-service \
            ANCHOR_WAIT_SECONDS=60 "$@" sh services/audit-service/checks/stack.sh 2>&1)
        code=$?
        oks=$(printf '%s\n' "$out" | grep -c '^ok ')
        case "$out" in
        *"$want_text"*) found=1 ;;
        *) found=0 ;;
        esac
        if [ "$code" = "$want_code" ] && [ "$oks" = "$want_oks" ] && [ "$found" = "1" ]; then
            ok "stack.sh $what: exit code $code, $oks of 4 lines ok"
        else
            fail "stack.sh $what: exit code $code, $oks of 4 lines ok; expected exit code $want_code, $want_oks lines ok and the text: $want_text"
        fi
        printf '%s\n' "$out" | tr -d '\r' | sed '/^[[:space:]]*$/d' | cut -c1-230 | sed 's/^/      /'
    }
    slice "inside the running containers" 0 4 "All checks hold." VIA=exec
    slice "in one-off containers" 0 4 "All checks hold." VIA=run
    # The same script must say FAIL, and why, when a check does not hold.
    slice "with a wall scope that is not registered" 1 2 "does not register the wall scope eu-none" WALL_SCOPE=eu-none
    slice "with a caller that may not write question.received" 1 2 "question.received was refused: 403" ASK_SERVICE=session-service
    slice "with a signer that holds no session key" 1 2 "gave no session token" SESSION_SERVICE=ask-service
    $DC stop audit-anchor >/dev/null 2>&1
    slice "while audit-anchor is stopped" 1 2 "audit-anchor could not be asked" ANCHOR_WAIT_SECONDS=5
    $DC start audit-anchor >/dev/null 2>&1
    $DC up -d --wait --no-deps audit-anchor >/dev/null 2>&1
    out=$(step anchored)
    [ -n "$(value "$out" seq)" ] || fail "after the return of audit-anchor the events were not anchored: $(last "$out")"
fi

# ---------------------------------------------------------------- 5: db restart

if wants 5; then
    title "5 db restart (DBA-02)"
    step anchored >/dev/null
    before=$(step count)
    $DC restart audit-db >/dev/null 2>&1
    $DC up -d --wait --no-deps audit-db >/dev/null 2>&1
    first_starts=$($DC logs --no-log-prefix audit-db 2>/dev/null | grep -c 'first start (audit) finished')
    if [ "$first_starts" = "1" ]; then
        ok "DBA-02 the first-start scripts ran once, not again after the restart"
    else
        fail "DBA-02 'first start (audit) finished' is in the log of audit-db $first_starts time(s)"
    fi
    after=$(step count)
    if [ -n "$(value "$before" events)" ] && [ "$(value "$before" events)" = "$(value "$after" events)" ] &&
        [ "$(value "$before" head)" = "$(value "$after" head)" ]; then
        ok "DBA-02 the same $(value "$after" events) events and the same last hash after the restart"
    else
        fail "DBA-02 before the restart: $(last "$before"); after: $(last "$after")"
    fi
    out=$(step write)
    if [ -n "$(value "$out" seq)" ]; then
        ok "audit-service writes again after the restart of its database without a restart of its own: position $(value "$out" seq)"
    else
        fail "no event could be written after the restart of audit-db: $(last "$out")"
    fi
    step anchored >/dev/null
    expect_verify "DBA-02 verify after the restart" 0 '"result": "intact"'
fi

# ---------------------------------------------------------------- 6: anchor down

if wants 6; then
    title "6 anchor down (contract case 31), then both instances killed"
    step anchored >/dev/null
    $DC stop audit-anchor >/dev/null 2>&1
    out=$(step write)
    lost_seq=$(value "$out" seq)
    if [ -n "$lost_seq" ]; then
        ok "with audit-anchor stopped an event is still accepted: position $lost_seq"
    else
        fail "with audit-anchor stopped the event was refused: $(last "$out")"
    fi
    out=$(step not-ready)
    if [ "$(value "$out" anchor)" = "false" ]; then
        ok "/readyz answers 503 with anchor false (after $(value "$out" waited) s)"
    else
        fail "/readyz did not report anchor false: $(last "$out")"
    fi
    $DC kill audit-service audit-service-b >/dev/null 2>&1
    killed_at=$(date +%s)
    $DC start audit-anchor >/dev/null 2>&1
    $DC up -d --wait --no-deps audit-anchor >/dev/null 2>&1
    expect_verify "event without anchor, audit-service dead, at once" 0 '"result": "intact"'
    # The period is 2 seconds here; verify allows 30 more.
    wait_for=$((40 - ($(date +%s) - killed_at)))
    [ "$wait_for" -gt 0 ] && sleep "$wait_for"
    expect_verify "the same after the anchor period" 1 '"finding": "anchor_lag", "anchor_reachable": true'
    $DC up -d --wait --no-deps audit-service audit-service-b >/dev/null 2>&1
    out=$(step anchored)
    if [ -n "$(value "$out" seq)" ] && [ "$(value "$out" seq)" -ge "${lost_seq:-0}" ]; then
        ok "the next start anchors the event: newest anchor at position $(value "$out" seq)"
    else
        fail "the event was not anchored after the next start: $(last "$out")"
    fi
    expect_verify "verify after the next start" 0 '"result": "intact"'
fi

# ---------------------------------------------------------------- 7: crash

if wants 7; then
    title "7 crash between the acknowledged anchor line and the committed row"
    step anchored >/dev/null
    repaired_before=$(logs_count '"event": "anchor_repaired"')
    docker rm -f "$CRASH" >/dev/null 2>&1
    $DC run -d --no-deps -T --name "$CRASH" tests python "$STEPS" orphan >/dev/null 2>&1
    orphan_seq=""
    tries=0
    while [ -z "$orphan_seq" ] && [ "$tries" -lt 60 ]; do
        sleep 1
        tries=$((tries + 1))
        orphan_seq=$(value "$(docker logs "$CRASH" 2>/dev/null)" orphan_seq)
        [ "$(docker inspect --format '{{.State.Running}}' "$CRASH" 2>/dev/null)" = "true" ] || break
    done
    if [ -n "$orphan_seq" ]; then
        $DC kill audit-service audit-service-b >/dev/null 2>&1
        line_at=$(date +%s)
        docker wait "$CRASH" >/dev/null 2>&1
        ok "audit-anchor holds a line for position $orphan_seq, the database has no row for it, both instances are killed"
        expect_verify "at once (the line is younger than 30 seconds)" 0 '"result": "intact"'
        wait_for=$((36 - ($(date +%s) - line_at)))
        [ "$wait_for" -gt 0 ] && sleep "$wait_for"
        expect_verify "after 30 seconds" 1 "{\"finding\": \"anchor_missing\", \"seq\": $orphan_seq, \"missing_in\": \"anchor_table\"}"
        $DC up -d --wait --no-deps audit-service audit-service-b >/dev/null 2>&1
        step anchored >/dev/null
        repaired_after=$(logs_count '"event": "anchor_repaired"')
        if [ "$repaired_after" -gt "$repaired_before" ]; then
            ok "the next start wrote the missing row (log line anchor_repaired)"
        else
            fail "no log line anchor_repaired after the next start"
        fi
        expect_verify "verify after the next start" 0 '"result": "intact"'
    else
        fail "the state could not be made: $(last "$(docker logs "$CRASH" 2>&1)")"
        $DC up -d --wait --no-deps audit-service audit-service-b >/dev/null 2>&1
    fi
    docker rm -f "$CRASH" >/dev/null 2>&1
fi

title "result"
if [ "$failed" = "0" ]; then
    printf 'All checks hold.\n'
    exit 0
fi
printf '%s check(s) failed.\n' "$failed"
exit 1
