# ifp/neo4j-slot - Neo4j 5 Community + Graph Data Science Community behind the Python supervisor,
# slot mode (drawing 07, revision 7: "Slot supervisor, slot mode"; branch 42). The steward mode
# comes with branch 46 on the same image.
# Build context: the repository root.
#   docker build -f deploy/images/neo4j-slot/Dockerfile -t ifp/neo4j-slot .
#   docker build -f deploy/images/neo4j-slot/Dockerfile --target test .     (L1: image check + supervisor)
#   sh deploy/images/neo4j-slot/l2/run.sh                                   (L2: real Neo4j, throw-away project)
#   sh deploy/images/neo4j-slot/measure/run.sh                              (branch 40's measuring run)
#
# Versions (D14 replaced): Neo4j 5.26.35 Community, the long-term-support line of Neo4j 5, and the
# GDS version the GDS compatibility matrix and its download index (graphdatascience.ninja/
# versions.json) give for exactly 5.26.35: 2.13.16. Resolved 2026-12-25.
# The base image is named by its version tag and pinned by its fingerprint (the multi-platform
# index). To move: docker buildx imagetools inspect neo4j:<version>-community, take the GDS
# version versions.json lists for that Neo4j version, change the FROM lines, the jar URL and its
# SHA-256 (no checksum is published next to the jar: it is computed at the first download and
# fixed here), run the test target, update TESTPLAN.md and docs/accepted-risks/neo4j.md.
#
# The Neo4j image has no Python. The supervisor needs one, so a self-contained Python
# build is added (one archive, pinned by its SHA-256), with the pinned packages of
# libs/ifp_common and the Neo4j driver (services/neo4j-supervisor/requirements.txt, by hash);
# then pip is removed.
#
# Licences: Neo4j Community is GPLv3 (/var/lib/neo4j/LICENSE.txt). The GDS jar's NOTICE.txt says
# GPLv3 for the Neo4j-owned code; its LICENSE.txt is a Neo4j pre-release agreement (branch 40
# finding, left-out item 23). Both texts are copied to /var/lib/neo4j/licenses/gds/; the list is
# docs/accepted-risks/neo4j.md. No Neo4j or GDS image leaves the machine (phase H rule 8).

# ---------------------------------------------------------------------------
# The ifp_common wheel, built as in deploy/images/python-base. Nothing of it stays.
# ---------------------------------------------------------------------------
FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS wheel
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore
COPY libs/ifp_common/pyproject.toml /src/ifp_common/pyproject.toml
COPY libs/ifp_common/ifp_common /src/ifp_common/ifp_common
RUN pip wheel --no-deps --wheel-dir /wheels /src/ifp_common

# ---------------------------------------------------------------------------
# Python for the supervisor (python-build-standalone 3.13.18, release 20261215).
# One stage per processor type; the build picks the one that matches.
# ---------------------------------------------------------------------------
FROM neo4j:5.26.35-community@sha256:1d8d184679210c332c1ce719bc6b4d17dbed03ee80c419d0c10296fe6ecf3fd5 AS python-amd64
ADD --checksum=sha256:ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7 \
    https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz \
    /tmp/python.tar.gz

FROM neo4j:5.26.35-community@sha256:1d8d184679210c332c1ce719bc6b4d17dbed03ee80c419d0c10296fe6ecf3fd5 AS python-arm64
ADD --checksum=sha256:6ba18019c976442543df14609e3c8d32943a85dff417900cea3fc9290a61748d \
    https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz \
    /tmp/python.tar.gz

FROM python-${TARGETARCH} AS python
USER root
COPY libs/ifp_common/requirements.txt /tmp/requirements.txt
COPY services/neo4j-supervisor/requirements.txt /tmp/requirements-neo4j.txt
RUN --mount=type=bind,from=wheel,source=/wheels,target=/wheels \
    mkdir -p /opt/python \
 && tar -xzf /tmp/python.tar.gz -C /opt/python --strip-components=1 \
 && export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore \
 && /opt/python/bin/python3 -m pip install --no-deps -r /tmp/requirements.txt \
 && /opt/python/bin/python3 -m pip install --no-deps --require-hashes -r /tmp/requirements-neo4j.txt \
 && /opt/python/bin/python3 -m pip install --no-deps --no-index /wheels/ifp_common-*.whl \
 && /opt/python/bin/python3 -m pip check \
 && cd /opt/python \
 && rm -rf include share lib/pkgconfig lib/tcl* lib/tk* lib/itcl* lib/thread* lib/libtcl* lib/libtk* \
           lib/libpython3* \
           lib/python3.13/test lib/python3.13/idlelib lib/python3.13/tkinter lib/python3.13/turtledemo \
           lib/python3.13/ensurepip lib/python3.13/pydoc_data lib/python3.13/site-packages/pip* \
           lib/python3.13/config-3.13-* bin/pip* bin/idle* bin/pydoc* bin/2to3* bin/python3*-config \
           lib/python3.13/lib-dynload/_test* lib/python3.13/lib-dynload/_ctypes_test* \
           lib/python3.13/lib-dynload/_tkinter* lib/python3.13/lib-dynload/xxlimited* \
 && PYTHONDONTWRITEBYTECODE=1 /opt/python/bin/python3 -c \
      "import fastapi, uvicorn, httpx, cryptography, neo4j, ifp_common.deps, ifp_common.serve; print('python ok')" \
 && find /opt/python -name '__pycache__' -type d -prune -exec rm -rf {} +

