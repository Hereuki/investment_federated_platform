# A PostgreSQL with one hand-made fixture build (serving-db stand-in) for compose.test.yaml.
# Build context: the repository root.
FROM pgvector/pgvector:1.0.0-pg18
COPY services/query-api/itest/builds.sql /docker-entrypoint-initdb.d/10-builds.sql
