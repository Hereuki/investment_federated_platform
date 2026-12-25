FROM ifp/python-base
# ifp/steward-loader - build context: the repository root. Branch 46 (drawing 07, steward route).
#   docker build -f services/steward-loader/Dockerfile -t ifp/steward-loader .
#   docker build -f services/steward-loader/Dockerfile --target test .        (runs the unit tests)
#
# One image, two loaders (STEWARD_LOADER_ROLE steward_ro or steward_allwalls), each with one
# credential and one volume. Line 1 is fixed for every in-house image: the Compose files make the
# name ifp/python-base resolve to the base image built in the same run.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/steward-loader/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/steward-loader/app /app/app
RUN python -m compileall -q /app/app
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
