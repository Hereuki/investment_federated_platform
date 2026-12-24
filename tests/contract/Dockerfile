FROM ifp/python-base
# ifp/contract-tests - build context: the repository root.
#   docker build -f tests/contract/Dockerfile -t ifp/contract-tests .
#   docker build -f tests/contract/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY tests/contract/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY tests/contract/app /app/app
# The JSON Schema checker the query API itself uses for the compiler's schemas, and the generated
# documents (the served one is compared with its source; the agent ones must not be served).
COPY services/query-api/app/schema.py /app/app/schema.py
COPY generated/openapi/ /app/app/data/openapi/
RUN python -m compileall -q /app/app
USER 10001:10001
CMD ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY tests/contract/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
