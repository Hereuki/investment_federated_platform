#!/usr/bin/env bash
# welcome on the RUNNING platform: the L4 cases of docs/test-plans/job-welcome.md (JWL-08 to
# JWL-12, JWL-14). JWL-13 (a door stopped before welcome runs) needs a door to be stopped, so it
# runs in the throw-away project of deploy/images/edge/checks/l3.sh. Run from the repository root
# right after the one command (before other checks, so that JWL-08 sees the console as a person
# sees it):
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d
#   sh services/welcome/checks/stack_check.sh
#   COMPOSE="docker compose -p ifp-main" sh services/welcome/checks/stack_check.sh
#
# JWL-10 runs checks/logins_check.py after the portal's scripted browser
# (portal/api/checks/browser.py) in a throw-away container of ifp/python-base in the network view
# of `edge`. It signs every printed login in and out again; nothing else is changed.
#
# One line "ok" or "FAIL" per check; exit code 0 only when every check is ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

welcome="$($COMPOSE ps -a -q welcome)"
[ -n "$welcome" ] || { echo "FAIL  no welcome container: start the platform first"; exit 1; }
project="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$welcome")"

step "JWL-12 welcome ends with exit code 0"
state=""
for _ in $(seq 1 240); do
  state="$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$welcome")"
  case "$state" in exited*|dead*) break ;; esac
  sleep 5
done
check "JWL-12 docker inspect: welcome is '$state'" [ "$state" = "exited 0" ]
$COMPOSE wait welcome >/dev/null 2>&1
waited=$?
check "JWL-12 docker compose wait welcome returns $waited" [ "$waited" = 0 ]

docker logs "$welcome" 2>/dev/null | tr -d '\r' > "$TMP/banner"       # stdout: the banner only
docker logs "$welcome" 2>&1 >/dev/null | tr -d '\r' > "$TMP/stderr"    # stderr: the JSON log lines
sed 's/^/      | /' "$TMP/banner"

step "JWL-08 welcome is the last container to finish; its text is the last block"
finished="$(docker inspect -f '{{.State.FinishedAt}}' "$welcome")"
started="$(docker inspect -f '{{.State.StartedAt}}' "$welcome")"
later="" ; before_start=""
for id in $(docker ps -aq --filter "label=com.docker.compose.project=$project" --filter status=exited); do
  [ "$id" = "${welcome:0:12}" ] && continue
  name="$(docker inspect -f '{{.Name}}' "$id" | sed 's|^/||')"
  [ "$name" = "$(docker inspect -f '{{.Name}}' "$welcome" | sed 's|^/||')" ] && continue
  end="$(docker inspect -f '{{.State.FinishedAt}}' "$id")"
  [[ "$end" > "$finished" ]] && later="$later $name"
  [[ "$end" > "$started" ]] && before_start="$before_start $name"
done
jobs="$(docker ps -aq --filter "label=com.docker.compose.project=$project" --filter status=exited | wc -l | tr -d ' ')"
check "JWL-08 of $jobs ended containers, welcome finished last (at $finished)${later:+; later:$later}" [ -z "$later" ]
check "JWL-08 welcome started only after every other job had ended (at $started)${before_start:+; still running then:$before_start}" [ -z "$before_start" ]
# What `docker compose up` (attached) shows after the banner: the lines of attached containers
# written after welcome finished. opa-<cell> is not attached (topology.yaml attach: false).
$COMPOSE config --format json > "$TMP/config.json"
pyrun() { docker run --rm -i --network none --entrypoint python ifp/python-base "$@"; }
attached="$(pyrun -c "import json,sys; s=json.load(sys.stdin)['services']; print(' '.join(n for n, v in s.items() if v.get('attach', True) and not v.get('profiles')))" < "$TMP/config.json" | tr -d '\r')"
# Housekeeping that follows any start is listed, not counted: a database's timed checkpoint
# (every 5 minutes while there are writes) and the audit trail anchoring the last events of the
# start (at most 60 seconds after them: AUDIT_ANCHOR_EVERY_SECONDS).
after=0; who=""; kept=0
for service in $attached; do
  $COMPOSE logs --no-log-prefix --since "$finished" "$service" 2>/dev/null | grep . > "$TMP/after" || true
  all="$(wc -l < "$TMP/after" | tr -d ' ')"
  grep -Ev 'LOG:  checkpoint (starting|complete)|"event": "anchor_(appended|written)"' "$TMP/after" > "$TMP/other" || true
  if [ "$service" = "${service#audit-anchor-}" ]; then :; else grep -v '"event": "http.request"' "$TMP/other" > "$TMP/o2" || true; mv "$TMP/o2" "$TMP/other"; fi
  n="$(wc -l < "$TMP/other" | tr -d ' ')"
  kept=$((kept + all - n))
  if [ "$n" -gt 0 ]; then after=$((after + n)); who="$who $service($n)"; fi
done
echo "      | after the banner, until now: $kept housekeeping lines (checkpoints, the last anchor)"
check "JWL-08 no attached container wrote a line after the banner ($(date -u +%T) now)${who:+:$who}" [ "$after" = 0 ]
check "JWL-08 the banner is one block on stdout: it starts and ends with the rule, no log line in it" \
  sh -c "head -n 1 '$TMP/banner' | grep -q '^=\{90\}$' && tail -n 1 '$TMP/banner' | grep -q '^=\{90\}$' && ! grep -q '^{' '$TMP/banner'"
