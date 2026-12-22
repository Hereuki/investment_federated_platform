FROM ifp/python-base
# The images of the database tests of catalog-api (../compose.test.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- fake-audit: the stand-in for audit-service.
FROM ifp/python-base AS fake-audit
COPY services/catalog-api/l2/fake_audit.py /app/fake_audit.py
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fake_audit:app"]

# ---- runner: pytest with the tests of l2/tests. It also holds the service's code and
# migrations, for the cases that run the start of the service against a second database, and
# the demo catalog lists (generated-layout.md, 7.11) that ingestion would register.
FROM ifp/python-base AS runner
USER root
COPY services/catalog-api/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt -r /opt/ifp/requirements-test.txt && pip check
COPY services/catalog-api/app /app/app
COPY services/catalog-api/migrations /app/migrations
COPY generated/release.json /app/generated/release.json
COPY generated/catalog /app/fixtures/catalog
COPY generated/policy/data.json /app/fixtures/policy/data.json
COPY services/catalog-api/tests/demo.py /app/tests/demo.py
COPY services/catalog-api/l2/tests /app/tests
RUN mkdir /state && chown 10001:10001 /state
USER 10001:10001
ENV CATALOG_FIXTURES=/app/fixtures
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not phase"]
