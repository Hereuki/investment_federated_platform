#!/bin/bash
# ONT-15 and ONT-25 only: Ontop in DEVELOPMENT mode, started directly (no supervisor), over the
# fixture build A with the generated Risk mapping. This is how the compiler's --translate uses the
# image (api/ontop-supervisor.md, 10.2). Never part of the platform: a running slot has no --dev.
set -euo pipefail
work=/tmp/dev
mkdir -p "$work"
sed "s/__BUILD_SCHEMA__/${DEV_BUILD_SCHEMA}/g" /opt/ifp/generated/ontop/risk/mapping.obda > "$work/mapping.obda"
umask 077
cat > "$work/ontop.properties" <<PROPS
jdbc.url=jdbc:postgresql://${SERVING_DB_HOST}:5432/serving?ApplicationName=ontop-dev
jdbc.user=r_${DEV_BUILD_SCHEMA#b_}
jdbc.password=${DEV_READER_PASSWORD}
jdbc.driver=org.postgresql.Driver
PROPS
export ONTOP_JAVA_ARGS="-Xmx384m"
exec /opt/ontop/ontop endpoint --mapping="$work/mapping.obda" \
  --ontology=/opt/ifp/generated/ontop/risk/ontology.ttl --properties="$work/ontop.properties" \
  --port=8080 --dev --disable-portal-page
