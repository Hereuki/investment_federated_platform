#!/bin/sh
# Tests of ifp/postgres. Runs inside the image (build stage "test"), as root,
# exactly like a container start. The case numbers are those of TESTPLAN.md.
set -u

WORK=/tmp/ifp-pg-test
PASS=0
FAIL=0
BIN=/usr/lib/postgresql/18/bin

ok()   { PASS=$((PASS + 1)); echo "  ok    $*"; }
bad()  { FAIL=$((FAIL + 1)); echo "  FAIL  $*"; }
check() { # check <description> <command...>   passes when the command succeeds
  desc="$1"; shift
  if "$@" >/dev/null 2>&1; then ok "$desc"; else bad "$desc"; fi
}
refuse() { # refuse <description> <command...>  passes when the command fails
  desc="$1"; shift
  if "$@" >/dev/null 2>&1; then bad "$desc"; else ok "$desc"; fi
}

# sql <database> <query> : one value, as superuser over the local socket
sql() { gosu postgres psql -X -At -U postgres -d "$1" -c "$2" 2>/dev/null; }
# as <role> <password> <database> <query> : over the network with a password, like a
# service. The loopback address is not used: PostgreSQL trusts it without a password.
NET_ADDR="$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -v -e '^127\.' -e ':' -e '^$' | head -n 1)"
if [ -z "$NET_ADDR" ]; then
  echo "no network address besides loopback: password checks cannot run" >&2
  exit 1
fi
as() { PGPASSWORD="$2" PGCONNECT_TIMEOUT=5 psql -X -At -h "$NET_ADDR" -U "$1" -d "$3" -c "$4"; }

all_passwords() {
  export POSTGRES_PASSWORD=test-superuser
  export IFP_PW_KEYCLOAK=test-keycloak
  export IFP_PW_RECORD_OWNER=test-record-owner IFP_PW_INGEST_WRITER=test-ingest-writer
  export IFP_PW_TICK_WRITER=test-tick-writer IFP_PW_BUILDER_READER=test-builder-reader
  export IFP_PW_STEWARD_RO=test-steward-ro IFP_PW_STEWARD_ALLWALLS=test-steward-allwalls
  export IFP_PW_BUILDER=test-builder IFP_PW_BUILD_VERIFIER=test-build-verifier
  export IFP_PW_LIVE_OWNER=test-live-owner IFP_PW_LIVE_WRITER=test-live-writer
  export IFP_PW_LIVE_READER=test-live-reader
  export IFP_PW_REGISTRY_OWNER=test-registry-owner IFP_PW_REGISTRY_APP=test-registry-app
  export IFP_PW_CATALOG_OWNER=test-catalog-owner IFP_PW_CATALOG_APP=test-catalog-app
  export IFP_PW_SESSION_OWNER=test-session-owner IFP_PW_SESSION_APP=test-session-app
  export IFP_PW_ASK_OWNER=test-ask-owner IFP_PW_ASK_APP=test-ask-app
  export IFP_PW_AUDIT_OWNER=test-audit-owner IFP_PW_AUDIT_WRITER=test-audit-writer
  export IFP_PW_PORTAL_OWNER=test-portal-owner IFP_PW_PORTAL_APP=test-portal-app
  export IFP_REGION=EU
}

use_dir() { # each server gets its own data folder and marker
  export PGDATA="$WORK/$1/18/docker"
  export IFP_PG_MARKER="$WORK/$1/ifp-first-start.done"
  mkdir -p "$WORK/$1"
  chmod 1777 "$WORK" "$WORK/$1"
}

start_server() { # start_server <log file>; waits until the health check passes
  ifp-entrypoint.sh postgres >"$1" 2>&1 &
  SERVER_PID=$!
  i=0
  while [ $i -lt 120 ]; do
    if pg_isready -U postgres -d postgres >/dev/null 2>&1; then return 0; fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then return 1; fi
    i=$((i + 1)); sleep 0.5
  done
  return 1
}

