FROM ifp/python-base
# ifp/session-service - build context: the repository root.
#   docker build -f services/session-service/Dockerfile -t ifp/session-service .
#   docker build -f services/session-service/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stages below start from the same image again, with a name.

# ---- generated: the generated files this image holds (api/session-service.md, 2;
# generated-layout.md, 7.1): policy/data.json, contracts/ and release.json. Nothing else of
# this stage stays in the image.
FROM ifp/python-base AS generated
USER root
COPY generated /src/generated
RUN mkdir -p /out/policy \
 && cp /src/generated/policy/data.json /out/policy/data.json \
 && cp /src/generated/release.json /out/release.json \
 && cp -R /src/generated/contracts /out/contracts \
 && chmod -R u=rwX,go=rX /out

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/session-service/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/session-service/app /app/app
COPY services/session-service/migrations /app/migrations
COPY --from=generated /out /app/generated
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# They need no database and no network: the database, the audit service and Keycloak are
# stand-ins inside the tests. The policy engine is the real one: the opa binary of the
# platform's image (openpolicyagent/opa, the version of deploy/images/opa/Dockerfile) with the
# generated bundle, started by the tests on 127.0.0.1. The tests with a real PostgreSQL are in
# l2/ (compose.test.yaml).
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY --from=openpolicyagent/opa:1.23.3@sha256:012b67c82077e3cefb3e461a619d76f02edc1ecac8bb6c5eb1488946ecf92b74 /opa /usr/local/bin/opa
COPY generated/policy/bundle /opt/opa/bundle
COPY services/session-service/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
