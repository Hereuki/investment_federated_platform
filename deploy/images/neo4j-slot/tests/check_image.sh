#!/bin/sh
# L1 of ifp/neo4j-slot, part 1 (TESTPLAN.md, cases NSI-01 to NSI-08); part 2 is the supervisor's unit tests. Runs inside the build of the stage
# "test", as uid 10001. Starts Neo4j with the baked settings on a scratch folder under /tmp and
# reads them back from the running server. Any failed check stops the build.
set -eu

fail() { echo "FAIL $*" >&2; [ -n "${NEO_PID:-}" ] && kill "$NEO_PID" 2>/dev/null; exit 1; }
ok() { echo "ok   $*"; }

DOCKERFILE=/opt/ifp/image-tests/Dockerfile.under-test
JAR=/var/lib/neo4j/plugins/neo4j-graph-data-science-2.13.16.jar

# ---- NSI-01: the base image by fingerprint, GDS by checksum
grep -Eq '^FROM neo4j:5\.26\.[0-9]+-community@sha256:[0-9a-f]{64} AS neo4j-base$' "$DOCKERFILE" \
  || fail "NSI-01 the base image is not named by tag and fingerprint"
# The GDS jar is the one ADD with --chmod=0644 (the two Python archives of the supervisor have none).
want=$(sed -n 's/^ADD --checksum=sha256:\([0-9a-f]\{64\}\) --chmod=0644.*/\1/p' "$DOCKERFILE")
[ -n "$want" ] || fail "NSI-01 the GDS jar has no --checksum"
have=$(sha256sum "$JAR" | cut -d' ' -f1)
[ "$want" = "$have" ] || fail "NSI-01 GDS checksum $have, the recipe says $want"
ok "NSI-01 base by fingerprint; GDS jar sha256 $have"

# ---- NSI-02: GDS is the only plugin; APOC and the other bundled plugins are gone
[ "$(ls /var/lib/neo4j/plugins)" = "neo4j-graph-data-science-2.13.16.jar" ] || fail "NSI-02 plugins: $(ls /var/lib/neo4j/plugins)"
[ ! -e /var/lib/neo4j/labs ] && [ ! -e /var/lib/neo4j/products ] || fail "NSI-02 labs/ or products/ still there"
found=$(find / -xdev \( -iname 'apoc*.jar' -o -iname '*genai*.jar' -o -iname '*fleet-management*.jar' \) 2>/dev/null || true)
[ -z "$found" ] || fail "NSI-02 found $found"
ok "NSI-02 plugins: GDS only; no APOC jar in the image"

# ---- NSI-03: the licences are in the image and say what TESTPLAN.md lists
grep -q 'GNU GENERAL PUBLIC LICENSE Version 3' /var/lib/neo4j/LICENSE.txt || fail "NSI-03 Neo4j LICENSE.txt is not GPLv3"
grep -q 'GNU GENERAL PUBLIC LICENSE Version 3' /var/lib/neo4j/licenses/gds/NOTICE.txt || fail "NSI-03 GDS NOTICE.txt does not name GPLv3"
grep -q 'PRE-RELEASE AGREEMENT' /var/lib/neo4j/licenses/gds/LICENSE.txt || fail "NSI-03 GDS LICENSE.txt changed: read it and update TESTPLAN.md"
ok "NSI-03 Neo4j GPLv3; GDS NOTICE GPLv3; GDS LICENSE.txt = Neo4j pre-release agreement (left-out 23)"