stop_server() {
  gosu postgres "$BIN/pg_ctl" -D "$PGDATA" -m fast -w stop >/dev/null 2>&1
  wait "$SERVER_PID" 2>/dev/null
}

role_attr() { sql postgres "SELECT rolcanlogin::text || ',' || rolsuper::text FROM pg_roles WHERE rolname = '$1'"; }

# expect_server <kind> : what must exist after the first start
# Lines: role <name> <login t|f> | db <name> <owner> | schema <db> <schema> <owner>
#        login <role> <password> <db> | nologin <role> <password> <db>
expect_server() {
  case "$1" in
    identity) cat <<'EOF'
role keycloak true
db keycloak keycloak
login keycloak test-keycloak keycloak
nologin keycloak test-keycloak postgres
EOF
      ;;
    record) cat <<'EOF'
role record_owner true
role ingest_writer true
role tick_writer true
role builder_reader true
role steward_ro true
role steward_allwalls true
db record record_owner
schema record ctl record_owner
schema record rec record_owner
schema record ts record_owner
schema record quarantine record_owner
schema record stw record_owner
login record_owner test-record-owner record
login ingest_writer test-ingest-writer record
login tick_writer test-tick-writer record
login builder_reader test-builder-reader record
login steward_ro test-steward-ro record
login steward_allwalls test-steward-allwalls record
nologin ingest_writer test-ingest-writer postgres
EOF
      ;;
    serving) cat <<'EOF'
role build_admin false
role build_owner false
role builder true
role build_verifier true
db serving build_admin
schema serving ctl build_admin
login builder test-builder serving
login build_verifier test-build-verifier serving
nologin builder test-builder postgres
EOF
      ;;
    live) cat <<'EOF'
role live_owner true
role live_writer true
role live_reader true
db live live_owner
schema live live live_owner
login live_owner test-live-owner live
login live_writer test-live-writer live
login live_reader test-live-reader live
nologin live_reader test-live-reader postgres
EOF
      ;;
    platform) cat <<'EOF'
role registry_owner true
role registry_app true
role catalog_owner true
role catalog_app true
role session_owner true
role session_app true
role ask_owner true
role ask_app true
db registry registry_owner
db catalog catalog_owner
db session session_owner
db ask ask_owner
schema registry reg registry_owner
schema catalog cat catalog_owner
schema session ses session_owner
schema ask ask ask_owner
login registry_owner test-registry-owner registry
login registry_app test-registry-app registry
login catalog_owner test-catalog-owner catalog
login catalog_app test-catalog-app catalog
login session_owner test-session-owner session
login session_app test-session-app session
login ask_owner test-ask-owner ask
login ask_app test-ask-app ask
nologin registry_app test-registry-app catalog
nologin catalog_app test-catalog-app session
nologin session_app test-session-app ask
nologin ask_app test-ask-app registry
nologin ask_owner test-ask-owner registry
EOF
      ;;
    audit) cat <<'EOF'
role audit_owner true
role audit_writer true
db audit audit_owner
schema audit aud audit_owner
login audit_owner test-audit-owner audit
login audit_writer test-audit-writer audit
nologin audit_writer test-audit-writer postgres
EOF
      ;;
    portal) cat <<'EOF'
role portal_owner true
role portal_app true
db portal portal_owner
login portal_owner test-portal-owner portal
login portal_app test-portal-app portal
nologin portal_app test-portal-app postgres
EOF
      ;;
  esac
}

# How many roles and databases each kind must have besides PostgreSQL's own.
expected_counts() {
  case "$1" in
    identity) echo "1 1" ;;
    record)   echo "6 1" ;;
    serving)  echo "4 1" ;;
    live)     echo "3 1" ;;
    platform) echo "8 4" ;;
    audit)    echo "2 1" ;;
    portal)   echo "2 1" ;;
  esac
}

