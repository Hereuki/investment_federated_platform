FROM ifp/python-base
# The images of the database and stack tests of projection-builder (../compose.test.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- fakes: the stand-ins for audit-service and the embedding server.
FROM ifp/python-base AS fakes
COPY services/projection-builder/l2/fake_audit.py /app/fake_audit.py
COPY services/projection-builder/l2/fake_embedding.py /app/fake_embedding.py
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fake_audit:app"]

# ---- builder-wrongtest (BLD-16): ifp/projection-builder exactly as its Dockerfile builds it,
# with one expected value of the Risk test form changed, so a publish test fails.
FROM ifp/python-base AS builder-wrongtest
USER root
COPY services/projection-builder/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY generated/builder /app/generated/builder
COPY generated/templates /app/generated/templates
COPY generated/questions/*.tests.json /app/generated/questions/
COPY generated/contracts /app/generated/contracts
COPY generated/policy/data.json /app/generated/policy/data.json
COPY generated/release.json /app/generated/release.json
COPY services/projection-builder/app /app/app
COPY services/projection-builder/l2/wrong_expectation.py /tmp/wrong_expectation.py
RUN python /tmp/wrong_expectation.py /app/generated/questions/risk.tests.json && rm /tmp/wrong_expectation.py \
 && python -m compileall -q /app/app
USER 10001:10001
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- runner: pytest with the tests of l2/tests, the builder's code and the generated files as
# the image holds them.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt && pip check
COPY generated/builder /app/generated/builder
COPY generated/templates /app/generated/templates
COPY generated/questions/*.tests.json /app/generated/questions/
COPY generated/contracts /app/generated/contracts
COPY generated/policy/data.json /app/generated/policy/data.json
COPY generated/release.json /app/generated/release.json
COPY services/projection-builder/app /app/app
COPY services/projection-builder/l2/tests /app/tests
USER 10001:10001
ENV PYTHONPATH=/app
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