# ---------------------------------------------------------------------------
# The image
# ---------------------------------------------------------------------------
FROM neo4j:5.26.35-community@sha256:1d8d184679210c332c1ce719bc6b4d17dbed03ee80c419d0c10296fe6ecf3fd5 AS neo4j-base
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

COPY --from=python /opt/python /opt/python
RUN ln -s /opt/python/bin/python3 /usr/local/bin/python \
 && ln -s /opt/python/bin/python3 /usr/local/bin/python3

COPY --chmod=0644 deploy/images/neo4j-slot/neo4j.conf /opt/ifp/neo4j-slot/neo4j.conf

# ---------------------------------------------------------------------------
# The supervisor and the release (a stage of their own, so that the image check above them is
# not run again when only the supervisor changes)
# ---------------------------------------------------------------------------
FROM neo4j-base AS runtime-base
COPY services/neo4j-supervisor/supervisor/ /opt/ifp/supervisor/
# Steward modes (branch 46): the same image runs the steward copies; supervisor/__main__.py hands
# off to this package when NEO4J_MODE is steward or steward-allwalls (api/neo4j-supervisor.md 3).
COPY services/neo4j-supervisor/steward/ /opt/ifp/steward/
# The release: the compiled templates (their Cypher, from branch 43 on) are the only queries a
# slot runs (api/neo4j-supervisor.md 6.1). Regenerating generated/ and rebuilding the image is how a template changes.
COPY generated/templates/ /opt/ifp/generated/templates/
# The export plans (generated/builder/<projection>.export.json, from branch 43): the files, labels,
# constraints and FastRP settings of the load sequence; generated/graph/ holds the label map.
COPY generated/builder/ /opt/ifp/generated/builder/
COPY generated/graph/ /opt/ifp/generated/graph/
# The vocabularies of query plans (docs/contracts/query-plans.md, 2; branch 56b): POST /v1/plan compiles a plan with them.
COPY generated/plans/ /opt/ifp/generated/plans/
# The registered wall scopes: every session token is checked against them (ifp_common.walls).
COPY generated/policy/data.json /app/generated/policy/data.json

ENV NEO4J_CONF=/slot/conf \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp
# The base image's entrypoint (it rewrites the configuration from environment variables and can
# download plugins) is not used. The supervisor is the only process at start; it starts Java
# only when a build is assigned: an idle slot runs no JVM. tini reaps the import's processes.
# The probe is the contract's bash one-liner on /readyz, set by the Compose files.
HEALTHCHECK NONE
WORKDIR /opt/ifp
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/usr/bin/tini", "--", "python", "-m", "supervisor"]
CMD []

# ---------------------------------------------------------------------------
# test (L1): docker build -f deploy/images/neo4j-slot/Dockerfile --target test .
# 1. the image check (tests/check_image.sh): the recipe (base by digest, GDS by checksum), the
#    licences, then Neo4j started inside the build with the baked settings, read back.
# 2. the supervisor's unit tests (services/neo4j-supervisor/tests): no Java, fake programs.
# ---------------------------------------------------------------------------
FROM neo4j-base AS image-check
USER 10001:10001
COPY --chmod=0755 deploy/images/neo4j-slot/tests/ /opt/ifp/image-tests/
COPY deploy/images/neo4j-slot/Dockerfile /opt/ifp/image-tests/Dockerfile.under-test
RUN sh /opt/ifp/image-tests/check_image.sh > /tmp/image-check.log 2>&1 || { cat /tmp/image-check.log; exit 1; }; \
    cat /tmp/image-check.log

FROM runtime-base AS test
COPY --from=image-check /tmp/image-check.log /tmp/image-check.log
COPY services/neo4j-supervisor/tests/ /opt/ifp/tests/
# ONT-24 reads the image's own recipe and its list of accepted alerts.
COPY deploy/images/neo4j-slot/Dockerfile docs/accepted-risks/neo4j.md /opt/ifp/tests/image/
RUN python -m unittest discover -s /opt/ifp/tests -t /opt/ifp -v

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
