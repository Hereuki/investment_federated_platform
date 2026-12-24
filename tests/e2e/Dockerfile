FROM ifp/python-base
# ifp/e2e - the browser suite (docs/test-plans/web-app.md, WEB-07 to WEB-25).
# Build context: the repository root.
#   docker build -f tests/e2e/Dockerfile -t ifp/e2e .
#   docker build -f tests/e2e/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# The browser is Playwright's Chromium (headless shell) with the system libraries it needs,
# installed at build time; nothing is fetched when the job runs. The job is a pytest run, so
# pytest is part of the run-time image (the base image's test packages).

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
COPY tests/e2e/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt \
 && pip install --no-deps -r /opt/ifp/requirements-test.txt \
 && pip check
# libatomic1: the driver's bundled Node.js needs it before it can install anything.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && python -m playwright install --with-deps --only-shell chromium \
 && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*.deb \
 && chmod -R a+rX /opt/ms-playwright
# The demo world the suite expects, read as welcome reads it (services/welcome/app/users.py):
# logins from the realm file Keycloak imports, working contexts from its source file, labels
# and the agents of each job role from the rendered policy data.
COPY deploy/keycloak/realm-ifp.json /app/realm-ifp.json
COPY deploy/keycloak/demo-users.yaml /app/demo-users.yaml
COPY generated/policy/data.json /app/generated/policy/data.json
COPY tests/e2e/app /app/app
COPY tests/e2e/suite /app/suite
RUN python -m compileall -q /app/app /app/suite
USER 10001:10001
# Arguments after the service name go to pytest: run --rm e2e -k web_12
ENTRYPOINT ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
COPY tests/e2e/tests /app/tests
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
