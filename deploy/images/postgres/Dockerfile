# ifp/postgres - one image for every database server of the platform.
# Build context: the repository root.
#
# It adds three things to the PostgreSQL image:
#   1. the first-start scripts of every server kind (deploy/db/<IFP_DB_ROLE>/),
#   2. a small entrypoint that refuses a wrong or incomplete configuration before
#      any data is written,
#   3. a guard in front of pg_isready, so "healthy" is only reported after the
#      first-start scripts have finished.

FROM pgvector/pgvector:1.0.0-pg18@sha256:63e9cea029fb69c2afb405eadc3e39e40d0619028d7745d203c04fd3352d3f2d AS runtime-base

COPY deploy/db/ /opt/ifp/db/
COPY --chmod=0755 deploy/images/postgres/ifp-entrypoint.sh /usr/local/bin/ifp-entrypoint.sh
COPY --chmod=0755 deploy/images/postgres/pg_isready.sh /usr/local/bin/pg_isready
COPY --chmod=0755 deploy/images/postgres/00-ifp-first-start.sh /docker-entrypoint-initdb.d/00-ifp-first-start.sh

ENTRYPOINT ["ifp-entrypoint.sh"]
CMD ["postgres"]

# ---------------------------------------------------------------------------
# test: starts every server kind once inside the build and checks it.
#   docker build -f deploy/images/postgres/Dockerfile --target test .
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY --chmod=0755 deploy/images/postgres/tests/ /opt/ifp/tests/
RUN /opt/ifp/tests/run-tests.sh

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
