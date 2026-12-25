FROM ifp/python-base
# ifp/steward-loader - build context: the repository root. Branch 46 (drawing 07, steward route).
#   docker build -f services/steward-loader/Dockerfile -t ifp/steward-loader .
#   docker build -f services/steward-loader/Dockerfile --target test .        (runs the unit tests)
#
# One image, two loaders (STEWARD_COPY_ROLE steward_ro or steward_allwalls), each with one
# credential and one volume; a Compose job (api/jobs.md, section 7). Line 1 is fixed for every in-house image: the Compose files make the
# name ifp/python-base resolve to the base image built in the same run.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/steward-loader/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/steward-loader/app /app/app
# The generated files of this image (generated-layout.md, 7.1): release.json and the compiler's
# steward export plan graph/steward.export.json. The plan comes with branch 43/46 at
# integration/phase-h; until then it is absent and the loader derives the plan from the views.
COPY generated/release.json /app/generated/release.json
RUN --mount=type=bind,source=generated,target=/src/generated \
    mkdir -p /app/generated/graph \
 && if [ -f /src/generated/graph/steward.export.json ]; then \
      cp /src/generated/graph/steward.export.json /app/generated/graph/; fi \
 && python -m compileall -q /app/app
USER 10001:10001
CMD ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/steward-loader/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
