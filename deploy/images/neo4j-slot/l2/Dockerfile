# The L2 image of ifp/neo4j-slot (compose.l2.yaml): the slot image with the hand-written fixture
# templates and the fixture export plan of the L2 tests added to its release (the compiler writes
# real ones from branch 43), and the L2 runner files. Build context: the repository root. Nothing
# of this is part of the platform; the cell uses ifp/neo4j-slot itself.
FROM ifp/neo4j-slot AS l2
USER root
# Mount points of the test volumes, owned by 10001 so that a fresh named volume takes that owner.
RUN mkdir -p /keys /slots /slotdata /run/ifp/slots && chown 10001:10001 /keys /slots /slotdata /run/ifp/slots
COPY deploy/images/neo4j-slot/l2/templates/ /opt/ifp/generated/templates/
COPY deploy/images/neo4j-slot/l2/builder/ /opt/ifp/generated/builder/
COPY deploy/images/neo4j-slot/l2/l2lib.py deploy/images/neo4j-slot/l2/test_l2.py deploy/images/neo4j-slot/l2/ont45.py \
     deploy/images/neo4j-slot/l2/ont89.py /opt/ifp/l2/
USER 10001:10001
