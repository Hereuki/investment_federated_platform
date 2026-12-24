#!/usr/bin/env bash
# The local model's L3 check (branch 28 feat/access-local-model), in a throw-away Compose project
# with the REAL llama.cpp server and the REAL model file (tests/local-model/compose.yaml).
#
#   sh tests/local-model/checks/l3.sh                 build, start, check, measure, remove again
#   KEEP=1 sh tests/local-model/checks/l3.sh          leave the project running at the end
#   sh tests/local-model/checks/l3.sh down            only remove the project and its images
#   MODELS_VOLUME=<volume> sh tests/local-model/checks/l3.sh    another volume holding the model
#   LLC04_PASS_MARK=0.8 LLC05_PASS_MARK_SECONDS=20 sh ...        other marks than the owner's (0.75, 30 s)
#
# Needs Docker with Compose only, and the volume the platform's model-fetch filled (default
# ifp-main_models), which is mounted read-only and never removed: it is an external volume of
# this project. Publishes no port, mounts no host folder. Everything it makes is named
# ifp-t28-local-model... and is removed at the end, by name.
#
# Steps (one line "ok", "FAIL" or "rec" each; "FIGURE" lines are the measured figures for
# docs/runbook.md; exit code 0 only when no line says FAIL):
#   0  the model volume exists and holds the fetched file (.complete)
#   1  build: python-base, the gateway image, the check runner
#   2  LLC-01 start local-llm-eu: /health 503 or no answer while the model loads, then 200;
#      the container's health "starting" then "healthy"; seconds to ready (FIGURE)
#   3  LLC-02, LLC-06, LLC-03, LLC-04, LLC-05 (llc_check.py all) while the memory is sampled
#   4  LLC-10 (L3 part) ten slice answers in a row while the memory is sampled
#   5  LLC-09 (L3 part) the file is read through a read-only mount: writing fails
#   6  LLC-07 (L3 part) from local-llm-eu: no route to the internet
#   7  LLC-08 (L3 part) from a container on another network: local-llm-eu is not reachable
#   8  memory: memory.peak of 3584 MiB, memory.events oom_kill 0, not OOM-killed, no restart
#   9  stop
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L3_PROJECT:-ifp-t28-local-model}"
export L3_PROJECT="$PROJECT"
export MODELS_VOLUME="${MODELS_VOLUME:-ifp-main_models}"
FILE=tests/local-model/compose.yaml
C="docker compose -p $PROJECT -f $FILE"
IMAGES="$PROJECT/probe $PROJECT/llm-gateway $PROJECT/python-base"
LIMIT_MIB=3584
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

down() {
  # --volumes removes the project's own volumes only; the external model volume stays.
  $C --profile test down --volumes --remove-orphans >/dev/null 2>&1
  for image in $IMAGES; do docker image rm "$image" >/dev/null 2>&1; done
  left="$(docker ps -a --filter "label=com.docker.compose.project=$PROJECT" -q | wc -l)"
  echo "removed the project $PROJECT (containers left: $left; the volume $MODELS_VOLUME is kept)"
}

if [ "${1:-}" = "down" ]; then down; exit 0; fi

failures=0
ok()   { echo "ok    $*"; }
fail() { echo "FAIL  $*"; failures=$((failures + 1)); }
rec()  { echo "rec   $*"; }
step() { echo; echo "== $*"; }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else fail "$what"; fi; }
runner() {   # runner <service> <phase>: llc_check.py in a new runner container
  $C --progress quiet --profile test run --rm --no-deps -T "$1" python /opt/llc/llc_check.py "$2"
}
llm_id() { $C ps -q local-llm-eu 2>/dev/null | head -n 1; }
sample_memory() {   # sample_memory <file>: memory.current every 2 s until the file .stop exists
  local out="$1" id
  id="$(llm_id)"
  while [ ! -f "$out.stop" ]; do
    docker exec "$id" cat /sys/fs/cgroup/memory.current 2>/dev/null >> "$out"
    sleep 2
  done
}
collect() {   # collect <log>: count FAIL lines, keep FIGURE lines
  failures=$((failures + $(grep -c '^FAIL' "$1")))
  grep '^FIGURE ' "$1" >> "$TMP/figures" || true
}

step "0 the model volume"
if ! docker volume inspect "$MODELS_VOLUME" >/dev/null 2>&1; then
  echo "FAIL  the volume $MODELS_VOLUME does not exist: start the platform once (model-fetch fills it) or set MODELS_VOLUME"
  exit 1
fi
ok "the volume $MODELS_VOLUME exists"
check "it holds the fetched model file and .complete (read-only look)" \
  $C run --rm --no-deps -T --entrypoint sh local-llm-eu -c \
  'test -f /models/.complete && test -r /models/llm/Qwen3-4B-Q4_K_M.gguf'

