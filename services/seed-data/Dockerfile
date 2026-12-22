FROM ifp/python-base
# ifp/seed-data - build context: the repository root.
#   docker build -f services/seed-data/Dockerfile -t ifp/seed-data .
#   docker build -f services/seed-data/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/seed-data/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/seed-data/app /app/app
# The generators of the data products and their helper package seedlib (ingest.md, part B).
COPY data-products /app/data-products
RUN python -m compileall -q /app/app /app/data-products
USER 10001:10001
CMD ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/seed-data/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
