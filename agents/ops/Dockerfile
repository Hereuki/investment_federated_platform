FROM ifp/agent-runtime
# ifp/agent-ops - build context: the repository root.
#   docker build -f agents/ops/Dockerfile -t ifp/agent-ops .
#   docker build -f agents/ops/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every agent image: the Compose files make the name ifp/agent-runtime
# resolve to the runtime image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# A team layer is files only (api/agent-runtime.md, section 8): the agent stage sets
# AGENT_IMAGE and copies agent.yaml and the five generated files of section 3, nothing else.
# The runtime's image test (agents/_runtime/tests/test_team_layer.py, and checks/l2.sh on the
# built images) fails on any other line.

# ---- agent: the platform runtime plus the team layer of the Ops agent.
FROM ifp/agent-runtime AS agent
ENV AGENT_IMAGE=ops
COPY agents/ops/agent.yaml /app/agent.yaml
COPY generated/contracts/ops.json /app/generated/contracts/ops.json
COPY generated/mcp/ops.tools.json /app/generated/mcp/ops.tools.json
COPY generated/openapi/ops.openapi.json /app/generated/openapi/ops.openapi.json
COPY generated/instructions/ops.md /app/generated/instructions/ops.md
COPY generated/questions/ops.json /app/generated/questions/ops.json

# ---- test: the unit tests run while this stage is built. Build with --target test.
# The test form (expected values) and the compiled templates are test data here only.
FROM agent AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY generated/questions/ops.tests.json /opt/test-data/ops.tests.json
COPY generated/templates/ops /opt/test-data/templates/ops
COPY agents/ops/contract.yaml /opt/test-data/contract.yaml
COPY agents/ops/projection.yaml /opt/test-data/projection.yaml
COPY agents/ops/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM agent
