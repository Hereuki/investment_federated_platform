FROM ifp/agent-runtime
# ifp/agent-trading - build context: the repository root.
#   docker build -f agents/trading/Dockerfile -t ifp/agent-trading .
#   docker build -f agents/trading/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every agent image: the Compose files make the name ifp/agent-runtime
# resolve to the runtime image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# A team layer is files only (api/agent-runtime.md, section 8): the agent stage sets
# AGENT_IMAGE and copies agent.yaml and the five generated files of section 3, nothing else.
# The runtime's image test (agents/_runtime/tests/test_team_layer.py, and checks/l2.sh on the
# built images) fails on any other line.

# ---- agent: the platform runtime plus the team layer of the Trading agent.
FROM ifp/agent-runtime AS agent
ENV AGENT_IMAGE=trading
COPY agents/trading/agent.yaml /app/agent.yaml
COPY generated/contracts/trading.json /app/generated/contracts/trading.json
COPY generated/mcp/trading.tools.json /app/generated/mcp/trading.tools.json
COPY generated/openapi/trading.openapi.json /app/generated/openapi/trading.openapi.json
COPY generated/instructions/trading.md /app/generated/instructions/trading.md
COPY generated/questions/trading.json /app/generated/questions/trading.json

# ---- test: the unit tests run while this stage is built. Build with --target test.
# The test form (expected values) and the compiled templates are test data here only.
FROM agent AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY generated/questions/trading.tests.json /opt/test-data/trading.tests.json
COPY generated/templates/trading /opt/test-data/templates/trading
COPY agents/trading/contract.yaml /opt/test-data/contract.yaml
COPY agents/trading/projection.yaml /opt/test-data/projection.yaml
COPY agents/trading/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM agent
