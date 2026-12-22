# ifp/ontop - Ontop, the PostgreSQL driver, and the Python supervisor.
# Build context: the repository root.
#
# The Ontop image has no Python. The supervisor needs one, so a self-contained
# Python build is added: one archive, pinned by its SHA-256, no package manager.
# The PostgreSQL JDBC driver is pinned the same way.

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
# Unpack, then drop what the supervisor never uses: tests, GUI, installers, headers,
# and the shared library (the python program does not need it; it is for embedding).
RUN mkdir -p /opt/python \
 && tar -xzf /tmp/python.tar.gz -C /opt/python --strip-components=1 \
 && cd /opt/python \
 && rm -rf include share lib/pkgconfig lib/tcl* lib/tk* lib/itcl* lib/thread* lib/libtcl* lib/libtk* \
           lib/libpython3* \
           lib/python3.13/test lib/python3.13/idlelib lib/python3.13/tkinter lib/python3.13/turtledemo \
           lib/python3.13/ensurepip lib/python3.13/pydoc_data lib/python3.13/site-packages/pip* \
           lib/python3.13/config-3.13-* bin/pip* bin/idle* bin/pydoc* bin/2to3* bin/python3*-config \
           lib/python3.13/lib-dynload/_test* lib/python3.13/lib-dynload/_ctypes_test* \
           lib/python3.13/lib-dynload/_tkinter* lib/python3.13/lib-dynload/xxlimited* \
 && PYTHONDONTWRITEBYTECODE=1 /opt/python/bin/python3 -c \
      "import http.server, json, ssl, hashlib, urllib.request, zipfile, unittest, subprocess, sqlite3; print('python ok')" \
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

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp
WORKDIR /opt/ifp
USER 10001:10001
EXPOSE 8000
# The supervisor is the only process at start. It starts no Java in this skeleton.
ENTRYPOINT ["python", "-m", "supervisor"]
CMD []

# ---------------------------------------------------------------------------
# test: docker build -f deploy/images/ontop/Dockerfile --target test .
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY services/ontop-supervisor/tests/ /opt/ifp/tests/
RUN python -m unittest discover -s /opt/ifp/tests -v

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
