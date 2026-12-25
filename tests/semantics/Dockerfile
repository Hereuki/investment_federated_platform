# The semantics checker.
#
# Run it from the repository root. Nothing but Docker is needed:
#
#   docker build -f tests/semantics/Dockerfile --target test .
#
# The build fails when a check fails. It copies the semantic source folders
# that exist (ontology/, data-products/, agents/, systems/, policy/) and runs
# every test module in tests/semantics/. Which folders are copied is decided
# by tests/semantics/Dockerfile.dockerignore, so a new folder or a new test
# module needs no change here.

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore \
    IFP_REPO_ROOT=/repo

WORKDIR /repo

COPY tests/semantics/requirements.txt /tmp/requirements.txt
RUN pip install --no-deps -r /tmp/requirements.txt && pip check

# Only what the ignore file lets through: the semantic source folders and
# this test folder.
COPY . /repo/

# The ignore file next to this Dockerfile is read by BuildKit only. With the
# old builder the whole repository would have been copied. Stop then.
RUN test ! -e /repo/.git && test ! -e /repo/docs

FROM base AS test

RUN python -m pytest -c tests/semantics/pytest.ini tests/semantics

CMD ["python", "-m", "pytest", "-c", "tests/semantics/pytest.ini", "tests/semantics"]
