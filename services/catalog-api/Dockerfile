FROM ifp/python-base
# ifp/catalog-api - build context: the repository root.
#   docker build -f services/catalog-api/Dockerfile -t ifp/catalog-api .
#   docker build -f services/catalog-api/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stages below start from the same image again, with a name.

# ---- service: the files of this image. Of the generated files it holds release.json only
# (docs/contracts/generated-layout.md, 7.1): the fingerprint of the audit event release.loaded.
FROM ifp/python-base AS service
USER root
COPY services/catalog-api/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/catalog-api/app /app/app
COPY services/catalog-api/migrations /app/migrations
COPY generated/release.json /app/generated/release.json
RUN chmod -R u=rwX,go=rX /app/generated && python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# They need no database and no network. The tests with a real PostgreSQL are in l2/
# (compose.test.yaml, checks/l2.sh).
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/catalog-api/tests /app/tests
# Test data only, never in the run-time image: the catalog lists ingestion registers
# (generated-layout.md, 7.11), the walls of each cell, and the release fingerprint.
COPY generated/catalog /app/tests/fixtures/catalog
COPY generated/policy/data.json /app/tests/fixtures/policy/data.json
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
