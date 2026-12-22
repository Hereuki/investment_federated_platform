FROM ifp/python-base
# ifp/query-api - build context: the repository root.
#   docker build -f services/query-api/Dockerfile -t ifp/query-api .
#   docker build -f services/query-api/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/query-api/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/query-api/app /app/app
# What the image holds (api/query-api.md, section 2): compiled contracts and templates, the
# release fingerprint, and the policy data every session token is checked against.
COPY generated/contracts /app/generated/contracts
COPY generated/templates /app/generated/templates
COPY generated/release.json /app/generated/release.json
COPY generated/policy/data.json /app/generated/policy/data.json
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/query-api/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- itest: the compose test (compose.test.yaml): fakes of registry-api and audit-service,
# the fixture writer and the slice check of plan branch 18.
FROM test AS itest
COPY services/query-api/itest /app/itest
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "/app/itest"]

# ---- run-time image (the last stage, so it is the default target).
FROM service
