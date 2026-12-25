FROM ifp/python-base
# ifp-t46/steward-runner - the test runner of the steward route's L2 (branch 46). Build context:
# the repository root. It holds the steward loader's code (run in-process as each role), the
# generated record migrations, and the L2 tests. Nothing of it is part of the platform.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt && pip check
COPY generated/db/record /app/generated/db/record
COPY services/steward-loader/app /app/app
COPY services/neo4j-supervisor/steward/l2/tests /app/tests
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1
WORKDIR /app/tests
USER 10001:10001
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rxX"]
