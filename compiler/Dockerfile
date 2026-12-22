# The schema compiler (generated-layout.md, section 8). Build context: the repository root.
#   docker build -f compiler/Dockerfile --target out --output type=local,dest=generated .   (writes generated/)
#   docker build -f compiler/Dockerfile --target check .   (fails if the committed generated/ is stale)
#   docker build -f compiler/Dockerfile --target test .    (the check, then the unit tests)
FROM python:3.13-slim AS base
COPY compiler/requirements.txt /opt/compiler/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check --no-deps -r /opt/compiler/requirements.txt && pip check
COPY compiler/compiler /opt/compiler/compiler
ENV PYTHONPATH=/opt/compiler PYTHONDONTWRITEBYTECODE=1
WORKDIR /src

# ---- build: the sources in, the generated files out (/out).
FROM base AS build
COPY ontology /src/ontology
COPY data-products /src/data-products
COPY agents /src/agents
COPY systems /src/systems
COPY policy/caps.yaml /src/policy/caps.yaml
COPY generated/policy /src/generated/policy
RUN python -m compiler build --root /src --out /out

FROM scratch AS out
COPY --from=build /out/ /

# ---- check: the committed generated/ must equal what the sources give.
FROM build AS check
COPY generated /committed
RUN python -m compiler check --root /src --committed /committed

# ---- test: the unit tests.
FROM check AS test
COPY compiler/requirements-test.txt /opt/compiler/requirements-test.txt
RUN pip install --no-cache-dir --disable-pip-version-check --no-deps -r /opt/compiler/requirements-test.txt
COPY compiler/tests /opt/compiler/tests
RUN python -m pytest -q -p no:cacheprovider /opt/compiler/tests
