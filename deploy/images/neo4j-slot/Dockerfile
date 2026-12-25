# ifp/neo4j-slot - Neo4j 5 Community + Graph Data Science Community, the base of one Neo4j slot
# and of the steward instances (drawing 07, revision 7). Branch 40: no supervisor yet.
# Build context: the repository root.
#   docker build -f deploy/images/neo4j-slot/Dockerfile -t ifp/neo4j-slot .
#   docker build -f deploy/images/neo4j-slot/Dockerfile --target test .     (L1: the image check)
#   sh deploy/images/neo4j-slot/measure/run.sh                              (the measuring run)
#
# Versions (D14 replaced): Neo4j 5.26.35 Community, the long-term-support line of Neo4j 5, and the
# GDS version the GDS compatibility matrix and its download index (graphdatascience.ninja/
# versions.json) give for exactly 5.26.35: 2.13.16. Resolved 2026-12-25.
# The base image is named by its version tag and pinned by its fingerprint (the multi-platform
# index). To move: docker buildx imagetools inspect neo4j:<version>-community, take the GDS
# version versions.json lists for that Neo4j version, change the FROM line, the jar URL and its
# SHA-256 (no checksum is published next to the jar: it is computed at the first download and
# fixed here), run the test target, update TESTPLAN.md.
#
# Licences: Neo4j Community is GPLv3 (/var/lib/neo4j/LICENSE.txt). The GDS jar's NOTICE.txt says
# GPLv3 for the Neo4j-owned code; its LICENSE.txt is a Neo4j pre-release agreement (branch 40
# finding, left-out item 23). Both texts are copied to /var/lib/neo4j/licenses/gds/. No Neo4j or
# GDS image leaves the machine (delivery plan, phase H rule 8).

FROM neo4j:5.26.35-community@sha256:1d8d184679210c332c1ce719bc6b4d17dbed03ee80c419d0c10296fe6ecf3fd5 AS runtime-base
USER root
# APOC (labs/), the GenAI and fleet-management plugins (products/) ship in the base image; none of
# them may be loadable, so they are removed. plugins/ keeps only GDS.
RUN rm -rf /var/lib/neo4j/labs /var/lib/neo4j/products /var/lib/neo4j/plugins/* \
 && groupadd --gid 10001 ifp \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin ifp \
 && mkdir -p /opt/ifp/neo4j-slot /slot /var/lib/neo4j/licenses/gds \
 && chown 10001:10001 /slot

# Graph Data Science 2.13.16 (for Neo4j 5.26.35), from the official download location.
ADD --checksum=sha256:6b242e2d3f1fcf58f6f2f8186aa4b093a045d6b71a1a0f3451647988fcdf2abe --chmod=0644 \
    https://graphdatascience.ninja/neo4j-graph-data-science-2.13.16.jar \
    /var/lib/neo4j/plugins/neo4j-graph-data-science-2.13.16.jar
RUN cd /var/lib/neo4j/licenses/gds \
 && jar xf /var/lib/neo4j/plugins/neo4j-graph-data-science-2.13.16.jar LICENSE.txt NOTICE.txt LICENSES.txt \
 && chmod 0644 LICENSE.txt NOTICE.txt LICENSES.txt

COPY --chmod=0644 deploy/images/neo4j-slot/neo4j.conf /opt/ifp/neo4j-slot/neo4j.conf

ENV NEO4J_CONF=/slot/conf \
    HOME=/tmp
# The base image's entrypoint (it rewrites the configuration from environment variables and can
# download plugins) is not used. Until the supervisor exists (branch 41 onwards) the container
# runs nothing but tini and a sleeping shell: an idle slot runs no Java.
WORKDIR /slot
USER 10001:10001
ENTRYPOINT ["/usr/bin/tini", "-g", "--"]
CMD ["sh", "-c", "exec sleep infinity"]

# ---------------------------------------------------------------------------
# test (L1): docker build -f deploy/images/neo4j-slot/Dockerfile --target test .
# Checks the recipe (base by digest, GDS by checksum), the licences, then starts Neo4j inside the
# build with the baked settings and reads them back from the running server.
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY --chmod=0755 deploy/images/neo4j-slot/tests/ /opt/ifp/tests/
COPY deploy/images/neo4j-slot/Dockerfile /opt/ifp/tests/Dockerfile.under-test
RUN sh /opt/ifp/tests/check_image.sh

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
