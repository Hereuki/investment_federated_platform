FROM ifp/python-base
# ifp/agent-runtime - build context: the repository root.
#   docker build -f agents/_runtime/Dockerfile -t ifp/agent-runtime .
#   docker build -f agents/_runtime/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- runtime: the platform-owned agent runtime. The agent images (agents/<agent>/) start from it.
FROM ifp/python-base AS runtime
USER root
COPY agents/_runtime/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY agents/_runtime/app /app/app
COPY generated/policy/data.json /app/generated/policy/data.json
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM runtime AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY agents/_runtime/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM runtime
