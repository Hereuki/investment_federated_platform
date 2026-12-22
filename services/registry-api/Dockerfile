FROM ifp/python-base
# ifp/registry-api - build context: the repository root.
#   docker build -f services/registry-api/Dockerfile -t ifp/registry-api .
#   docker build -f services/registry-api/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stages below start from the same image again, with a name.

# ---- generated: the generated files this image holds (docs/contracts/generated-layout.md, 7.1):
# policy/data.json, contracts/ and release.json. Today the repository has only the policy data;
# the compiler branch adds the other two. Each is copied when it exists, so this file does not
# change when they arrive. Nothing else of this stage stays in the image.
FROM ifp/python-base AS generated
USER root
COPY generated /src/generated
RUN mkdir -p /out/policy \
 && cp /src/generated/policy/data.json /out/policy/data.json \
 && if [ -f /src/generated/release.json ]; then cp /src/generated/release.json /out/release.json; fi \
 && if [ -d /src/generated/contracts ]; then cp -R /src/generated/contracts /out/contracts; fi \
 && chmod -R u=rwX,go=rX /out

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/registry-api/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/registry-api/app /app/app
COPY services/registry-api/migrations /app/migrations
COPY --from=generated /out /app/generated
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# They need no database and no network. The tests with a real PostgreSQL are in l2/
# (compose.test.yaml).
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/registry-api/tests /app/tests
# The policy data and the release fingerprint the tests use: the same files the database
# tests bake into their image.
COPY services/registry-api/l2/generated /app/tests/fixtures/generated
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
