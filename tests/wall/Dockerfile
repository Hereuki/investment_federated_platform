FROM ifp/python-base
# ifp/wall-tests - build context: the repository root.
#   docker build -f tests/wall/Dockerfile -t ifp/wall-tests .
#   docker build -f tests/wall/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY tests/wall/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY tests/wall/app /app/app
# What the suite compares the platform with, copied from their single sources:
#   the planted marker values (the seed data's own module), the question lists, the Compose
#   files rendered from the topology, and the scripted browser of the portal's checks.
COPY data-products/_lib/seedlib/planted.py /app/app/data/planted.py
COPY generated/questions/ /app/app/data/questions/
COPY deploy/compose/global.yaml deploy/compose/cell-eu.yaml deploy/compose/cell-us.yaml /app/app/data/compose/
COPY portal/api/checks/browser.py /app/app/data/browser.py
RUN python -m compileall -q /app/app
USER 10001:10001
CMD ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY tests/wall/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