check "JWL-08 the log lines are on stderr ($(grep -c '^{' "$TMP/stderr") lines: $(sed -n 's/.*"event": *"\([a-z_]*\)".*/\1/p' "$TMP/stderr" | tr '\n' ' '))" \
  sh -c "grep -q '\"event\": *\"banner\"' '$TMP/stderr'"
check "JWL-08 the banner says 8 of 8 live in each cell" grep -q '^ Views built:   EU 8 of 8 live    US 8 of 8 live$' "$TMP/banner"
check "JWL-08 the banner has the 16 demo logins" [ "$(grep -c ' demo-[a-z]*\.[a-z]* ' "$TMP/banner")" = 16 ]

step "JWL-09 every printed address answers from the host"
for url in $(grep -o 'http://localhost:[0-9]*' "$TMP/banner" | sort -u); do
  code="$(curl -s -w '%{http_code}' --max-time 10 "${url/localhost/127.0.0.1}/" > "$TMP/body.raw"; true)"
  code="$(tail -c 3 "$TMP/body.raw")"; head -c -3 "$TMP/body.raw" > "$TMP/body"
  case "$url" in
    *:8080|*:8081) check "JWL-09 $url answers $code with the web application's page" sh -c "[ '$code' = 200 ] && grep -q '<div id=\"root\">' '$TMP/body'" ;;
    *:8082) realm="$(curl -s -i --max-time 10 "http://127.0.0.1:8082/realms/ifp/account" | head -n 1 | cut -d' ' -f2 | tr -d '\r')"
            check "JWL-09 $url answers ($code at /, the door's own; the realm's pages $realm; a person is sent to /realms/ifp/... by the portal)" \
              sh -c "[ '$code' != 000 ] && [ '$realm' != 000 ] && [ '$realm' -lt 500 ]" ;;
    *) check "JWL-09 $url answers ($code)" [ "$code" != 000 ] ;;
  esac
done

step "JWL-10 every printed login signs in, in its cells, and sees the printed contexts"
edge="$($COMPOSE ps -q edge)"
cat "$root/portal/api/checks/browser.py" "$here/logins_check.py" \
  | docker run --rm -i --network "container:$edge" --read-only --user 10001:10001 --cap-drop ALL \
      --security-opt no-new-privileges:true -e BROWSER_MAP= -e BANNER_B64="$(base64 < "$TMP/banner" | tr -d '\n')" \
      --entrypoint python ifp/python-base - \
  | tr -d '\r' | tee "$TMP/logins"
[ "${PIPESTATUS[1]}" -eq 0 ] || failures=$((failures + 1))

step "JWL-11 in the Compose files"
cat > "$TMP/jwl11.py" <<'PY'
import json, sys
services = json.load(sys.stdin)["services"]
deps = services["welcome"].get("depends_on", {})
fails = 0
def say(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + what)
for door in ("edge", "api-door-eu", "api-door-us"):
    say(deps.get(door, {}).get("condition") == "service_healthy", f"JWL-11 welcome waits for {door}: {deps.get(door, {}).get('condition')}")
for job in ("first-builds-eu", "first-builds-us"):
    say(deps.get(job, {}).get("condition") == "service_completed_successfully", f"JWL-11 welcome waits for {job}: {deps.get(job, {}).get('condition')}")
jobs = [n for n, s in services.items() if (s.get("labels") or {}).get("ifp.kind") == "job" and n != "welcome" and not s.get("profiles")]
alone = [j for j in jobs if not any(j in (s.get("depends_on") or {}) for n, s in services.items() if n != j and not s.get("profiles"))]
say(not alone, f"JWL-11 every other one-shot job ({len(jobs)}) has a dependant" + (f"; none for: {', '.join(alone)}" if alone else ""))
missing = [j for j in jobs if j not in deps]
say(not missing, "JWL-11 welcome waits for every job of both cells" + (f"; not for: {', '.join(missing)}" if missing else ""))
sys.exit(1 if fails else 0)
PY
pyrun -c "$(cat "$TMP/jwl11.py")" < "$TMP/config.json" | tr -d '\r' | tee "$TMP/jwl11"
[ "${PIPESTATUS[0]}" -eq 0 ] || failures=$((failures + 1))

step "JWL-14 the same text again later"
docker logs "$welcome" 2>/dev/null | tr -d '\r' > "$TMP/again"
check "JWL-14 docker logs (stdout) of welcome prints the banner again, the same bytes" cmp -s "$TMP/banner" "$TMP/again"
$COMPOSE logs --no-log-prefix welcome 2>/dev/null | tr -d '\r' | grep -v '^{' > "$TMP/compose-logs"
check "JWL-14 docker compose logs welcome shows the same banner (log lines aside)" cmp -s "$TMP/banner" "$TMP/compose-logs"
# Started again, it prints the same text: a second run of the image, attached to the network
# `welcome` only (--no-deps: it starts nothing else), with the same settings and volumes.
# The two values Compose filled in at the start are passed again as they were.
routes="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$welcome" | grep -E '^WELCOME_(LOCAL|HOSTED)_ROUTE=' | sed 's/^/-e /' | tr '\n' ' ')"
$COMPOSE run --rm --no-deps -T $routes welcome 2>/dev/null | tr -d '\r' > "$TMP/rerun"
check "JWL-14 welcome started again prints the same text ($(wc -l < "$TMP/rerun" | tr -d ' ') lines)" cmp -s "$TMP/banner" "$TMP/rerun"

echo
if [ "$failures" -eq 0 ]; then echo "welcome on the running platform: all ok"; else echo "welcome on the running platform: $failures FAIL"; fi
exit $(( failures == 0 ? 0 : 1 ))
