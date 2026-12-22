# ifp/edge - the front door: Caddy plus the built web pages.
# Build context: the repository root.

# ---------------------------------------------------------------------------
# The web pages (portal/web): install, test, build - all inside Node containers.
# ---------------------------------------------------------------------------
FROM node:26-alpine AS web-deps
WORKDIR /web
COPY portal/web/package.json portal/web/package-lock.json portal/web/.npmrc ./
RUN npm ci
COPY portal/web/index.html portal/web/tsconfig.json portal/web/vite.config.ts ./
COPY portal/web/src/ ./src/

FROM web-deps AS web-test
RUN npm run typecheck && npm test && touch /web/.tests-passed

FROM web-deps AS web-build
RUN npm run build

# ---------------------------------------------------------------------------
# The door
# ---------------------------------------------------------------------------
FROM caddy:2.11 AS runtime-base
# The stock binary carries a file capability (bind low ports). The door listens on
# 8080-8082 and runs as an ordinary user with "no new privileges", where such a
# binary cannot start. A plain copy has no capability.
RUN cp /usr/bin/caddy /usr/bin/caddy.plain \
 && mv /usr/bin/caddy.plain /usr/bin/caddy \
 && caddy version
# The container runs with a read-only root. Caddy's data and config folders are therefore
# under /tmp, which Compose mounts as a memory file system (docs/contracts/api/edge.md,
# section 2). The Caddyfile keeps its storage there too and never saves its configuration.
ENV XDG_DATA_HOME=/tmp/caddy/data XDG_CONFIG_HOME=/tmp/caddy/config
COPY deploy/images/edge/Caddyfile /etc/caddy/Caddyfile
COPY --from=web-build /web/dist/ /srv/web/
USER 10001:10001
EXPOSE 8080 8081 8082
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]

# ---------------------------------------------------------------------------
# test: docker build -f deploy/images/edge/Dockerfile --target test .
# Runs the web unit tests (stage web-test) and the route tests of the door.
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY --from=web-test /web/.tests-passed /tmp/web-tests-passed
COPY deploy/images/edge/tests/ /opt/ifp/tests/
RUN sh /opt/ifp/tests/run-tests.sh

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
