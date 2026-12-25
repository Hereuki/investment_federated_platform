FROM ifp/projection-builder
# The L2 runner of ONT-87 (deploy/images/neo4j-slot/l2/compose.l2.yaml): the projection-builder
# image unchanged, with the builder's publish-test harness and the L2 fixture library added.
COPY deploy/images/neo4j-slot/l2/l2lib.py deploy/images/neo4j-slot/l2/builder_publish.py /opt/ifp/l2/
