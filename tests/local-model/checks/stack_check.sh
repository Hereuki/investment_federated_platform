#!/usr/bin/env bash
# The local model's L4 cases (branch 28 feat/access-local-model) on a RUNNING platform, cell EU.
# The merge gate runs it twice: once with the default route and once with the stub.
#
#   docker compose up --build -d                               (default: IFP_LOCAL_ROUTE=llama)
#   sh tests/local-model/checks/stack_check.sh
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d          (the stub; the model may be idle)
#   sh tests/local-model/checks/stack_check.sh
#
#   COMPOSE="docker compose -p ifp-main" sh tests/local-model/checks/stack_check.sh
#   SKIP_DOWN=1 ...      leave out LLC-11 / LLC-12's stop of local-llm-eu (nothing is stopped)
#   SKIP_TEN=1 ...       leave out LLC-10's ten turns (about ten answer times)
#
# The route is read from llm-gateway-eu (LOCAL_ROUTE). It changes nothing but what turns change,
# and for LLC-11 (llama) or LLC-12 (stub) it stops local-llm-eu and starts it again (llama: then
# waits until it is healthy again, at most 10 minutes). Steps:
#
#   1  both routes: LLC-13 the running container's image is the digest of the Compose file;
#      LLC-09 local-llm-eu (and local-llm-us, if it runs: EU-only scope) mount the volume
#      models read-only and cannot write into it; LLC-07 from local-llm-eu no route to the
#      internet, serving-db-eu or local-llm-us; LLC-08 from agent-risk-m001-eu, query-api-eu,
#      portal-eu and embedding-eu no route to local-llm-eu:8000; the welcome banner's local
#      model line
#   2  llama: LLC-01 local-llm-eu healthy and the gateway's /readyz local_route true; LLC-02 and
#      LLC-06 a chat request from llm-gateway-eu (the only caller): the chat shape, no reasoning
#      block, no thinking-style start
#   3  llama: LLM-32, ARK-12, LLC-14, LLC-05 one slice turn through ask-service (checks/
#      stack_llc.py llama), and the agent runtime's own slice check with the real model
#      (agents/_runtime/checks/slice_check.sh)
#   4  llama: LLC-10 ten slice turns in a row, LLC-05 each within the owner's mark (30 s, or
#      LLC05_PASS_MARK_SECONDS; the first turn of step 3 is reported, not judged); memory.peak of local-llm-eu against 3584 MiB,
#      oom_kill 0, no restart (FIGUREs)
#   5  llama: LLC-11 stop local-llm-eu; a walled turn fails and goes nowhere else; start again
#   6  stub: LLC-12 /readyz local_route true; stop local-llm-eu; the slice turn is answered by
#      the stub and /readyz stays ready; start it again
#
# One line "ok", "xfail", "rec" or "FAIL" per check; "FIGURE" lines for docs/runbook.md; exit
# code 0 only when no line says FAIL.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
# start_again <service>: start the stopped container with docker start. "docker compose start"
# refuses every service of this project ("no such service: image-<name>", Compose v5): each one
# depends on its image builder, which has scale 0.
start_again() { docker start "$($COMPOSE ps -a -q "$1" | head -n 1)" >/dev/null 2>&1; }
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
rec()  { echo "rec   $*"; }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
cid() { $COMPOSE ps -q "$1" 2>/dev/null | head -n 1; }
collect() { failures=$((failures + $(grep -c '^FAIL' "$1"))); grep '^FIGURE ' "$1" >> "$TMP/figures" || true; }

# The turn script: ask-service's slice check without its main block, then stack_llc.py.
{ sed '/^if __name__ == "__main__":/,$d' "$root/services/ask-service/checks/slice_check.py"
  cat "$here/stack_llc.py"; } > "$TMP/llc.py"
person() { $COMPOSE exec -T portal-eu python - signin < "$root/services/ask-service/checks/slice_check.py" | tr -d '\r'; }
turns() { $COMPOSE exec -T -e "PERSON_TOKEN=$PERSON" -e "LLC05_PASS_MARK_SECONDS=${LLC05_PASS_MARK_SECONDS:-30}" portal-eu python - "$1" < "$TMP/llc.py" | tr -d '\r'; }
wait_healthy() {   # wait_healthy <service> <seconds>
  local id status n=0
  id="$(cid "$1")"
  while [ "$n" -lt "$2" ]; do
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$id" 2>/dev/null)"
    [ "$status" = healthy ] && return 0
    n=$((n + 2)); sleep 2
  done
  return 1
}
readyz_local() { $COMPOSE exec -T llm-gateway-eu python -c \
  "import httpx; print(httpx.get('http://127.0.0.1:8000/readyz', timeout=10).json()['checks']['local_route'])" 2>/dev/null | tr -d '\r'; }
