# Render and check the Compose files with nothing on the host but Docker.
# The build context is the repository root. No folder is mounted: files go in
# with COPY and come out with "docker build --output".
#
#   Write the Compose files again from docs/contracts/topology.yaml:
#     docker build -f tools/render.Dockerfile --target export --output type=local,dest=. .
#
#   Fail if the committed Compose files are stale:
#     docker build -f tools/render.Dockerfile --target check .
#
#   Run the Compose tests (tests/compose), which include the stale check:
#     docker build -f tools/render.Dockerfile --target test .
#
# This image is a developer tool. It is not part of "docker compose up".

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS base
ENV PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
WORKDIR /work
COPY tools/render.requirements.txt tools/render.requirements.txt
RUN pip install --no-cache-dir --no-deps -r tools/render.requirements.txt
COPY docs/contracts/topology.yaml docs/contracts/topology.yaml
COPY tools/render_compose.py tools/render_compose.py
# The folder systems/ (registered systems) adds identities to identities.json. It does not
# exist in every branch, and COPY fails on a missing folder, so it is read from the build
# context through a mount and copied only when it is there.
RUN --mount=type=bind,target=/repo \
    mkdir -p systems && if [ -d /repo/systems ]; then cp -r /repo/systems/. systems/; fi

# Renders into /out. Nothing committed is read, so this works on stale files too.
FROM base AS render
RUN python tools/render_compose.py --out /out

# Only the rendered files, at their repository paths. Use with --output.
FROM scratch AS export
COPY --from=render /out/ /

# Fails, and prints the difference, when a committed file is not what the renderer writes.
FROM base AS check
COPY compose.yaml compose.yaml
COPY deploy/compose/ deploy/compose/
RUN python tools/render_compose.py --check

# The Compose tests. Last stage, so a plain "docker build -f tools/render.Dockerfile ." runs them.
FROM check AS test
COPY docs/contracts/tokens.md docs/contracts/tokens.md
COPY .gitattributes .gitignore .dockerignore ./
COPY tests/compose/ tests/compose/
# CPS-09 reads the barrier suite's list of blocked pairs; CPS-31 reads every Dockerfile and Compose
# file of the repository (branch 39). They come from the build context through a mount, as above.
COPY tests/wall/app/cases.py tests/wall/app/cases.py
RUN --mount=type=bind,target=/repo cd /repo && \
    find . \( -name .git -o -name .claude -o -name node_modules \) -prune -o -type f \
      \( -name Dockerfile -o -name 'Dockerfile.*' -o -name '*.Dockerfile' -o -name 'compose*.yaml' -o -name 'compose*.yml' \) \
      -print | while read -r f; do mkdir -p "/work/repo-files/$(dirname "$f")" && cp "$f" "/work/repo-files/$f"; done
ENV IFP_REPO_FILES=/work/repo-files
RUN python -m pytest -q -p no:cacheprovider tests/compose
