FROM ifp/python-base
# ifp/llm-gateway - build context: the repository root.
#   docker build -f services/llm-gateway/Dockerfile -t ifp/llm-gateway .
#   docker build -f services/llm-gateway/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stages below start from the same image again, with a name.

# ---- generated: the generated files this image holds (api/llm-gateway.md, 2;
# generated-layout.md, 7.1): contracts/, instructions/, mcp/, policy/data.json, release.json.
# Nothing else of this stage stays in the image.
FROM ifp/python-base AS generated
USER root
COPY generated /src/generated
RUN mkdir -p /out/policy \
 && cp /src/generated/policy/data.json /out/policy/data.json \
 && cp /src/generated/release.json /out/release.json \
 && cp -R /src/generated/contracts /out/contracts \
 && cp -R /src/generated/instructions /out/instructions \
 && cp -R /src/generated/mcp /out/mcp \
 && chmod -R u=rwX,go=rX /out

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/llm-gateway/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/llm-gateway/app /app/app
COPY --from=generated /out /app/generated
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# They need no network but the loopback: session-service and audit-service are stand-ins inside
# the tests; fake-anthropic and llm-egress are the real programs, started on 127.0.0.1. The
# policy engine is the real one: the opa binary of the platform's image (openpolicyagent/opa,
# the version of deploy/images/opa/Dockerfile) with the generated bundle, started by the tests
# on 127.0.0.1.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY --from=openpolicyagent/opa:1.23.3@sha256:012b67c82077e3cefb3e461a619d76f02edc1ecac8bb6c5eb1488946ecf92b74 /opa /usr/local/bin/opa
COPY generated/policy/bundle /opt/opa/bundle
COPY generated/questions /opt/test-data/questions
# The hosted route's tests (tests/test_hosted.py) send the vendor's SDK through the real proxy
# to the real fake server: both programs are started by the tests on 127.0.0.1, from here.
COPY tests/fake-anthropic/app /opt/test-servers/fake-anthropic/app
COPY services/llm-egress/app /opt/test-servers/llm-egress/app
COPY services/llm-gateway/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
