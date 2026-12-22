# The L2 test images of ifp/ontop (deploy/images/ontop/compose.test.yaml). Build context: the
# repository root. Nothing of this is part of the platform.

# ---- runner: the fixture loader and the tests (pytest), on the in-house base image.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt && pip check
COPY generated/templates /app/generated/templates
COPY generated/builder /app/generated/builder
COPY generated/db/record /app/generated/db/record
COPY deploy/images/ontop/l2/tests /app/l2/tests
USER 10001:10001
WORKDIR /app/l2/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", "/app/l2/tests"]

# ---- slot: ifp/ontop with one more mapping folder (ONT-12) and the development-mode script (ONT-15).
FROM ifp/ontop AS slot
COPY deploy/images/ontop/l2/fixture-cross/mapping.obda /opt/ifp/generated/ontop/fixture-cross/mapping.obda
COPY generated/ontop/risk/ontology.ttl /opt/ifp/generated/ontop/fixture-cross/ontology.ttl
COPY --chmod=0755 deploy/images/ontop/l2/dev_ontop.sh /opt/ifp/l2/dev_ontop.sh
# The generated steward lenses (generated-layout.md, 7.3) name the base relation "base" and have no
# "columns"; Ontop 5.5.0 reads "baseRelation" and needs "columns" (it stops with a
# NullPointerException in JsonBasicLens otherwise). Until the compiler emits that form (CMP-17,
# branch 31), the TEST image rewrites the two field names so that ONT-18 can test the steward
# modes; the platform image carries the generated file unchanged.
USER root
RUN python -c "import json; p='/opt/ifp/generated/ontop/steward/lenses.json'; d=json.load(open(p)); \
[r.update(baseRelation=r.pop('base'), columns=r.get('columns', {'added': [], 'hidden': []})) for r in d['relations'] if 'base' in r]; \
json.dump(d, open(p, 'w'), indent=2)"
USER 10001:10001
