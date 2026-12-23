# The L2 test images of ifp/ontop (deploy/images/ontop/compose.test.yaml). Build context: the
# repository root. Nothing of this is part of the platform.

# ---- runner: the fixture loader and the tests (pytest), on the in-house base image.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt && pip check
COPY generated/templates /app/generated/templates
COPY generated/builder /app/generated/builder
COPY generated/db/record /app/generated/db/record
COPY generated/ontop/steward /app/generated/ontop/steward
COPY deploy/images/ontop/l2/tests /app/l2/tests
USER 10001:10001
WORKDIR /app/l2/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", "/app/l2/tests"]

# ---- slot: ifp/ontop with one more mapping folder (ONT-12) and the development-mode script (ONT-15).
FROM ifp/ontop AS slot
COPY deploy/images/ontop/l2/fixture-cross/mapping.obda /opt/ifp/generated/ontop/fixture-cross/mapping.obda
COPY generated/ontop/risk/ontology.ttl /opt/ifp/generated/ontop/fixture-cross/ontology.ttl
COPY --chmod=0755 deploy/images/ontop/l2/dev_ontop.sh /opt/ifp/l2/dev_ontop.sh
