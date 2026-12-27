#!/bin/sh
# The definition of done, items 10 and 13 (docs/plan/delivery-plan.md, section 7), as checks a
# person can run before a merge of branch 55. One line per check, "ok" or "FAIL"; exit code 1 if
# any check fails. Test plan: tests/compose/TESTPLAN.md, "Checks of the definition of done".
#
#   sh tools/dod_check.sh                     static checks, then the runtime checks of item 13 on
#                                             the project P (default ifp-main) if docker answers
#   P=ifp-test sh tools/dod_check.sh          another Compose project
#   DOD_STATIC_ONLY=1 sh tools/dod_check.sh   the static checks only (no docker command at all)
#
# The static checks read the files git tracks (git ls-files, git grep), so an ignored .env or a
# local tool folder on a developer's machine is not a failure: only what would be committed is.

set -u
P="${P:-ifp-main}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FAILED=0

ok() { echo "ok   $1"; }
fail() { echo "FAIL $1"; FAILED=1; }
# check <name> <matches>: ok when <matches> is empty, else FAIL with the first matches.
check() {
  if [ -z "$2" ]; then ok "$1"; else fail "$1"; printf '%s\n' "$2" | head -n 10 | sed 's/^/       /'; fi
}
tracked() { git -C "$ROOT" ls-files; }
# Lines of tracked text files that match an extended regular expression, minus excluded paths.
grep_tracked() { git -C "$ROOT" grep -nI -E -e "$1" 2>/dev/null | cut -c1-200; }

# The static checks read git: when git cannot read the repository every search would come back
# empty and pass, so that is a failure of its own and nothing static is judged.
if ! git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  echo "FAIL 10 git cannot read the repository at $ROOT: no static check judged"; echo "dod_check: some checks FAILED"; exit 1
fi

# ---- item 10: nothing forbidden is committed ---------------------------------------------

check "10 no assistant tooling, .env, .pem or .key file is tracked" \
  "$(tracked | grep -E '(^|/)\.claude/|(^|/)CLAUDE\.md$|(^|/)\.env$|\.pem$|\.key$')"

# An Anthropic API key: "sk-ant-", a kind ("api03"), then a long secret. The tests use short
# stand-ins ("sk-ant-x", "sk-ant-api03-not-a-real-key", 14 characters after the kind) and the
# fake server takes the literal "fake-key"; neither matches 20 or more characters.
check "10 no Anthropic API key" \
  "$(grep_tracked 'sk-ant-[A-Za-z0-9]+-[A-Za-z0-9_-]{20,}')"

# A private-key block starts a line with its BEGIN marker. The code that writes or checks keys
# (libs/ifp_common/ifp_common/keys.py, services/keys-init/tests) holds the marker inside a string,
# never at the start of a line, so no file needs to be excluded. With the .pem/.key check above
# this is the repository half of JKI-09 (job-keys-init.md); the image layers are not searched.
check "10 no private-key block" \
  "$(grep_tracked '^-----BEGIN ([A-Z0-9]+ )*PRIVATE KEY-----')"

# A host path: a Windows user folder (drive letter, colon, "Users", with back or forward slashes,
# also JSON-escaped), its Git Bash form (slash, c, slash, "Users"), a macOS home under "/Users".
# The patterns are written so that this file does not match itself ("U[s]ers"). Container paths
# such as the Playwright image's home under /home and URLs such as https://ifp.example/users/
# are not host paths.
check "10 no host path" \
  "$(grep_tracked '[A-Za-z]:(\\{1,2}|/)U[s]ers(\\{1,2}|/)|/c/U[s]ers/|(^|[^A-Za-z0-9._/-])/U[s]ers/[A-Za-z]')"

check "10 no personal e-mail address (a gmail.com address)" \
  "$(grep_tracked '@gmail\.com')"

# ---- item 13: Neo4j only ---------------------------------------------------------------------

# No mapping, SPARQL query or Ontop folder exists. History and decision documents (docs/,
# architecture/, the TESTPLAN.md files) may say that Ontop was removed; no file may BE Ontop.
check "13 no tracked .obda, .rq or .sparql file and no path named ontop" \
  "$(tracked | grep -iE '\.(obda|rq|sparql)$|ontop')"

# What runs or is compiled: the Compose files, the topology, the templates the agents write and
# the generated files. None of them may name Ontop or SPARQL, not even in a comment. (Code such
# as the slot supervisors may name the former session audience "ontop-slot", which branch 54
# accepts for one token lifetime: that is a name, not an Ontop part, and code is not searched.)
check "13 no Ontop or SPARQL in the Compose files, the topology, the templates or generated/" \
  "$(git -C "$ROOT" grep -nI -i -E -e 'ontop|sparql' -- compose.yaml deploy/compose docs/contracts/topology.yaml \
      'agents/*/templates' generated 2>/dev/null | cut -c1-200)"

if [ "${DOD_STATIC_ONLY:-}" = "1" ]; then
  echo "skipped: runtime checks (DOD_STATIC_ONLY=1)"
elif ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "skipped: no docker"
else
  check "13 no Ontop image on this machine" \
    "$(docker images --format '{{.Repository}}:{{.Tag}}' | grep -i ontop)"
  check "13 no Ontop container on this machine" \
    "$(docker ps -a --format '{{.Names}} {{.Image}}' | grep -i ontop)"
  # services/registry-api/migrations: from 0003 (branch 54) reg.build.slot_no is the Neo4j slot,
  # the only pool. A live build that answers questions holds one: every standing build and every
  # requested build before its expiry (0001: a requested build stays live after its expiry, with
  # its slot released, until it is retired; those are counted apart and are not a failure).
  db="$P-platform-db-eu-1"
  counts="$(docker exec "$db" psql -U postgres -d registry -At -F ' ' -c \
    "SELECT count(*) FILTER (WHERE slot_no IS NULL AND (kind = 'standing' OR expires_at > now())),
            count(*) FILTER (WHERE kind = 'standing' OR expires_at > now()),
            count(*) FILTER (WHERE slot_no IS NULL AND kind = 'requested' AND expires_at <= now())
     FROM reg.build WHERE status = 'live'" 2>&1 | tr -d '\r')"
  case "$counts" in
    "0 "[1-9]*)
      set -- $counts
      ok "13 every live build in the EU registry has a Neo4j slot ($2 answering; $3 expired requested builds without a slot)" ;;
    *)
      fail "13 every live build in the EU registry has a Neo4j slot (without a slot, answering, expired: ${counts:-no answer from $db})" ;;
  esac
fi

[ "$FAILED" = 0 ] && echo "dod_check: all checks passed" || echo "dod_check: some checks FAILED"
exit "$FAILED"
