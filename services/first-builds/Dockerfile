FROM ifp/python-base
# ifp/first-builds - build context: the repository root.
#   docker build -f services/first-builds/Dockerfile -t ifp/first-builds .
#   docker build -f services/first-builds/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/first-builds/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
# The generated files of this image (generated-layout.md, 7.1).
COPY generated/policy/data.json /app/generated/policy/data.json
COPY generated/contracts /app/generated/contracts
COPY generated/release.json /app/generated/release.json
COPY services/first-builds/app /app/app
RUN python -m compileall -q /app/app
USER 10001:10001
CMD ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/first-builds/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
