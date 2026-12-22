FROM ifp/python-base
# The images of the database tests of ingest-batch (../compose.test.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- fake-audit: the stand-in for audit-service.
FROM ifp/python-base AS fake-audit
COPY services/ingest/l2/fake_audit.py /app/fake_audit.py
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fake_audit:app"]

# ---- regenerate (ING-18): the repository's own compiler, run on the sources with one class
# added to the ontology. What it writes into db/record/ is the migration a new class gives.
FROM ifp/python-base AS regenerate
USER root
COPY compiler/requirements.txt /opt/compiler/requirements.txt
RUN pip install --no-deps -r /opt/compiler/requirements.txt && pip check
COPY compiler/compiler /opt/compiler/compiler
ENV PYTHONPATH=/opt/compiler
COPY ontology /src/ontology
COPY data-products /src/data-products
COPY agents /src/agents
COPY systems /src/systems
COPY policy /src/policy
COPY generated /src/generated
COPY services/ingest/l2/new_class.ttl /tmp/new_class.ttl
COPY services/ingest/l2/new_class_shape.ttl /tmp/new_class_shape.ttl
RUN cat /tmp/new_class.ttl >> /src/ontology/instruments/classes.ttl \
 && cat /tmp/new_class_shape.ttl >> /src/ontology/instruments/shapes.ttl \
 && python -m compiler build --root /src --out /out \
 && ls /out/db/record

# ---- runner: pytest with the tests of l2/tests. It also holds the service's code and the
# generated files (as the image has them), the regenerated record migrations of ING-18, and the
# catalog's demo bodies.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt && pip check
COPY generated/db/record /app/generated/db/record
COPY generated/ingest /app/generated/ingest
COPY generated/checks /app/generated/checks
COPY generated/catalog /app/generated/catalog
COPY generated/policy/data.json /app/generated/policy/data.json
COPY generated/release.json /app/generated/release.json
COPY generated/builder /app/fixtures/builder
COPY --from=regenerate /out/db/record /app/fixtures/regenerated/db/record
COPY services/ingest/app /app/app
COPY services/catalog-api/tests/demo.py /app/tests/catalog_demo.py
COPY services/ingest/tests/conftest.py /app/unit/conftest.py
COPY services/ingest/l2/tests /app/tests
RUN mkdir /state && chown 10001:10001 /state
USER 10001:10001
ENV CATALOG_FIXTURES=/app/generated PYTHONPATH=/app
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not phase"]
