"""The supervisor of a Neo4j slot (drawing 07, "Slot supervisor, slot mode"; the contract is
api/neo4j-supervisor.md, written by branch 41).

It is the only listener of the container: the third, independent barrier in the query path. It
admits a call only if the caller is an allowed platform service and the session token matches
what the slot serves; it runs only the compiled Cypher baked into the release; it runs the load
sequence and guards the Neo4j server (Java), which listens on the loopback address only.

Modules: settings, assignment (the file), templates (the release), neo4j_process (the JVM, the
import, the data volume), graph (the Bolt client), manager (states, the load sequence, the
sweeper), app (the HTTP side), main and __main__ (start-up and stop).
"""
