# ifp/ontop - Ontop, the PostgreSQL driver, and the Python supervisor.
# Build context: the repository root.
#   docker build -f deploy/images/ontop/Dockerfile -t ifp/ontop .
#   docker build -f deploy/images/ontop/Dockerfile --target test .      (L1: unit tests, no Java)
#   sh deploy/images/ontop/l2/run.sh                                    (L2: real Ontop, real databases)
#
# The base image is named by its version tag and pinned by its fingerprint (the multi-platform
# index, resolved 2026-12-22; decision D14; docs/accepted-risks/ontop.md). To move: docker buildx
# imagetools inspect ontop/ontop:<version>, change the three FROM lines, scan, update the list.
# The Ontop image has no Python. The supervisor needs one, so a self-contained Python build is
# added: one archive, pinned by its SHA-256. The packages of ifp_common are installed from
# libs/ifp_common/requirements.txt (every version pinned), then pip is removed. The PostgreSQL
# JDBC driver is pinned by its SHA-256.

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
FROM ontop/ontop:5.5.0@sha256:d19a2055b02812c8ecc0a00cca1733c1669c4143dfeb728acbfdff92b45e94d7 AS python-amd64
ADD --checksum=sha256:ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7 \
    https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz \
    /tmp/python.tar.gz

FROM ontop/ontop:5.5.0@sha256:d19a2055b02812c8ecc0a00cca1733c1669c4143dfeb728acbfdff92b45e94d7 AS python-arm64
ADD --checksum=sha256:6ba18019c976442543df14609e3c8d32943a85dff417900cea3fc9290a61748d \
    https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz \
    /tmp/python.tar.gz

FROM python-${TARGETARCH} AS python
USER root
COPY libs/ifp_common/requirements.txt /tmp/requirements.txt
# Unpack; install the pinned packages and ifp_common; then drop what the supervisor never uses:
# pip, tests, GUI, installers, headers, the shared library (it is for embedding).
RUN --mount=type=bind,from=wheel,source=/wheels,target=/wheels \
    mkdir -p /opt/python \
 && tar -xzf /tmp/python.tar.gz -C /opt/python --strip-components=1 \
 && export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore \
 && /opt/python/bin/python3 -m pip install --no-deps -r /tmp/requirements.txt \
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
      "import fastapi, uvicorn, httpx, cryptography, psycopg, ifp_common.deps, ifp_common.serve; print('python ok')" \
 && find /opt/python -name '__pycache__' -type d -prune -exec rm -rf {} +

# ---------------------------------------------------------------------------
# The image
# ---------------------------------------------------------------------------
FROM ontop/ontop:5.5.0@sha256:d19a2055b02812c8ecc0a00cca1733c1669c4143dfeb728acbfdff92b45e94d7 AS runtime-base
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
# The base image's own health check (a script of the Ontop image, every 5 s) is dropped: the
# probe is the contract's bash one-liner on /readyz, set by the Compose files (topology.yaml).
HEALTHCHECK NONE
WORKDIR /opt/ifp
USER 10001:10001
EXPOSE 8000
# The supervisor is the only process at start. It starts the Java child when a build is assigned
# (slot mode) or at once (steward modes); an idle slot runs no Java.
ENTRYPOINT ["python", "-m", "supervisor"]
CMD []

# ---------------------------------------------------------------------------
# test (L1): docker build -f deploy/images/ontop/Dockerfile --target test .
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY services/ontop-supervisor/tests/ /opt/ifp/tests/
# ONT-24 reads the image's own recipe and its list of accepted alerts.
COPY deploy/images/ontop/Dockerfile docs/accepted-risks/ontop.md /opt/ifp/tests/image/
RUN python -m unittest discover -s /opt/ifp/tests -t /opt/ifp -v

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
