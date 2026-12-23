FROM ifp/python-base
# ifp/tick-ingest - build context: the repository root.
#   docker build -f services/tick-ingest/Dockerfile -t ifp/tick-ingest .
#   docker build -f services/tick-ingest/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/tick-ingest/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
# The generated files tick-ingest reads (docs/contracts/api/stream.md, 6.1).
COPY generated/ingest/market.ticks.plan.json /app/generated/ingest/market.ticks.plan.json
COPY generated/checks/market.ticks.checks.json /app/generated/checks/market.ticks.checks.json
COPY generated/policy/data.json /app/generated/policy/data.json
COPY generated/release.json /app/generated/release.json
# The subjects of market.ticks: the generators' helper package (app/generated.py, load_subjects).
COPY data-products/_lib/seedlib /app/data-products/_lib/seedlib
# The migrations of live-db (stream.md 6.4), applied at start as live_owner.
COPY services/tick-ingest/migrations /app/migrations
COPY services/tick-ingest/app /app/app
RUN python -m compileall -q /app/app /app/data-products
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/tick-ingest/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
