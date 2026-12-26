FROM ifp/python-base
# The parity suite's harness (branch 45; drawing 07, migration 4). Build context: the repository root.
#
#   docker build -f tests/parity/Dockerfile --target test .        (runs the harness's L1)
#
# Line 1 is fixed for every in-house image (the Compose files make ifp/python-base resolve to
# the base image of the same run). The test data are the builder's test form of the questions
# and the compiled templates: the expected answers stay with the tests, never in a service image.

FROM ifp/python-base AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY generated/questions /opt/test-data/questions
COPY generated/templates /opt/test-data/templates
COPY tests/parity/parity.py /app/parity/parity.py
COPY tests/parity/tests /app/parity/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/parity/tests

FROM test
