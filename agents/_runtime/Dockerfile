FROM ifp/python-base
# ifp/agent-runtime - build context: the repository root.
#   docker build -f agents/_runtime/Dockerfile -t ifp/agent-runtime .
#   docker build -f agents/_runtime/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# The run-time image holds the runtime only. The agent images (agents/<agent>/Dockerfile) add
# the team layer: agent.yaml and five generated files (api/agent-runtime.md, sections 3 and 8).

# ---- caps: the platform caps the runtime reads (agent_guided_max_operations, policy/caps.yaml),
# only the numbers of generated/policy/data.json: the image holds no other policy data.
FROM ifp/python-base AS caps
USER root
COPY generated/policy/data.json /src/data.json
RUN mkdir -p /out \
 && python -c "import json; c = json.load(open('/src/data.json'))['ifp']['caps']; json.dump({'ifp': {'caps': c}}, open('/out/caps.json', 'w'), sort_keys=True)" \
 && chmod 444 /out/caps.json

# ---- runtime: the platform-owned agent runtime. The agent images (agents/<agent>/) start from it.
FROM ifp/python-base AS runtime
USER root
COPY --from=caps /out/caps.json /app/generated/policy/caps.json
COPY agents/_runtime/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY agents/_runtime/app /app/app
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# They need no network: the gateway and the query API are strict stand-ins on the loopback
# (tests/fakes.py); each run is a real process. The test data are the repository's own: every
# agent's Dockerfile and agent.yaml, and the generated files (the test forms included, which
# never enter an agent image).
FROM runtime AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY agents /opt/test-data/agents
COPY generated/contracts /opt/test-data/generated/contracts
COPY generated/mcp /opt/test-data/generated/mcp
COPY generated/openapi /opt/test-data/generated/openapi
COPY generated/instructions /opt/test-data/generated/instructions
COPY generated/questions /opt/test-data/generated/questions
COPY agents/_runtime/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM runtime
