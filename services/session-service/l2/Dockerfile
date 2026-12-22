FROM ifp/python-base
# The images of the database tests of session-service (../compose.test.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- fake-audit: the stand-in for audit-service.
FROM ifp/python-base AS fake-audit
COPY services/session-service/l2/fake_audit.py /app/fake_audit.py
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fake_audit:app"]

# ---- fake-keycloak: a realm key, its JWKS at Keycloak's address, a test path that signs.
FROM ifp/python-base AS fake-keycloak
COPY services/session-service/l2/fake_keycloak.py /app/fake_keycloak.py
EXPOSE 8080
CMD ["python", "-m", "ifp_common.serve", "fake_keycloak:app", "--port", "8080"]

# ---- runner: pytest with the tests of l2/tests.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/session-service/l2/tests /app/tests
USER 10001:10001
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs", "-m", "not phase"]
