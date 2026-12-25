# ifp/neo4j-steward - one steward instance: Neo4j 5 Community WITHOUT Graph Data Science, and the
# Python supervisor in steward mode (services/neo4j-supervisor/steward). Branch 46; drawing 07,
# revision 7, steward route ("no GDS installed"; decision 18 of the second review).
# Build context: the repository root.
#   docker build -f deploy/images/neo4j-slot/steward.Dockerfile -t ifp/neo4j-steward .
#   docker build -f deploy/images/neo4j-slot/steward.Dockerfile --target test .    (L1: unit tests)
#   sh services/neo4j-supervisor/steward/l2/run.sh                                  (L2: real Neo4j)
#
# The same Neo4j base as ifp/neo4j-slot (deploy/images/neo4j-slot/Dockerfile: by version and by
# fingerprint; move both together) and the same settings file (neo4j.conf; the supervisor changes
# memory, plugins and the read-only line per start, see steward/neo4j_process.py). The Neo4j image
# has no Python: a self-contained Python build is added as in deploy/images/ontop/Dockerfile (one
# archive pinned by its SHA-256), the packages of libs/ifp_common/requirements.txt and the Neo4j
# Python driver (services/neo4j-supervisor/steward/requirements.txt, pinned), then pip is removed.
# Licences: Neo4j Community GPLv3 (/var/lib/neo4j/LICENSE.txt); no Neo4j image leaves the machine
# (delivery plan, phase H rule 8): pull_policy never, never pushed.

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS wheel
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore
COPY libs/ifp_common/pyproject.toml /src/ifp_common/pyproject.toml
COPY libs/ifp_common/ifp_common /src/ifp_common/ifp_common
RUN pip wheel --no-deps --wheel-dir /wheels /src/ifp_common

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
COPY services/neo4j-supervisor/steward/requirements.txt /tmp/steward-requirements.txt
RUN --mount=type=bind,from=wheel,source=/wheels,target=/wheels \
    mkdir -p /opt/python \
 && tar -xzf /tmp/python.tar.gz -C /opt/python --strip-components=1 \
 && export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore \
 && /opt/python/bin/python3 -m pip install --no-deps -r /tmp/requirements.txt -r /tmp/steward-requirements.txt \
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
FROM neo4j:5.26.35-community@sha256:1d8d184679210c332c1ce719bc6b4d17dbed03ee80c419d0c10296fe6ecf3fd5 AS runtime-base
USER root
# APOC (labs/), the GenAI and fleet-management plugins (products/) ship in the base image and are
# removed; plugins/ is emptied: a steward instance has no plugin at all, GDS included.
RUN rm -rf /var/lib/neo4j/labs /var/lib/neo4j/products /var/lib/neo4j/plugins/* \
 && groupadd --gid 10001 ifp \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin ifp \
 && mkdir -p /opt/ifp/neo4j-slot /steward /load \
 && chown 10001:10001 /steward /load
COPY --from=python /opt/python /opt/python
RUN ln -s /opt/python/bin/python3 /usr/local/bin/python \
 && ln -s /opt/python/bin/python3 /usr/local/bin/python3
COPY --chmod=0644 deploy/images/neo4j-slot/neo4j.conf /opt/ifp/neo4j-slot/neo4j.conf
COPY services/neo4j-supervisor/steward/ /opt/ifp/steward/
RUN rm -rf /opt/ifp/steward/tests /opt/ifp/steward/l2
# The registered wall scopes: every session token is checked against them (ifp_common.walls).
COPY generated/policy/data.json /app/generated/policy/data.json

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    NEO4J_HOME=/var/lib/neo4j
HEALTHCHECK NONE
WORKDIR /opt/ifp
USER 10001:10001
EXPOSE 8000
# The supervisor is the only process at start; Java runs only once a copy is loaded. The base
# image's entrypoint (it rewrites the configuration from environment variables and can download
# plugins) is not used.
ENTRYPOINT ["/usr/bin/tini", "-g", "--", "python", "-m", "steward"]
CMD []

# ---------------------------------------------------------------------------
# test (L1): docker build -f deploy/images/neo4j-slot/steward.Dockerfile --target test .
# The unit tests (no Java), then the image check: no plugin, no GDS jar anywhere, the settings
# file baked as the slot's, the supervisor importable.
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY services/neo4j-supervisor/steward/tests/ /opt/ifp/steward/tests/
RUN cd /opt/ifp/steward/tests && python -m unittest discover -s . -t . -v \
 && test -z "$(ls -A /var/lib/neo4j/plugins)" \
 && ! find / -xdev -iname '*graph-data-science*' 2>/dev/null | grep -q . \
 && ! find / -xdev -iname 'apoc*.jar' 2>/dev/null | grep -q . \
 && grep -q '^db.logs.query.enabled=OFF$' /opt/ifp/neo4j-slot/neo4j.conf \
 && cd /opt/ifp && python -c "import steward.app, steward.instance, steward.clauses; print('steward image ok')"

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
