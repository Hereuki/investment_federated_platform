FROM ifp/python-base
# ifp/ingest - build context: the repository root.
#   docker build -f services/ingest/Dockerfile -t ifp/ingest .
#   docker build -f services/ingest/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/ingest/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
# The generated files ingestion reads (docs/contracts/api/ingest.md, A2).
COPY generated/db/record /app/generated/db/record
COPY generated/ingest /app/generated/ingest
COPY generated/checks /app/generated/checks
COPY generated/catalog /app/generated/catalog
COPY generated/policy/data.json /app/generated/policy/data.json
COPY generated/release.json /app/generated/release.json
COPY services/ingest/app /app/app
RUN python -m compileall -q /app/app
USER 10001:10001
CMD ["python", "-m", "app.cli", "run"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/ingest/tests /app/tests
# The registration bodies of catalog-api's own tests, to compare with (read only).
COPY services/catalog-api/tests/demo.py /app/tests/catalog_demo.py
USER 10001:10001
ENV CATALOG_FIXTURES=/app/generated
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
