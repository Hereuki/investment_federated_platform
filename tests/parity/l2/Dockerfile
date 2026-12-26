# The runner of the parity L2 of branches 49 to 52 (tests/parity/l2/run.py). Build context: the
# repository root. Built and removed by tests/parity/l2/l2.sh; never pushed, never part of the
# platform. It is the semantics checker's image (same base and pins) plus the Neo4j driver.

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore \
    IFP_REPO_ROOT=/repo

WORKDIR /repo
COPY tests/semantics/requirements.txt /tmp/requirements.txt
COPY tests/parity/l2/requirements.txt /tmp/l2-requirements.txt
RUN pip install --no-deps -r /tmp/requirements.txt -r /tmp/l2-requirements.txt && pip check
COPY . /repo/
RUN test ! -e /repo/.git && test ! -e /repo/docs
USER 10001:10001
ENTRYPOINT ["python", "tests/parity/l2/run.py"]
