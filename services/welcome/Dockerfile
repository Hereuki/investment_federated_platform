FROM ifp/python-base
# ifp/welcome - build context: the repository root.
#   docker build -f services/welcome/Dockerfile -t ifp/welcome .
#   docker build -f services/welcome/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/welcome/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/welcome/app /app/app
# The logins: the realm file Keycloak imports (user names, passwords, job roles, cells), and
# the one source file it is made from (order of the table, working contexts).
COPY deploy/keycloak/realm-ifp.json /app/realm-ifp.json
COPY deploy/keycloak/demo-users.yaml /app/demo-users.yaml
# The labels of the working contexts: the named wall scopes of the rendered policy data.
COPY generated/policy/data.json /app/generated/policy/data.json
RUN python -m compileall -q /app/app
USER 10001:10001
CMD ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/welcome/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
