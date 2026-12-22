FROM ifp/python-base
# ifp/ask-service - build context: the repository root.
#   docker build -f services/ask-service/Dockerfile -t ifp/ask-service .
#   docker build -f services/ask-service/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/ask-service/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/ask-service/app /app/app
COPY generated/policy/data.json /app/generated/policy/data.json
# The compiled contract of an agent, as long as the compiler does not write generated/contracts/
# (demo branch: the Risk agent's, written by hand in its team layer).
COPY agents/risk/team/generated/contracts/risk.json /app/generated/contracts/risk.json
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/ask-service/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- itest: the compose test (compose.test.yaml): fakes of query-api, registry-api and
# audit-service, and the slice check of the answer path.
FROM test AS itest
COPY services/ask-service/itest /app/itest
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "/app/itest"]

# ---- run-time image (the last stage, so it is the default target).
FROM service
