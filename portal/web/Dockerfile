# ifp/web-dev - the React development server with live reload (profile "dev" only).
# Build context: the repository root.
# The default start does not use this image: the front door (ifp/edge) builds and
# serves the pages itself.

# lock: makes package-lock.json again after a change to package.json. Not part of the image.
#   docker build -f portal/web/Dockerfile --target lock --output type=local,dest=portal/web .
FROM node:26-alpine AS lock-make
WORKDIR /web
COPY portal/web/package.json portal/web/.npmrc ./
RUN npm install --package-lock-only

FROM scratch AS lock
COPY --from=lock-make /web/package-lock.json /package-lock.json

FROM node:26-alpine AS deps
WORKDIR /web
COPY portal/web/package.json portal/web/package-lock.json portal/web/.npmrc ./
RUN npm ci
COPY portal/web/index.html portal/web/tsconfig.json portal/web/vite.config.ts ./
COPY portal/web/src/ ./src/

# test: docker build -f portal/web/Dockerfile --target test .
FROM deps AS test
RUN npm run typecheck && npm test

# runtime (default target)
FROM deps AS runtime
RUN chown -R node:node /web
USER node
EXPOSE 5173
CMD ["npm", "run", "dev"]
