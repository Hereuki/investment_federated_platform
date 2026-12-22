# Shared helpers of the door tests. Sourced by run-tests.sh (busybox sh).
PASS=0
FAIL=0
T=/tmp/door-test
mkdir -p "$T"

ok()  { PASS=$((PASS + 1)); echo "  ok    $*"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL  $*"; }

# The Host header of the next requests. A browser sends "localhost:<port>".
HOST=""

# req <port> <method> <path> [extra header lines, separated by "|"] [body]
# Sends one raw HTTP request (so the path arrives exactly as written) and sets
# STATUS, HEADERS and BODY.
req() {
  _len=0
  if [ -n "${5:-}" ]; then _len=${#5}; fi
  {
    printf '%s %s HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n' "$2" "$3" "${HOST:-localhost:$1}"
    if [ -n "${4:-}" ]; then printf '%s\n' "$4" | tr '|' '\n' | while IFS= read -r _line; do printf '%s\r\n' "$_line"; done; fi
    printf 'Content-Length: %s\r\n\r\n%s' "$_len" "${5:-}"
    sleep 0.2
  } | nc 127.0.0.1 "$1" > "$T/resp" 2>/dev/null
  tr -d '\r' < "$T/resp" > "$T/resp.txt"
  STATUS="$(head -n 1 "$T/resp.txt" | cut -d' ' -f2)"
  HEADERS="$(sed '/^$/q' "$T/resp.txt")"
  BODY="$(sed '1,/^$/d' "$T/resp.txt")"
}

# expect <case> <want status> <port> <method> <path> [body must contain]
expect() {
  req "$3" "$4" "$5"
  if [ "$STATUS" != "$2" ]; then
    bad "$1: $4 :$3$5 gave $STATUS, wanted $2"
  elif [ -n "${6:-}" ] && ! printf '%s' "$BODY" | grep -qF -- "$6"; then
    bad "$1: $4 :$3$5 body lacks '$6' (got: $(printf '%s' "$BODY" | head -c 120))"
  else
    ok "$1: $4 :$3$5 -> $2${6:+ ($6)}"
  fi
}

# has <text> : the last BODY contains it.   hasnt <text> : it does not.
has()   { printf '%s' "$BODY" | grep -qF -- "$1"; }
hasnt() { ! has "$1"; }
# header_has <text> : the last response headers contain it (case ignored).
header_has() { printf '%s' "$HEADERS" | grep -qiF -- "$1"; }

# check <case> <what> <command...> : ok when the command succeeds.
check() {
  _case="$1"; _what="$2"; shift 2
  if "$@"; then ok "$_case: $_what"; else bad "$_case: $_what (status $STATUS; body: $(printf '%s' "$BODY" | head -c 300))"; fi
}

# wait_for <port> : until /healthz answers 200 (at most 15 s)
wait_for() {
  _i=0
  while [ $_i -lt 75 ]; do
    req "$1" GET /healthz
    if [ "$STATUS" = "200" ]; then return 0; fi
    _i=$((_i + 1)); sleep 0.2
  done
  return 1
}

finish() {
  echo
  echo "$1 tests: $PASS passed, $FAIL failed"
  [ "$FAIL" -eq 0 ]
}
