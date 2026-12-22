FROM ifp/python-base
# ifp/volumes-init - build context: the repository root.
#   docker build -f services/volumes-init/Dockerfile -t ifp/volumes-init .
#   docker build -f services/volumes-init/Dockerfile --target test .     (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# This is the one in-house image that runs as root (docs/contracts/topology.yaml: "runs as
# root"). It gives folders to uid/gid 10001, and only root may give a folder away.
# It needs three capabilities and no more: CHOWN, DAC_OVERRIDE, FOWNER.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/volumes-init/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/volumes-init/app /app/app
# Who has a key folder: the generated list (tools/render_compose.py), shared with ifp/keys-init.
COPY deploy/compose/identities.json /app/identities.json
RUN python -m compileall -q /app/app
USER 0:0
CMD ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# The tests run as root, like the job, so that giving folders to uid 10001 is really tried.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/volumes-init/tests /app/tests
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
