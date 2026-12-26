# ifp-t46/neo4j-steward - the TEST image of steward mode (branch 46), until integration/phase-h.
# The contract's image for slots and steward instances is ONE image, ifp/neo4j-slot
# (deploy/images/neo4j-slot/Dockerfile, branch 42; api/neo4j-supervisor.md section 2). Branch 42
# writes it in parallel, so this file builds the same Neo4j base and settings with the steward
# package only, for the L1 test stage and the L2 run of branch 46. At integration the slot image
# copies services/neo4j-supervisor/steward/ to /opt/ifp/steward/ and its python -m supervisor hands
# over to python -m steward for NEO4J_MODE steward and steward-allwalls (steward/README.md);
# then this file goes.
# Build context: the repository root.
#   docker build -f services/neo4j-supervisor/steward/l2/Dockerfile --target test .     (L1: unit tests)
#   sh services/neo4j-supervisor/steward/l2/run.sh                                       (L2: real Neo4j)
#
# Neo4j 5.26.35 Community by fingerprint, as ifp/neo4j-slot; no plugin folder content (GDS is not
# loaded on a steward instance; here it is not even present). A self-contained Python build as in
# deploy/images/neo4j-slot/Dockerfile; the packages of libs/ifp_common/requirements.txt and the Neo4j
# driver (steward/requirements.txt). Never pushed (phase H rule 8).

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
 && mkdir -p /opt/ifp/neo4j-slot /slot /run/ifp/copy \
 && chown 10001:10001 /slot
COPY --from=python /opt/python /opt/python
RUN ln -s /opt/python/bin/python3 /usr/local/bin/python \
 && ln -s /opt/python/bin/python3 /usr/local/bin/python3
COPY --chmod=0644 deploy/images/neo4j-slot/neo4j.conf /opt/ifp/neo4j-slot/neo4j.conf
COPY services/neo4j-supervisor/steward/ /opt/ifp/steward/
RUN rm -rf /opt/ifp/steward/tests /opt/ifp/steward/l2 /opt/ifp/steward/README.md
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
# test (L1): docker build -f services/neo4j-supervisor/steward/l2/Dockerfile --target test .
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
