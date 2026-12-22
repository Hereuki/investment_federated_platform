FROM ifp/python-base
# ifp/keys-init - build context: the repository root.
#   docker build -f services/keys-init/Dockerfile -t ifp/keys-init .
#   docker build -f services/keys-init/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/keys-init/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/keys-init/app /app/app
# Who gets a key pair: the generated list (tools/render_compose.py), shared with ifp/volumes-init.
COPY deploy/compose/identities.json /app/identities.json
# The repository folder systems/ (one sub-folder per registered outside system) is copied if
# it exists. "systems*" is a pattern, so the build also works while there is no such folder;
# the first source makes sure there is always something to copy.
COPY services/keys-init/systems-none/ systems* /app/systems/
RUN python -m compileall -q /app/app
USER 10001:10001
CMD ["python", "-m", "app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/keys-init/tests /app/tests
# The folder list of volumes-init, to check that it makes every folder this job needs.
COPY services/volumes-init/app/layout.py /app/tests/volumes_init_layout.py
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
