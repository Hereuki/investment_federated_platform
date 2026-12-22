FROM ifp/python-base
# ifp/model-fetch - build context: the repository root.
#   docker build -f services/model-fetch/Dockerfile -t ifp/model-fetch .
#   docker build -f services/model-fetch/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/model-fetch/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/model-fetch/app /app/app
# The pinned files: repository, revision, size and SHA-256 of each.
COPY services/model-fetch/pins.json /app/pins.json
RUN python -m compileall -q /app/app
USER 10001:10001
CMD ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/model-fetch/tests /app/tests
# The page that lists the models and their licences: a test compares it with pins.json.
COPY THIRD-PARTY-MODELS.md /app/THIRD-PARTY-MODELS.md
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
