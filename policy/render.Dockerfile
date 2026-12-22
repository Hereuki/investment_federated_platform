# Renders policy/ into generated/policy/ (stand-in for the compiler's policy step).
# Build context: the repository root.
#   docker build -f policy/render.Dockerfile --target out --output type=local,dest=generated/policy .
#   docker build -f policy/render.Dockerfile --target check .     (fails if generated/policy is stale)
FROM python:3.13-slim AS render
RUN pip install --no-cache-dir --disable-pip-version-check PyYAML==6.0.5
COPY policy /src/policy
COPY agents /src/agents
COPY systems /src/systems
RUN python /src/policy/render_policy.py /src /out

FROM scratch AS out
COPY --from=render /out/ /

FROM render AS check
COPY generated/policy /committed
RUN diff -r -x README.md /out /committed && echo "generated/policy is up to date"
