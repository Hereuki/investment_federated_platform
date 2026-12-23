FROM ifp/agent-runtime
# ifp/agent-client - build context: the repository root.
#   docker build -f agents/client/Dockerfile -t ifp/agent-client .
#   docker build -f agents/client/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every agent image: the Compose files make the name ifp/agent-runtime
# resolve to the runtime image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# A team layer is files only (api/agent-runtime.md, section 8): the agent stage sets
# AGENT_IMAGE and copies agent.yaml and the five generated files of section 3, nothing else.
# The runtime's image test (agents/_runtime/tests/test_team_layer.py, and checks/l2.sh on the
# built images) fails on any other line.

# ---- agent: the platform runtime plus the team layer of the Client agent.
FROM ifp/agent-runtime AS agent
ENV AGENT_IMAGE=client
COPY agents/client/agent.yaml /app/agent.yaml
COPY generated/contracts/client.json /app/generated/contracts/client.json
COPY generated/mcp/client.tools.json /app/generated/mcp/client.tools.json
COPY generated/openapi/client.openapi.json /app/generated/openapi/client.openapi.json
COPY generated/instructions/client.md /app/generated/instructions/client.md
COPY generated/questions/client.json /app/generated/questions/client.json

# ---- test: the unit tests run while this stage is built. Build with --target test.
# The test form (expected values) and the compiled templates are test data here only.
FROM agent AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY generated/questions/client.tests.json /opt/test-data/client.tests.json
COPY generated/templates/client /opt/test-data/templates/client
COPY agents/client/contract.yaml /opt/test-data/contract.yaml
COPY agents/client/projection.yaml /opt/test-data/projection.yaml
COPY agents/client/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM agent
