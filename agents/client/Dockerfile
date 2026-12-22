FROM ifp/agent-runtime
# ifp/agent-client - build context: the repository root.
#   docker build -f agents/client/Dockerfile -t ifp/agent-client .
#   docker build -f agents/client/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every agent image: the Compose files make the name ifp/agent-runtime
# resolve to the runtime image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- agent: the platform runtime plus the team layer of the Client agent.
FROM ifp/agent-runtime AS agent
ENV AGENT_IMAGE=client
USER root
COPY agents/client/team /app/team
RUN python -m compileall -q /app/team
USER 10001:10001

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM agent AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY agents/client/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM agent
