FROM ifp/python-base
# The images of the database tests of registry-api (../compose.test.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- registry: the image under test, as services/registry-api/Dockerfile builds it (the
# build context "registry-image" is that image), with the demo policy data and a release
# fingerprint in place of the generated files the repository does not have yet.
FROM registry-image AS registry
COPY services/registry-api/l2/generated /app/generated

# ---- fake-audit: the stand-in for audit-service.
FROM ifp/python-base AS fake-audit
COPY services/registry-api/l2/fake_audit.py /app/fake_audit.py
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fake_audit:app"]

# ---- runner: pytest with the tests of l2/tests. It also holds the service's code and
# migrations, for the cases that run the start of the service against a second database.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/registry-api/app /app/app
COPY services/registry-api/migrations /app/migrations
COPY services/registry-api/l2/generated /app/generated
COPY services/registry-api/l2/tests /app/tests
RUN mkdir /state && chown 10001:10001 /state
USER 10001:10001
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not phase"]
