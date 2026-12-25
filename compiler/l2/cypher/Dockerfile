FROM ifp/python-base
# The runner of the compiler's Cypher L2 cases (compose.cypher.yaml). Build context: the repository
# root. It holds the compiler, its source folders and the L1 fixtures; nothing of it is part of the
# platform.
FROM ifp/python-base AS runner
USER root
COPY compiler/requirements.txt /opt/compiler/requirements.txt
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt -r /opt/compiler/requirements.txt && pip check
COPY ontology /src/ontology
COPY data-products /src/data-products
COPY agents /src/agents
COPY systems /src/systems
COPY policy /src/policy
COPY generated/db/record /src/generated/db/record
COPY compiler/compiler /opt/compiler/compiler
COPY compiler/tests /opt/compiler/tests
COPY compiler/l2/cypher/tests /app/tests
ENV PYTHONPATH=/opt/compiler:/opt/compiler/tests IFP_REPO_ROOT=/src
USER 10001:10001
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "/app/tests"]