verify_server() { # verify_server <kind> <label>
  kind="$1"; label="$2"
  expect_server "$kind" | while read -r what a b c; do
    case "$what" in
      role)
        got="$(role_attr "$a")"
        if [ "$got" = "$b,false" ]; then echo "  ok    $label role $a (login=$b, not superuser)"
        else echo "  FAIL  $label role $a: got '$got'"; fi ;;
      db)
        got="$(sql postgres "SELECT r.rolname FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba WHERE d.datname = '$a'")"
        if [ "$got" = "$b" ]; then echo "  ok    $label database $a owned by $b"
        else echo "  FAIL  $label database $a: owner '$got'"; fi ;;
      schema)
        got="$(sql "$a" "SELECT r.rolname FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner WHERE n.nspname = '$b'")"
        tables="$(sql "$a" "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = '$b'")"
        if [ "$got" = "$c" ] && [ "$tables" = "0" ]; then echo "  ok    $label schema $a.$b owned by $c, empty"
        else echo "  FAIL  $label schema $a.$b: owner '$got', relations '$tables'"; fi ;;
      login)
        if [ "$(as "$a" "$b" "$c" 'SELECT 1' 2>/dev/null)" = "1" ]; then echo "  ok    $label $a signs in to $c with its password"
        else echo "  FAIL  $label $a cannot sign in to $c"; fi ;;
      nologin)
        if as "$a" "$b" "$c" 'SELECT 1' >/dev/null 2>&1; then echo "  FAIL  $label $a could connect to $c"
        else echo "  ok    $label $a is refused on database $c"; fi ;;
    esac
  done > "$WORK/verify.out"
  cat "$WORK/verify.out"
  PASS=$((PASS + $(grep -c '^  ok' "$WORK/verify.out")))
  FAIL=$((FAIL + $(grep -c '^  FAIL' "$WORK/verify.out")))

  set -- $(expected_counts "$kind")
  roles="$(sql postgres "SELECT count(*) FROM pg_roles WHERE rolname !~ '^pg_' AND rolname <> 'postgres'")"
  dbs="$(sql postgres "SELECT count(*) FROM pg_database WHERE datname NOT IN ('postgres','template0','template1')")"
  if [ "$roles" = "$1" ] && [ "$dbs" = "$2" ]; then ok "$label exactly $1 roles and $2 databases, nothing else"
  else bad "$label expected $1 roles and $2 databases, found $roles and $dbs"; fi
}

