FROM ifp/python-base
# ifp/audit-service - build context: the repository root.
#   docker build -f services/audit-service/Dockerfile -t ifp/audit-service .
#   docker build -f services/audit-service/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/audit-service/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/audit-service/app /app/app
COPY services/audit-service/migrations /app/migrations
# The generated policy data: session tokens are checked against the wall scopes it registers
# (ifp_common.session). The release fingerprint is copied if it exists: "release.jso[n]" is a
# pattern, so the build also works while the compiler has not written the file yet.
COPY generated/policy/data.json generated/release.jso[n] /app/generated/
RUN mkdir /app/generated/policy && mv /app/generated/data.json /app/generated/policy/data.json \
    && python -m compileall -q /app/app
# Memory: the service has 160 MiB and reads request bodies of up to 33 MiB. By default the C
# library keeps large freed blocks for later use (its limit for giving a block back to the
# system rises with the largest block freed, up to 32 MiB), so the memory in use crept up
# with every large request: measured, 144, 155 and 160 MiB in three rounds of the same
# three requests. With a fixed limit every block of 256 KiB or more is given back when it
# is freed (README.md, "Memory").
ENV MALLOC_MMAP_THRESHOLD_=262144 \
    MALLOC_TRIM_THRESHOLD_=1048576 \
    MALLOC_ARENA_MAX=2
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# compose.test.yaml runs the same stage as the test runner of the L2 cases.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/audit-service/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
