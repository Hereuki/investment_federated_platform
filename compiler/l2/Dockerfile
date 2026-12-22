FROM ifp/python-base
# The runner of the compiler's L2 case CMP-13 (compose.test.yaml). Build context: the repository
# root. It holds the committed record-table migrations and the tests; nothing of it is part of the
# platform.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY generated/db/record /app/migrations
COPY compiler/l2/tests /app/tests
USER 10001:10001
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "/app/tests"]