serving_function_tests() {
  B=b_0123456789abcdef0123456789abcdef
  R=r_0123456789abcdef0123456789abcdef
  PW=reader-password-0123456789abcdef
  bq() { as builder test-builder serving "$1"; }

  check  "10 extension vector exists in database serving" \
         test "$(sql serving "SELECT count(*) FROM pg_extension WHERE extname = 'vector'")" = "1"
  check  "11 builder creates a build schema with a table and a vector column" \
         bq "CREATE SCHEMA $B; CREATE TABLE $B.n_issuer (id text PRIMARY KEY, seq bigserial, emb public.vector(3)); INSERT INTO $B.n_issuer (id, emb) VALUES ('ISS-1', '[1,2,3]');"
  check  "12 list_builds shows it unlocked, no reader" \
         test "$(bq "SELECT build_id || ',' || locked || ',' || reader_exists FROM ctl.list_builds()")" = "$B,false,false"
  refuse "13 lock_build refuses a malformed build id" bq "SELECT ctl.lock_build('b_XYZ', '$PW')"
  refuse "14 lock_build refuses a build that does not exist" \
         bq "SELECT ctl.lock_build('b_ffffffffffffffffffffffffffffffff', '$PW')"
  refuse "15 build_verifier may not execute lock_build" \
         as build_verifier test-build-verifier serving "SELECT ctl.lock_build('$B', '$PW')"
  check  "16 lock_build locks the build" bq "SELECT ctl.lock_build('$B', '$PW')"
  check  "17 after the lock the schema and its table belong to build_owner" \
         test "$(sql serving "SELECT (SELECT r.rolname FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner WHERE n.nspname = '$B') || ',' || (SELECT string_agg(DISTINCT r.rolname, '+') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_roles r ON r.oid = c.relowner WHERE n.nspname = '$B')")" = "build_owner,build_owner"
  refuse "18 after the lock the builder cannot insert" bq "INSERT INTO $B.n_issuer (id) VALUES ('ISS-2')"
  refuse "19 after the lock the builder cannot read" bq "SELECT count(*) FROM $B.n_issuer"
  refuse "20 after the lock the builder cannot drop the schema" bq "DROP SCHEMA $B CASCADE"
  refuse "21 after the lock the builder cannot add a table" bq "CREATE TABLE $B.extra (id text)"
  refuse "22 lock_build refuses a build that is already locked" bq "SELECT ctl.lock_build('$B', '$PW')"
  check  "23 the reader signs in and reads its table without naming the schema" \
         test "$(as "$R" "$PW" serving 'SELECT id FROM n_issuer')" = "ISS-1"
  refuse "24 the reader cannot write" as "$R" "$PW" serving "INSERT INTO $B.n_issuer (id) VALUES ('ISS-3')"
  refuse "25 the reader cannot create a table" as "$R" "$PW" serving "CREATE TABLE $B.t (id text)"
  refuse "26 the reader cannot call the functions" as "$R" "$PW" serving "SELECT * FROM ctl.list_builds()"
  check  "27 the reader has connection limit 8, read-only default and a 30 s limit" \
         test "$(sql postgres "SELECT rolconnlimit || '|' || array_to_string(rolconfig, ',') FROM pg_roles WHERE rolname = '$R'")" = "8|search_path=$B,default_transaction_read_only=on,statement_timeout=30s"
  check  "28 build_verifier reads the locked build" \
         test "$(as build_verifier test-build-verifier serving "SELECT count(*) FROM $B.n_issuer")" = "1"
  refuse "29 build_verifier cannot write to it" \
         as build_verifier test-build-verifier serving "DELETE FROM $B.n_issuer"
  check  "30 list_builds shows it locked, with its reader" \
         test "$(bq "SELECT build_id || ',' || locked || ',' || reader_exists FROM ctl.list_builds()")" = "$B,true,true"
  refuse "31 the builder cannot create a role itself" bq "CREATE ROLE intruder LOGIN"
  refuse "32 lock_build refuses a build that holds a function" \
         bq "CREATE SCHEMA b_11111111111111111111111111111111; CREATE FUNCTION b_11111111111111111111111111111111.f() RETURNS int LANGUAGE sql AS 'SELECT 1'; SELECT ctl.lock_build('b_11111111111111111111111111111111', '$PW');"
  refuse "33 drop_build refuses a malformed build id" bq "SELECT ctl.drop_build('public')"
  check  "34 drop_build removes the schema and the reader" bq "SELECT ctl.drop_build('$B')"
  check  "35 after the drop neither the schema nor the reader exists" \
         test "$(sql serving "SELECT (SELECT count(*) FROM pg_namespace WHERE nspname = '$B') + (SELECT count(*) FROM pg_roles WHERE rolname = '$R')")" = "0"
  refuse "36 after the drop the reader cannot sign in" as "$R" "$PW" serving 'SELECT 1'
  # leave the server as it was for the role count that follows the restart
  bq "SELECT ctl.drop_build('b_11111111111111111111111111111111')" >/dev/null 2>&1
}

all_passwords

