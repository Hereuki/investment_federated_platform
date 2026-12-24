# ifp/edge - the front door: Caddy plus the built web pages.
# Build context: the repository root.
#
#   docker build -f deploy/images/edge/Dockerfile -t ifp/edge .
#   docker build -f deploy/images/edge/Dockerfile --target test .    the web gate and the route tests

# ---------------------------------------------------------------------------
# The web pages (portal/web): install, test, build - all inside Node containers.
#
# These stages run exactly what portal/web/Dockerfile runs (stages deps, test, build): the same
# files are copied to the same places and the same commands run. The test stage below checks
# that the two files still agree (case W1 of TESTPLAN.md), so the two copies cannot drift apart.
# ---------------------------------------------------------------------------
FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS web-deps
WORKDIR /web
COPY portal/web/package.json portal/web/package-lock.json portal/web/.npmrc ./
RUN npm ci
# The committed OpenAPI document sits next to /web, as portal/api-contract sits next to
# portal/web in the repository (orval.config.mjs reads ../api-contract/portal.openapi.json).
COPY portal/api-contract/portal.openapi.json /api-contract/portal.openapi.json
COPY portal/web/index.html portal/web/tsconfig.json portal/web/vite.config.ts portal/web/orval.config.mjs portal/web/.oxlintrc.json ./
COPY portal/web/public/ ./public/
COPY portal/web/scripts/ ./scripts/
COPY portal/web/src/ ./src/

# The web gate: type check, lint, unit tests, and the committed client equals one generated
# again from the committed OpenAPI document (WEB-01, WEB-02).
FROM web-deps AS web-test
RUN npm run typecheck \
 && npm run lint \
 && npm test \
 && npm run api:check \
 && touch /web/.tests-passed

# The production files, then the check that they are the same for both cells and name no
# other address (WB9). Output: dist/ = index.html, favicon.svg, assets/<name>.<hash>.js|css.
FROM web-deps AS web-build
RUN npm run build && node scripts/check-dist.mjs

# ---------------------------------------------------------------------------
# The door
# ---------------------------------------------------------------------------
FROM caddy:2.11@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7 AS runtime-base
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
# Only the built files: no Node.js, no sources, no node_modules in the door (EDG-17).
COPY --from=web-build /web/dist/ /srv/web/
USER 10001:10001
EXPOSE 8080 8081 8082
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]

# ---------------------------------------------------------------------------
# test: docker build -f deploy/images/edge/Dockerfile --target test .
# Needs the web gate (stage web-test) to have passed, then runs the route tests of the door.
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY --from=web-test /web/.tests-passed /tmp/web-tests-passed
COPY deploy/images/edge/tests/ /opt/ifp/tests/
# For case W1: both Dockerfiles, to compare their web stages.
COPY deploy/images/edge/Dockerfile /opt/ifp/tests/dockerfiles/edge.Dockerfile
COPY portal/web/Dockerfile /opt/ifp/tests/dockerfiles/web.Dockerfile
RUN sh /opt/ifp/tests/run-tests.sh

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