# ---- start Neo4j with the baked settings, on a scratch folder
S=/tmp/slot
mkdir -p "$S/conf" "$S/import"
sed "s#=/slot/#=$S/#" /opt/ifp/neo4j-slot/neo4j.conf > "$S/conf/neo4j.conf"
printf 'server.memory.heap.initial_size=512m\nserver.memory.heap.max_size=512m\nserver.memory.pagecache.size=64m\n' >> "$S/conf/neo4j.conf"
export NEO4J_CONF="$S/conf"
PW=l1-throw-away-password
neo4j-admin dbms set-initial-password "$PW" >/dev/null
neo4j console > "$S/console.out" 2>&1 &
NEO_PID=$!
cs() { cypher-shell -a bolt://127.0.0.1:7687 -u neo4j -p "$PW" --format plain "$@"; }
i=0
until cs "RETURN 1" >/dev/null 2>&1; do
  i=$((i + 1)); [ $i -lt 120 ] || { cat "$S/console.out"; fail "Neo4j did not answer in 120 s"; }
  kill -0 "$NEO_PID" 2>/dev/null || { cat "$S/console.out"; fail "Neo4j stopped (settings refused?)"; }
  sleep 1
done
ok "Neo4j started with the baked settings (strict validation on)"

# ---- NSI-04: the settings read back from the running server
expect() {  # name value
  got=$(cs "SHOW SETTINGS YIELD name, value WHERE name = '$1' RETURN value" | sed -n '2p' | tr -d '"')
  [ "$got" = "$2" ] || fail "NSI-04 $1 = '$got', expected '$2'"
}
expect server.default_listen_address 127.0.0.1
expect server.bolt.listen_address 127.0.0.1:7687
expect server.http.enabled false
expect server.https.enabled false
expect db.logs.query.enabled OFF
expect db.logs.query.parameter_logging_enabled false
expect dbms.security.allow_csv_import_from_file_urls false
expect db.transaction.timeout 25s
expect dbms.security.auth_enabled true
allow=$(sed -n 's/^dbms.security.procedures.allowlist=//p' /opt/ifp/neo4j-slot/neo4j.conf)
expect dbms.security.procedures.allowlist "$allow"
ok "NSI-04 listen 127.0.0.1:7687, HTTP and HTTPS off, query log OFF, parameter logging off, file URLs off, timeout 25s, allow-list in force"

# ---- NSI-05: only Bolt on the loopback address is listening (no HTTP 7474, nothing on 0.0.0.0)
# Java opens an IPv6 socket bound to the IPv4-mapped loopback address ::ffff:127.0.0.1.
listen=$(awk 'NR > 1 && $4 == "0A" {print $2}' /proc/net/tcp /proc/net/tcp6 2>/dev/null | sort -u | tr '\n' ' ')
case "$listen" in
  "0100007F:1E07 "|"0000000000000000FFFF00000100007F:1E07 ") ;;
  *) fail "NSI-05 listening sockets: $listen" ;;
esac
ok "NSI-05 one listening socket: 127.0.0.1:7687 ($listen)"

# ---- NSI-06: only allow-listed procedures and functions of GDS; dbms.* refused; no apoc
procs=$(cs "SHOW PROCEDURES YIELD name RETURN name ORDER BY name" | sed 1d | tr -d '"' | tr '\n' ' ')
echo "     procedures loaded: $procs"
for p in $procs; do
  case ",$allow," in *",$p,"*) ;; *) case "$p" in gds.*|apoc.*) fail "NSI-06 $p is loaded but not allow-listed";; esac;; esac
done
funcs=$(cs "SHOW FUNCTIONS YIELD name WHERE name STARTS WITH 'gds.' OR name STARTS WITH 'apoc.' RETURN name ORDER BY name" | sed 1d | tr -d '"' | tr '\n' ' ')
echo "     gds functions loaded: $funcs"
for f in $funcs; do case ",$allow," in *",$f,"*) ;; *) fail "NSI-06 function $f is loaded but not allow-listed";; esac; done
# Branch 40, fact 2: the allow-list governs plugin procedures (GDS) only. Neo4j's built-in
# procedures (db.*, dbms.*, tx.*) stay loaded whatever it says. Checked here so that a change of
# this behaviour in another Neo4j version is noticed: the supervisor's guards are what keep
# dbms.* away from the slot.
cs "CALL dbms.listConfig() YIELD name RETURN count(*)" >/dev/null 2>&1 || fail "NSI-06 dbms.listConfig is refused now: update fact 2"
cs "CALL gds.debug.sysInfo()" >/dev/null 2>&1 && fail "NSI-06 gds.debug.sysInfo (not allow-listed) ran"
ok "NSI-06 GDS procedures by name only (gds.debug.sysInfo refused); built-in dbms.* still callable (fact 2); no apoc"

# ---- NSI-07: LOAD CSV cannot read a file
if cs "LOAD CSV FROM 'file:///etc/passwd' AS l RETURN count(*)" >/dev/null 2>&1; then fail "NSI-07 LOAD CSV read a file"; fi
ok "NSI-07 LOAD CSV with a file URL refused"

# ---- NSI-08: GDS answers and is the Community edition
ed=$(cs "CALL gds.graph.exists('none') YIELD exists RETURN exists" | sed -n 2p)
[ "$ed" = "FALSE" ] || [ "$ed" = "false" ] || fail "NSI-08 gds.graph.exists answered '$ed'"
[ ! -e /var/lib/neo4j/conf/../licenses/gds.license ] || fail "NSI-08 a GDS licence key is present"
ok "NSI-08 GDS 2.13.16 loaded, no licence key (Community)"

kill "$NEO_PID"; wait "$NEO_PID" 2>/dev/null || true
rm -rf "$S"
echo "all image checks passed"
