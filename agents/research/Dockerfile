FROM ifp/agent-runtime
# ifp/agent-research - build context: the repository root.
#   docker build -f agents/research/Dockerfile -t ifp/agent-research .
#   docker build -f agents/research/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every agent image: the Compose files make the name ifp/agent-runtime
# resolve to the runtime image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- agent: the platform runtime plus the team layer of the Research agent.
FROM ifp/agent-runtime AS agent
ENV AGENT_IMAGE=research
USER root
COPY agents/research/team /app/team
RUN python -m compileall -q /app/team
USER 10001:10001

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM agent AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY agents/research/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM agent