# ---------------------------------------------------------------- cases 1-9, per server kind
for kind in identity record serving live platform audit portal; do
  echo "== $kind"
  use_dir "$kind"
  export IFP_DB_ROLE="$kind"

  if start_server "$WORK/$kind/first.log"; then ok "1 [$kind] first start reaches healthy (pg_isready passes)"
  else bad "1 [$kind] first start did not become healthy"; tail -30 "$WORK/$kind/first.log"; continue; fi
  check "2 [$kind] the first-start marker names the kind" test "$(cat "$IFP_PG_MARKER")" = "$kind"
  verify_server "$kind" "3 [$kind]"
  refuse "4 [$kind] a wrong password is refused" as postgres wrong-password postgres 'SELECT 1'

  if [ "$kind" = "record" ]; then
    check "5 [record] database setting ifp.region is EU" \
          test "$(as ingest_writer test-ingest-writer record "SELECT current_setting('ifp.region')")" = "EU"
    check "6 [record] sign-in roles have a 60 s statement limit" \
          test "$(as steward_ro test-steward-ro record 'SHOW statement_timeout')" = "1min"
  fi
  if [ "$kind" = "serving" ]; then serving_function_tests; fi
  if [ "$kind" = "live" ]; then
    refuse "46 [live] the superuser cannot sign in over the network, not even with its password" \
           as postgres test-superuser postgres 'SELECT 1'
  fi
  if [ "$kind" = "platform" ]; then
    refuse "47 [platform] the superuser cannot sign in over the network, not even with its password" \
           as postgres test-superuser postgres 'SELECT 1'
    refuse "47 [platform] nor to the registry database" \
           as postgres test-superuser registry 'SELECT 1'
  fi
  if [ "$kind" = "portal" ]; then
    check "7 [portal] portal_owner can create a table in schema public" \
          as portal_owner test-portal-owner portal "CREATE TABLE public.t_probe (id int); DROP TABLE public.t_probe;"
    refuse "8 [portal] portal_app cannot create a table in schema public" \
          as portal_app test-portal-app portal "CREATE TABLE public.t_probe2 (id int)"
  fi

  stop_server
  if start_server "$WORK/$kind/second.log"; then ok "9 [$kind] a restart reaches healthy again"
  else bad "9 [$kind] restart failed"; tail -30 "$WORK/$kind/second.log"; continue; fi
  refuse "9 [$kind] the restart did not run the first-start scripts again" \
         grep -q "first start (" "$WORK/$kind/second.log"
  verify_server "$kind" "9 [$kind] after restart:"
  stop_server
done

# ---------------------------------------------------------------- refusals of the entrypoint
echo "== refusals"
use_dir refuse-norole
( unset IFP_DB_ROLE; ifp-entrypoint.sh postgres ) >"$WORK/r1.log" 2>&1
check "40 no IFP_DB_ROLE: the server does not start (exit 64)" test $? -eq 64
refuse "40 no IFP_DB_ROLE: nothing was written" test -e "$PGDATA/PG_VERSION"

use_dir refuse-badrole
IFP_DB_ROLE=nonsense ifp-entrypoint.sh postgres >"$WORK/r2.log" 2>&1
check "41 unknown IFP_DB_ROLE: the server does not start (exit 64)" test $? -eq 64

use_dir refuse-nopw
( unset IFP_PW_INGEST_WRITER; IFP_DB_ROLE=record ifp-entrypoint.sh postgres ) >"$WORK/r3.log" 2>&1
check "42 a missing role password: the server does not start (exit 64)" test $? -eq 64
check "42 the message names the missing variable" grep -q "IFP_PW_INGEST_WRITER" "$WORK/r3.log"
refuse "42 nothing was written" test -e "$PGDATA/PG_VERSION"

use_dir refuse-region
IFP_DB_ROLE=record IFP_REGION=MARS ifp-entrypoint.sh postgres >"$WORK/r4.log" 2>&1
check "43 a record server with a wrong IFP_REGION does not start (exit 64)" test $? -eq 64

use_dir live
rm -f "$IFP_PG_MARKER"
IFP_DB_ROLE=live ifp-entrypoint.sh postgres >"$WORK/r5.log" 2>&1
check "44 data without the first-start marker: the server refuses to start (exit 65)" test $? -eq 65
refuse "44 pg_isready reports not ready without the marker" pg_isready -U postgres -d postgres

use_dir audit
IFP_DB_ROLE=portal ifp-entrypoint.sh postgres >"$WORK/r6.log" 2>&1
check "45 data of another server kind: the server refuses to start (exit 66)" test $? -eq 66

rm -rf "$WORK"
echo
echo "ifp/postgres tests: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