reach() {   # reach <from service> <host> <port>: exit 0 when a TCP connection is made
  $COMPOSE exec -T "$1" bash -c "exec 3<>/dev/tcp/$2/$3" >/dev/null 2>&1
}

route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
case "$route" in
  llama|stub) ok "llm-gateway-eu runs LOCAL_ROUTE=$route" ;;
  *) echo "FAIL  llm-gateway-eu is not running or LOCAL_ROUTE is '${route:-?}'"; exit 1 ;;
esac
PERSON="$(person)" || { echo "FAIL  rob.risk could not sign in: $PERSON"; exit 1; }
ok "rob.risk signed in through ifp-portal-eu"

step "1 both routes: image, volume, networks, banner"
eu="$(cid local-llm-eu)"; us="$(cid local-llm-us)"
want="$($COMPOSE config --format json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["local-llm-eu"]["image"])' 2>/dev/null \
  || sed -n 's/^    image: "\(ghcr.io\/ggml-org\/llama.cpp[^"]*\)"$/\1/p' "$root/deploy/compose/cell-eu.yaml" | head -n 1)"
if [ -z "$eu" ]; then
  if [ "$route" = stub ]; then rec "local-llm-eu is not running (allowed with the stub: LLC-12)"; else bad "local-llm-eu is not running"; fi
else
  running="$(docker inspect -f '{{.Config.Image}}' "$eu")"
  check "LLC-13 local-llm-eu runs $running, the digest of the Compose file" sh -c \
    "[ '$running' = '$want' ] && printf '%s' '$running' | grep -Eq '@sha256:[0-9a-f]{64}$'"
  check "LLC-09 local-llm-eu mounts the volume models read-only" sh -c \
    "docker inspect -f '{{range .Mounts}}{{if eq .Destination \"/models\"}}{{.RW}} {{.Name}}{{end}}{{end}}' '$eu' | grep -Eq '^false .*models$'"
  check "LLC-09 local-llm-eu cannot write into /models" sh -c "! docker exec '$eu' sh -c 'touch /models/llm/.llc09' 2>/dev/null"
  check "LLC-07 from local-llm-eu: no route to the internet (huggingface.co:443)" sh -c \
    "! docker exec '$eu' curl -sS -m 5 -o /dev/null https://huggingface.co/ 2>/dev/null"
  for target in serving-db-eu:5432 local-llm-us:8000 query-api-eu:8000; do
    check "LLC-07 from local-llm-eu: no route to $target" sh -c \
      "! docker exec '$eu' curl -sS -m 5 -o /dev/null http://$target/ 2>/dev/null"
  done
fi
if [ -n "$us" ]; then
  check "LLC-09 local-llm-us mounts the same volume read-only" sh -c \
    "[ \"\$(docker inspect -f '{{range .Mounts}}{{if eq .Destination \"/models\"}}{{.Name}} {{.RW}}{{end}}{{end}}' '$us')\" = \"\$(docker inspect -f '{{range .Mounts}}{{if eq .Destination \"/models\"}}{{.Name}} {{.RW}}{{end}}{{end}}' '$eu')\" ]"
else
  echo "xfail LLC-09 local-llm-us is not running: EU-only scope (the cell template defines it like EU's)"
fi
for from in agent-risk-m001-eu query-api-eu portal-eu embedding-eu; do
  if reach "$from" local-llm-eu 8000; then bad "LLC-08 from $from: local-llm-eu:8000 answers"
  else ok "LLC-08 from $from: no route to local-llm-eu:8000"; fi
done
banner="$(docker logs "$($COMPOSE ps -a -q welcome)" 2>/dev/null | tr -d '\r' | grep 'Model routes:')"
if [ "$route" = llama ]; then
  check "the banner: '$(echo $banner)' says local model: ready" sh -c "printf '%s' \"\$1\" | grep -q 'local model: ready'" _ "$banner"
else
  check "the banner: '$(echo $banner)' says the stub" sh -c "printf '%s' \"\$1\" | grep -q 'local model: stub'" _ "$banner"
fi

if [ "$route" = llama ]; then
  step "2 llama: LLC-01, LLC-02, LLC-06"
  check "LLC-01 local-llm-eu is healthy" wait_healthy local-llm-eu 10
  check "LLC-01 the gateway's /readyz says local_route true" test "$(readyz_local)" = True
  $COMPOSE exec -T llm-gateway-eu python - <<'EOF' | tr -d '\r' | tee "$TMP/chat"
import json, re, time, httpx
body = {"model": "Qwen3-4B-Q4_K_M", "max_tokens": 64, "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "system", "content": "You are a helpful assistant."},
                     {"role": "user", "content": "Name three colours."}]}
started = time.monotonic()
answer = httpx.post("http://local-llm-eu:8000/v1/chat/completions", json=body, timeout=300).json()
message = answer["choices"][0]["message"]
content = message.get("content") or ""
shape = answer.get("object") == "chat.completion" and message.get("role") == "assistant" and isinstance(content, str)
print(("ok   " if shape else "FAIL ") + f" LLC-02 a chat request from llm-gateway-eu: the chat shape ({time.monotonic() - started:.1f} s): {content[:60]!r}")
signs = [s for s, bad in (("reasoning_content", bool(message.get("reasoning_content"))),
                          ("think tag", "think>" in content),
                          ("thinking-style start", bool(re.match(r"\s*(okay|ok|alright|hmm|let me|the user)\b", content, re.I))))
         if bad]
print(("ok   " if not signs else "FAIL ") + f" LLC-06 thinking off: no reasoning block, no think tag, no thinking-style start {signs or ''}")
EOF
  collect "$TMP/chat"

  step "3 llama: LLM-32, ARK-12, LLC-14, LLC-05: the slice question with the real model"
  turns llama | tee "$TMP/llama"
  collect "$TMP/llama"
  sh "$root/agents/_runtime/checks/slice_check.sh" | tee "$TMP/runtime"
  collect "$TMP/runtime"

  if [ "${SKIP_TEN:-0}" != 1 ]; then
    step "4 llama: LLC-10 ten turns in a row, then the memory of local-llm-eu"
    turns ten | tee "$TMP/ten"
    collect "$TMP/ten"
    eu="$(cid local-llm-eu)"
    peak="$(docker exec "$eu" cat /sys/fs/cgroup/memory.peak 2>/dev/null)"
    current="$(docker exec "$eu" cat /sys/fs/cgroup/memory.current 2>/dev/null)"
    events="$(docker exec "$eu" cat /sys/fs/cgroup/memory.events 2>/dev/null | tr '\n' ' ')"
    oom_kills="$(printf '%s' "$events" | sed -n 's/.*oom_kill \([0-9]*\).*/\1/p')"
    at_limit="$(printf '%s' "$events" | sed -n 's/.*max \([0-9]*\).*/\1/p')"
    state="$(docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' "$eu")"
    echo "FIGURE llc10_stack_memory_peak_mib $(( ${peak:-0} / 1048576 ))" | tee -a "$TMP/figures"
    echo "FIGURE llc10_stack_memory_after_mib $(( ${current:-0} / 1048576 ))" | tee -a "$TMP/figures"
    check "LLC-10 local-llm-eu: peak $(( ${peak:-0} / 1048576 )) of 3584 MiB (page cache included; at the limit ${at_limit:-?} times); oom_kill ${oom_kills:-?}; OOM-killed, restarts: $state" \
      test "${peak:-0}" -gt 0 -a "${oom_kills:-1}" = 0 -a "$state" = "false 0"
  fi

  if [ "${SKIP_DOWN:-0}" != 1 ]; then
    step "5 llama: LLC-11 local-llm-eu stopped"
    $COMPOSE stop local-llm-eu >/dev/null 2>&1
    turns down | tee "$TMP/down"
    collect "$TMP/down"
    start_again local-llm-eu
    check "local-llm-eu is healthy again (at most 10 minutes)" wait_healthy local-llm-eu 600
  fi
else
  step "6 stub: LLC-12 the model may be absent or idle"
  check "LLC-12 the gateway's /readyz says local_route true with the stub" test "$(readyz_local)" = True
  if [ "${SKIP_DOWN:-0}" != 1 ] && [ -n "$(cid local-llm-eu)" ]; then
    $COMPOSE stop local-llm-eu >/dev/null 2>&1
    rec "local-llm-eu stopped"
  fi
  turns stub | tee "$TMP/stub"
  collect "$TMP/stub"
  check "LLC-12 /readyz still says local_route true" test "$(readyz_local)" = True
  if [ "${SKIP_DOWN:-0}" != 1 ]; then start_again local-llm-eu; rec "local-llm-eu started again"; fi
fi

echo
echo "== figures (for docs/runbook.md)"
cat "$TMP/figures" 2>/dev/null
echo
if [ "$failures" -eq 0 ]; then echo "local model stack check ($route): no FAIL"; exit 0; fi
echo "local model stack check ($route): $failures FAIL"
exit 1
