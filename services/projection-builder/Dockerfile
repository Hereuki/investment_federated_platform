FROM ifp/python-base
# ifp/projection-builder - build context: the repository root.
#   docker build -f services/projection-builder/Dockerfile -t ifp/projection-builder .
#   docker build -f services/projection-builder/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/projection-builder/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
# The generated files the builder reads (generated-layout.md, 7.1). Of the questions only the
# test forms: the expected values are held by this image and no other; the routing forms are not
# needed here.
COPY generated/builder /app/generated/builder
COPY generated/templates /app/generated/templates
COPY generated/questions/*.tests.json /app/generated/questions/
COPY generated/contracts /app/generated/contracts
COPY generated/policy/data.json /app/generated/policy/data.json
COPY generated/release.json /app/generated/release.json
COPY services/projection-builder/app /app/app
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/projection-builder/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
