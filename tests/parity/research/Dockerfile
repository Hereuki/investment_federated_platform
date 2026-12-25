# The runner of the Research parity harness (branches 47 and 48; never part of the platform).
# Build context: the repository root; built by compose.l2.yaml. Python, the Neo4j driver and
# PyYAML pinned by hash (the same file as branch 40's measuring runner), the templates and the
# expected answers of agents/research, and the compiler's output for them (generated/).
FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
COPY deploy/images/neo4j-slot/measure/requirements.txt /tmp/requirements.txt
RUN pip install --require-hashes --no-deps -r /tmp/requirements.txt && pip check \
 && groupadd --gid 10001 ifp && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin ifp
COPY agents/research/templates /app/templates
COPY agents/research/contract.yaml /app/templates/contract.yaml
COPY generated/templates/research /app/compiled
COPY agents/research/parity/neo4j_check.py agents/research/parity/standin.py agents/research/parity/expected.yaml /app/parity/
WORKDIR /app/parity
USER 10001:10001
ENTRYPOINT ["python", "/app/parity/neo4j_check.py"]
