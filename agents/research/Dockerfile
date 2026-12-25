FROM ifp/agent-runtime
# ifp/agent-research - build context: the repository root.
#   docker build -f agents/research/Dockerfile -t ifp/agent-research .
#   docker build -f agents/research/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every agent image: the Compose files make the name ifp/agent-runtime
# resolve to the runtime image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# A team layer is files only (api/agent-runtime.md, section 8): the agent stage sets
# AGENT_IMAGE and copies agent.yaml and the five generated files of section 3, nothing else.
# The runtime's image test (agents/_runtime/tests/test_team_layer.py, and checks/l2.sh on the
# built images) fails on any other line.

# ---- agent: the platform runtime plus the team layer of the Research agent.
FROM ifp/agent-runtime AS agent
ENV AGENT_IMAGE=research
COPY agents/research/agent.yaml /app/agent.yaml
COPY generated/contracts/research.json /app/generated/contracts/research.json
COPY generated/mcp/research.tools.json /app/generated/mcp/research.tools.json
COPY generated/openapi/research.openapi.json /app/generated/openapi/research.openapi.json
COPY generated/instructions/research.md /app/generated/instructions/research.md
COPY generated/questions/research.json /app/generated/questions/research.json

# ---- test: the unit tests run while this stage is built. Build with --target test.
# The test form (expected values) and the compiled templates are test data here only.
FROM agent AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY generated/questions/research.tests.json /opt/test-data/research.tests.json
COPY generated/templates/research /opt/test-data/templates/research
COPY agents/research/contract.yaml /opt/test-data/contract.yaml
COPY agents/research/projection.yaml /opt/test-data/projection.yaml
# Branches 47 and 48: the team's source files for tests/test_cypher_templates.py (the Cypher
# rewrites, the graph operations, their questions and the parity answers).
COPY agents/research/contract.yaml agents/research/questions.yaml agents/research/instructions.md /opt/test-data/source/
COPY agents/research/templates /opt/test-data/source/templates
COPY agents/research/parity/expected.yaml /opt/test-data/source/parity/expected.yaml
COPY agents/research/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM agent
