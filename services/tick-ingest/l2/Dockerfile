FROM ifp/python-base
# The images of the L2 tests of tick-ingest (../compose.test.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- fake-control: the stand-in for audit-service and catalog-api.
FROM ifp/python-base AS fake-control
COPY services/tick-ingest/l2/fake_control.py /app/fake_control.py
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fake_control:app"]

# ---- runner: pytest with l2/tests, a Kafka client to publish ticks and read the group's
# offsets, the generated files the preparation needs, and the record migrations.
FROM ifp/python-base AS runner
USER root
COPY services/tick-ingest/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt \
 && pip install --no-deps -r /opt/ifp/requirements-test.txt && pip check
COPY generated/db/record /app/generated/db/record
COPY generated/ingest/market.ticks.plan.json /app/generated/ingest/market.ticks.plan.json
COPY generated/policy/data.json /app/generated/policy/data.json
COPY services/tick-ingest/l2 /app/l2
RUN mkdir /state && chown 10001:10001 /state
USER 10001:10001
ENV PYTHONPATH=/app/l2/tests
WORKDIR /app/l2/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "main"]
