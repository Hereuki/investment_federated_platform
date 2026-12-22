FROM ifp/python-base
# The images of the service and stack tests of query-api (../compose.test.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- fakes: the registry that points a session at a build of another wall scope (QRY-12), and
# the builder's stand-in of the embedding server (the builds need vectors; query-api does not
# call the embedding server in this branch).
FROM ifp/python-base AS fakes
COPY services/query-api/l2/fake_registry.py /app/fake_registry.py
COPY services/projection-builder/l2/fake_embedding.py /app/fake_embedding.py
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fake_registry:app"]

# ---- runner: pytest with the tests of l2/tests, the slice check, the schema checker of the
# service and the generated files the tests compare with (the test form of the questions is the
# builder's; it is here only, as test data).
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt && pip check
COPY generated/contracts /app/generated/contracts
COPY generated/templates /app/generated/templates
COPY generated/openapi /app/generated/openapi
COPY generated/questions /app/generated/questions
COPY generated/policy/data.json /app/generated/policy/data.json
COPY generated/release.json /app/generated/release.json
COPY services/query-api/app/schema.py /app/app/schema.py
COPY services/query-api/checks/slice_check.py /app/checks/slice_check.py
COPY services/query-api/l2/tests /app/tests
RUN touch /app/app/__init__.py
USER 10001:10001
ENV PYTHONPATH=/app
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
