# ifp/ontop - Ontop, the PostgreSQL driver, and the Python supervisor.
# Build context: the repository root.
#   docker build -f deploy/images/ontop/Dockerfile -t ifp/ontop .
#   docker build -f deploy/images/ontop/Dockerfile --target test .     (unit tests, no Java)
#
# The Ontop image has no Python. The supervisor needs one, so a self-contained
# Python build is added: one archive, pinned by its SHA-256. The packages of ifp_common are
# installed from libs/ifp_common/requirements.txt (every version pinned), then pip is removed.
# The PostgreSQL JDBC driver is pinned by its SHA-256.

# ---------------------------------------------------------------------------
# Python for the supervisor (python-build-standalone 3.13.18, release 20261215).
# One stage per processor type; the build picks the one that matches.
# ---------------------------------------------------------------------------
FROM ontop/ontop:5.5.0 AS python-amd64
ADD --checksum=sha256:ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7 \
    https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz \
    /tmp/python.tar.gz

FROM ontop/ontop:5.5.0 AS python-arm64
ADD --checksum=sha256:6ba18019c976442543df14609e3c8d32943a85dff417900cea3fc9290a61748d \
    https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz \
    /tmp/python.tar.gz

FROM python-${TARGETARCH} AS python
USER root
COPY libs/ifp_common/requirements.txt /tmp/requirements.txt
COPY libs/ifp_common/ifp_common /tmp/ifp_common
# Unpack; install the pinned packages and ifp_common; then drop what the supervisor never
# uses: pip, tests, GUI, installers, headers, the shared library (it is for embedding).
RUN mkdir -p /opt/python \
 && tar -xzf /tmp/python.tar.gz -C /opt/python --strip-components=1 \
 && PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore \
    /opt/python/bin/python3 -m pip install --no-deps -r /tmp/requirements.txt \
 && /opt/python/bin/python3 -m pip check \
 && cp -r /tmp/ifp_common /opt/python/lib/python3.13/site-packages/ifp_common \
 && cd /opt/python \
 && rm -rf include share lib/pkgconfig lib/tcl* lib/tk* lib/itcl* lib/thread* lib/libtcl* lib/libtk* \
           lib/libpython3* \
           lib/python3.13/test lib/python3.13/idlelib lib/python3.13/tkinter lib/python3.13/turtledemo \
           lib/python3.13/ensurepip lib/python3.13/pydoc_data lib/python3.13/site-packages/pip* \
           lib/python3.13/config-3.13-* bin/pip* bin/idle* bin/pydoc* bin/2to3* bin/python3*-config \
           lib/python3.13/lib-dynload/_test* lib/python3.13/lib-dynload/_ctypes_test* \
           lib/python3.13/lib-dynload/_tkinter* lib/python3.13/lib-dynload/xxlimited* \
 && PYTHONDONTWRITEBYTECODE=1 /opt/python/bin/python3 -c \
      "import fastapi, uvicorn, httpx, cryptography, ifp_common.deps, ifp_common.serve; print('python ok')" \
 && find /opt/python -name '__pycache__' -type d -prune -exec rm -rf {} +

# ---------------------------------------------------------------------------
# The image
# ---------------------------------------------------------------------------
FROM ontop/ontop:5.5.0 AS runtime-base
USER root
RUN groupadd --gid 10001 ifp \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin ifp \
 && mkdir -p /opt/ontop/jdbc
COPY --from=python /opt/python /opt/python
RUN ln -s /opt/python/bin/python3 /usr/local/bin/python \
 && ln -s /opt/python/bin/python3 /usr/local/bin/python3

# PostgreSQL JDBC driver 42.7.15, where Ontop's start script looks for drivers.
ADD --checksum=sha256:9776fca62dfc84f312d5c1aff9791f6f3cf56d518a8eca4a3a8dca7a95ef8881 --chmod=0644 \
    https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.15/postgresql-42.7.15.jar \
    /opt/ontop/jdbc/postgresql-42.7.15.jar

COPY services/ontop-supervisor/supervisor/ /opt/ifp/supervisor/
COPY generated/ontop/ /opt/ifp/generated/ontop/
# The registered wall scopes: every session token is checked against them (ifp_common.walls).
COPY generated/policy/data.json /app/generated/policy/data.json

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp
WORKDIR /opt/ifp
USER 10001:10001
EXPOSE 8000
# The supervisor is the only process at start; it starts the Java child when a build is assigned.
ENTRYPOINT ["python", "-m", "supervisor"]
CMD []

# ---------------------------------------------------------------------------
# test: docker build -f deploy/images/ontop/Dockerfile --target test .
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY services/ontop-supervisor/tests/ /opt/ifp/tests/
RUN python -m unittest discover -s /opt/ifp/tests -v

# ---------------------------------------------------------------------------
# Integration test images (services/ontop-supervisor/compose.test.yaml). Never the default.
# ---------------------------------------------------------------------------
# A slot that also holds the hand-made fixture mapping as generated/ontop/fixture-risk/.
FROM runtime-base AS itest-slot
COPY services/ontop-supervisor/itest/fixture/mapping.obda services/ontop-supervisor/itest/fixture/ontology.ttl \
     /opt/ifp/generated/ontop/fixture-risk/

# The test runner: signs as query-api and as session-service with the test keys.
FROM runtime-base AS itest-runner
COPY services/ontop-supervisor/itest/run_itest.py /opt/ifp/itest/run_itest.py
COPY agents/risk/templates/factor_exposure_changes.rq /opt/ifp/itest/factor_exposure_changes.rq
ENTRYPOINT ["python", "/opt/ifp/itest/run_itest.py"]

# A PostgreSQL with the fixture builds (serving-db stand-in).
FROM pgvector/pgvector:1.0.0-pg18 AS itest-db
COPY services/ontop-supervisor/itest/fixture/builds.sql /docker-entrypoint-initdb.d/10-builds.sql

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
