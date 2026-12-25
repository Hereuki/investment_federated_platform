# The two images of the measuring run of branch 40 (never part of the platform).
# Build context: the repository root; built by compose.measure.yaml.
#   target slot-measure: ifp/neo4j-slot + load.sh (the process half of the load sequence)
#   target runner:       Python 3.13 + the Neo4j driver + the generators of the demo record

# ---- the slot under measurement: the image of this folder's parent, plus load.sh
FROM ifp/neo4j-slot AS slot-measure
COPY --chmod=0755 deploy/images/neo4j-slot/measure/load.sh /opt/ifp/measure/load.sh
# Since branch 42 the image's entry point is the supervisor; the measuring run replaces it.
ENTRYPOINT ["/usr/bin/tini", "-g", "--"]
CMD ["sh", "/opt/ifp/measure/load.sh"]

# ---- the runner: the Neo4j driver and PyYAML, pinned by version and hash
FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS runner
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
COPY deploy/images/neo4j-slot/measure/requirements.txt /tmp/requirements.txt
RUN pip install --require-hashes --no-deps -r /tmp/requirements.txt && pip check \
 && groupadd --gid 10001 ifp && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin ifp \
 && mkdir -p /slot && chown 10001:10001 /slot
# The repository's seeded generators of the demo record (the same as ifp/seed-data copies).
COPY data-products /app/data-products
COPY deploy/images/neo4j-slot/measure/measure.py deploy/images/neo4j-slot/measure/gen_build.py \
     deploy/images/neo4j-slot/measure/gen_steward.py /app/measure/
WORKDIR /app/measure
USER 10001:10001
ENTRYPOINT ["python", "/app/measure/measure.py"]