step "1 build"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL  the images build"; exit 1; fi
ok "the images are built"

step "2 LLC-01 start: healthy only once the model is loaded"
started="$(date +%s)"
$C --progress quiet up -d local-llm-eu || { echo "FAIL  local-llm-eu starts"; $C logs --tail 40 local-llm-eu; [ "${KEEP:-0}" = 1 ] || down; exit 1; }
runner probe loading | tee "$TMP/loading"
collect "$TMP/loading"
id="$(llm_id)"; seen=""; n=0
while [ "$n" -lt 600 ]; do
  health="$(docker inspect -f '{{.State.Health.Status}}' "$id" 2>/dev/null)"
  case " $seen " in *" $health "*) ;; *) seen="$seen $health";; esac
  [ "$health" = healthy ] && break
  n=$((n + 1)); sleep 1
done
check "LLC-01 the container's health went:$seen" sh -c "[ '$health' = healthy ]"
echo "FIGURE llc01_seconds_to_healthy $(( $(date +%s) - started ))" | tee -a "$TMP/figures"
rec "local-llm-eu idle with the model loaded: $(( $(docker exec "$id" cat /sys/fs/cgroup/memory.current) / 1048576 )) MiB"

step "3 LLC-02, LLC-06, LLC-03, LLC-04, LLC-05 (the memory is sampled meanwhile)"
sample_memory "$TMP/mem" & sampler=$!
runner probe all | tee "$TMP/all"
collect "$TMP/all"

step "4 LLC-10 (L3 part) ten slice answers in a row"
runner probe ten | tee "$TMP/ten"
collect "$TMP/ten"
touch "$TMP/mem.stop"; wait "$sampler" 2>/dev/null
highest="$(sort -n "$TMP/mem" | tail -n 1)"
echo "FIGURE llc10_memory_highest_sampled_mib $(( ${highest:-0} / 1048576 ))" | tee -a "$TMP/figures"

step "5 LLC-09 (L3 part) the model file cannot be written"
check "LLC-09 writing into /models fails (read-only mount)" sh -c "! docker exec '$id' sh -c 'touch /models/llm/.llc09' 2>/dev/null"
check "LLC-09 docker inspect: /models is mounted read-only from $MODELS_VOLUME" sh -c \
  "docker inspect -f '{{range .Mounts}}{{if eq .Destination \"/models\"}}{{.Name}} {{.RW}}{{end}}{{end}}' '$id' | grep -qx '$MODELS_VOLUME false'"

step "6 LLC-07 (L3 part) no route from the model to the internet"
check "LLC-07 local-llm-eu cannot reach huggingface.co:443" sh -c \
  "! docker exec '$id' curl -sS -m 5 -o /dev/null https://huggingface.co/ 2>/dev/null"

step "7 LLC-08 (L3 part) no route to the model from another network"
runner outsider chat > "$TMP/outsider" 2>&1
check "LLC-08 a chat request from another network gets no answer" grep -q '^FAIL  LLC-02' "$TMP/outsider"

step "8 memory against the limit of $LIMIT_MIB MiB"
peak="$(docker exec "$id" cat /sys/fs/cgroup/memory.peak 2>/dev/null)"
events="$(docker exec "$id" cat /sys/fs/cgroup/memory.events 2>/dev/null | tr '\n' ' ')"
oom_kills="$(printf '%s' "$events" | sed -n 's/.*oom_kill \([0-9]*\).*/\1/p')"
at_limit="$(printf '%s' "$events" | sed -n 's/.*max \([0-9]*\).*/\1/p')"
state="$(docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' "$id")"
echo "FIGURE llc10_memory_peak_mib $(( ${peak:-0} / 1048576 ))" | tee -a "$TMP/figures"
check "LLC-10 peak $(( ${peak:-0} / 1048576 )) of $LIMIT_MIB MiB (page cache of the model file included; at the limit ${at_limit:-?} times); oom_kill ${oom_kills:-?}; OOM-killed, restarts: $state" \
  test "${peak:-0}" -gt 0 -a "${oom_kills:-1}" = 0 -a "$state" = "false 0"

step "9 stop"
check "local-llm-eu stops within its grace period" sh -c "$C stop local-llm-eu >/dev/null 2>&1"
rec "exit code of local-llm-eu: $(docker inspect -f '{{.State.ExitCode}}' "$id")"

echo
echo "== figures (for docs/runbook.md)"
cat "$TMP/figures" 2>/dev/null
echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "local model L3: no FAIL"; exit 0; fi
echo "local model L3: $failures FAIL"
exit 1
