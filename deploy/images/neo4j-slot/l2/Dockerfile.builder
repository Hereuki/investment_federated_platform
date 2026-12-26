FROM ifp/projection-builder
# The L2 runner of ONT-87 (deploy/images/neo4j-slot/l2/compose.l2.yaml): the projection-builder
# image unchanged, with the builder's publish-test harness, the L2 fixture library and the
# hand-written L2 templates added.
COPY deploy/images/neo4j-slot/l2/l2lib.py deploy/images/neo4j-slot/l2/builder_publish.py /opt/ifp/l2/
# BLD-40: the hand-written L2 templates, for the builder-side members of the fixture test form
COPY deploy/images/neo4j-slot/l2/templates/ /opt/ifp/l2/templates/
