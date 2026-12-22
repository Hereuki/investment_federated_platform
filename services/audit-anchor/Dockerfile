FROM ifp/python-base
# ifp/audit-anchor - build context: the repository root.
#   docker build -f services/audit-anchor/Dockerfile -t ifp/audit-anchor .
#   docker build -f services/audit-anchor/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/audit-anchor/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/audit-anchor/app /app/app
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
# The memory limit of this service is 64 MiB. README.md gives the measured figures.
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/audit-anchor/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
