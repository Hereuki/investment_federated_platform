FROM ifp/python-base
# ifp/compiler - the schema compiler (docs/contracts/generated-layout.md, section 8).
# Build context: the repository root. Nothing but Docker is needed:
#
#   docker build -f compiler/Dockerfile --target test .     the "generated/ is current" check, then
#                                                           the unit tests (CMP-*, OLG-14, OLG-15)
#   docker build -f compiler/Dockerfile --target check .    the "generated/ is current" check only
#   docker build -f compiler/Dockerfile --target out --output type=local,dest=generated .
#                                                           write generated/ (no folder is mounted)
#   docker compose -f tools/compose.tools.yaml run --rm compiler build
#                                                           the same, through the developer tool
#
# Which folders the build sees is decided by compiler/Dockerfile.dockerignore: the source folders
# (ontology/, data-products/, agents/, systems/, policy/), the committed generated/ and compiler/.
#
# Line 1 is fixed for every in-house image (the Compose files make ifp/python-base resolve to the
# base image built in the same run); the stages below start from the same image, with a name.

# ---- base: the compiler and its packages.
FROM ifp/python-base AS base
USER root
COPY compiler/requirements.txt /opt/compiler/requirements.txt
RUN pip install --no-deps -r /opt/compiler/requirements.txt && pip check
COPY compiler/compiler /opt/compiler/compiler
COPY compiler/bootstrap /opt/compiler/bootstrap
ENV PYTHONPATH=/opt/compiler
RUN python -m compileall -q /opt/compiler/compiler

# ---- sources: the repository's source folders and the committed generated/.
FROM base AS sources
COPY . /src/
# The ignore file next to this Dockerfile is read by BuildKit only; with the old builder the whole
# repository would be here. Stop then.
RUN test ! -e /src/.git && test ! -e /src/docs && test -d /src/ontology
WORKDIR /src

# ---- generate: compile the sources into /out.
FROM sources AS generate
RUN python -m compiler build --root /src --out /out

# ---- out: only the generated files, for --output type=local,dest=generated.
FROM scratch AS out
COPY --from=generate /out/ /

# ---- check: the committed generated/ must be what the sources give (standard gate, item 4).
FROM sources AS check
RUN python -m compiler check --root /src

# ---- test: the unit tests, on top of the check.
FROM check AS test
COPY compiler/requirements-test.txt /opt/compiler/requirements-test.txt
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt -r /opt/compiler/requirements-test.txt && pip check
ENV IFP_REPO_ROOT=/src PYTHONPATH=/opt/compiler:/src/compiler/tests
USER 10001:10001
RUN python -m pytest -c /src/compiler/tests/pytest.ini /src/compiler/tests

# ---- tool: the developer tool of tools/compose.tools.yaml (the last stage, so the default).
FROM base AS tool
USER 10001:10001
WORKDIR /repo
ENTRYPOINT ["python", "-m", "compiler"]
CMD ["check", "--root", "/repo"]
