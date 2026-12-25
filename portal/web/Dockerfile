# portal/web - the React application (docs/contracts/api/web.md).
# Build context: the repository root. Node.js runs only inside these stages.
#
#   docker build -f portal/web/Dockerfile --target test .     type check, lint, unit tests, WEB-02
#   docker build -f portal/web/Dockerfile --target build .    production build + dist check (WB9)
#   docker build -f portal/web/Dockerfile --target dist --output type=local,dest=<folder> .
#                                                              the built files alone (dist/)
#   docker build -f portal/web/Dockerfile -t ifp/web-dev .    the development server (profile "dev")
#
# The default start does not use this image: the front door (deploy/images/edge/Dockerfile)
# builds the pages itself and serves them from /srv/web.

# lock: makes package-lock.json again after a change to package.json. Not part of the image.
#   docker build -f portal/web/Dockerfile --target lock --output type=local,dest=portal/web .
FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS lock-make
WORKDIR /web
COPY portal/web/package.json portal/web/.npmrc ./
RUN npm install --package-lock-only

FROM scratch AS lock
COPY --from=lock-make /web/package-lock.json /package-lock.json

FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS deps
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

# test: WEB-01 (type check, lint, unit tests) and WEB-02 (the committed client equals one
# generated again from the committed OpenAPI document). The build fails if any step fails.
FROM deps AS test
RUN npm run typecheck \
 && npm run lint \
 && npm test \
 && npm run api:check

# build: the production files, then the check that they are the same for both cells and
# name no other address (WB9, web.md 4.2).
FROM deps AS build
RUN npm run build && node scripts/check-dist.mjs

# dist: only the built files, for --output or COPY --from (dist/ = /srv/web of the front door).
FROM scratch AS dist
COPY --from=build /web/dist/ /

# runtime (default target): the Vite development server with live reload, as user node.
FROM deps AS runtime
RUN chown -R node:node /web
USER node
EXPOSE 5173
CMD ["npm", "run", "dev"]
