FROM ifp/agent-runtime
# ifp/agent-risk - build context: the repository root.
#   docker build -f agents/risk/Dockerfile -t ifp/agent-risk .
#   docker build -f agents/risk/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every agent image: the Compose files make the name ifp/agent-runtime
# resolve to the runtime image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# A team layer is files only (api/agent-runtime.md, section 8): the agent stage sets
# AGENT_IMAGE and copies agent.yaml and the five generated files of section 3, nothing else.
# The runtime's image test (agents/_runtime/tests/test_team_layer.py, and checks/l2.sh on the
# built images) fails on any other line.

# ---- agent: the platform runtime plus the team layer of the Risk agent.
FROM ifp/agent-runtime AS agent
ENV AGENT_IMAGE=risk
COPY agents/risk/agent.yaml /app/agent.yaml
COPY generated/contracts/risk.json /app/generated/contracts/risk.json
COPY generated/mcp/risk.tools.json /app/generated/mcp/risk.tools.json
COPY generated/openapi/risk.openapi.json /app/generated/openapi/risk.openapi.json
COPY generated/instructions/risk.md /app/generated/instructions/risk.md
COPY generated/questions/risk.json /app/generated/questions/risk.json

# ---- test: the unit tests run while this stage is built. Build with --target test.
# The test form (expected values) and the compiled templates are test data here only.
FROM agent AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY generated/questions/risk.tests.json /opt/test-data/risk.tests.json
COPY generated/templates/risk /opt/test-data/templates/risk
COPY agents/risk/contract.yaml /opt/test-data/contract.yaml
COPY agents/risk/projection.yaml /opt/test-data/projection.yaml
COPY agents/risk/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM agent
