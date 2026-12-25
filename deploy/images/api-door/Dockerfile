# ifp/api-door - the separate door for other internal systems: Caddy and one Caddyfile.
# Build context: the repository root.
# The port comes from DOOR_PORT (8090 for the EU cell, 8091 for the US cell).

FROM caddy:2.11@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7 AS runtime-base
# The stock binary carries a file capability (bind low ports). The door listens on
# a high port and runs as an ordinary user with "no new privileges", where such a
# binary cannot start. A plain copy has no capability.
RUN cp /usr/bin/caddy /usr/bin/caddy.plain \
 && mv /usr/bin/caddy.plain /usr/bin/caddy \
 && caddy version
# The container runs with a read-only root. Caddy's data and config folders are therefore
# under /tmp, which Compose mounts as a memory file system (docs/contracts/api/edge.md,
# section 2). The Caddyfile keeps its storage there too and never saves its configuration.
ENV XDG_DATA_HOME=/tmp/caddy/data XDG_CONFIG_HOME=/tmp/caddy/config
COPY deploy/images/api-door/Caddyfile /etc/caddy/Caddyfile
COPY --chmod=0755 deploy/images/api-door/start.sh /usr/local/bin/door-start.sh
USER 10001:10001
EXPOSE 8090 8091
CMD ["door-start.sh"]

# ---------------------------------------------------------------------------
# test: docker build -f deploy/images/api-door/Dockerfile --target test .
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY deploy/images/api-door/tests/ /opt/ifp/tests/
RUN sh /opt/ifp/tests/run-tests.sh

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
