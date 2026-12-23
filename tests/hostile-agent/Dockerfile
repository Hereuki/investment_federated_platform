FROM ifp/agent-runtime
# ifp/agent-hostile - build context: the repository root.
#   docker build -f tests/hostile-agent/Dockerfile -t ifp/agent-hostile .
#   docker build -f tests/hostile-agent/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every agent image: the Compose files make the name ifp/agent-runtime
# resolve to the runtime image built in the same run (CHANGES-AFTER-REVIEW.md 4.2 gap 40 and
# 4.5, branch 20). It starts from the platform's agent runtime, like a real agent container,
# with the same packages, user and file system, and replaces the program: hostile.main.

# ---- hostile: the runtime image with the hostile program in place of the runtime's.
FROM ifp/agent-runtime AS hostile
USER root
COPY tests/hostile-agent/requirements.txt /opt/ifp/hostile-requirements.txt
RUN pip install --no-deps -r /opt/ifp/hostile-requirements.txt && pip check
COPY tests/hostile-agent/hostile /app/hostile
RUN python -m compileall -q /app/hostile
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "hostile.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM hostile AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY tests/hostile-agent/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM hostile
