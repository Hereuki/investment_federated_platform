FROM ifp/python-base
# ifp/query-api - build context: the repository root.
#   docker build -f services/query-api/Dockerfile -t ifp/query-api .
#   docker build -f services/query-api/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stages below start from the same image again, with a name.

# ---- generated: the generated files this image holds (api/query-api.md, 2): contracts/,
# templates/, openapi/, mcp/, policy/data.json, release.json, plans/ and graph/label_map.json (query
# plans, branch 56b); and catalog/glossary.json, which
# says which classes describe a person (the data subjects of an audit payload). Never the
# test form of the questions: the expected answers stay with the builder.
FROM ifp/python-base AS generated
USER root
COPY generated /src/generated
RUN mkdir -p /out/policy /out/catalog \
 && cp /src/generated/policy/data.json /out/policy/data.json \
 && cp /src/generated/release.json /out/release.json \
 && cp /src/generated/catalog/glossary.json /out/catalog/glossary.json \
 && cp -R /src/generated/contracts /out/contracts \
 && cp -R /src/generated/templates /out/templates \
 && cp -R /src/generated/openapi /out/openapi \
 && cp -R /src/generated/mcp /out/mcp \
 && if [ -d /src/generated/graph/deny ]; then mkdir -p /out/graph && cp -R /src/generated/graph/deny /out/graph/deny; fi \
 && mkdir -p /out/graph && cp /src/generated/graph/label_map.json /out/graph/label_map.json \
 && if [ -d /src/generated/plans ]; then cp -R /src/generated/plans /out/plans; fi \
 && chmod -R u=rwX,go=rX /out

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/query-api/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/query-api/app /app/app
COPY --from=generated /out /app/generated
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# They need no network: session-service, audit-service, registry-api, the Neo4j slot and the
# build's tables are stand-ins inside the tests. The policy engine is the real one: the opa
# binary of the platform's image (the version of deploy/images/opa/Dockerfile) with the
# generated bundle, started by the tests on 127.0.0.1. The test form of the questions is
# copied here only, to check the expected answer the slice check carries.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY --from=openpolicyagent/opa:1.23.3@sha256:012b67c82077e3cefb3e461a619d76f02edc1ecac8bb6c5eb1488946ecf92b74 /opa /usr/local/bin/opa
COPY generated/policy/bundle /opt/opa/bundle
COPY generated/questions /opt/test-data/questions
COPY services/query-api/checks /app/checks
COPY services/query-api/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
# Extra packages of this image: services/query-api/requirements.txt (the official MCP Python SDK
# and what it pulls in, each pinned), installed in the stage "service" with "pip install
# --no-deps" and "pip check". The shared packages (FastAPI, Uvicorn, httpx, psycopg, pydantic,
# PyJWT, cryptography) come from the base image: libs/ifp_common/requirements.txt.
