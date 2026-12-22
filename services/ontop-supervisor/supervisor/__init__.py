"""The supervisor of an Ontop container (api/ontop-supervisor.md).

It is the only listener of the container. It checks every caller (assertion and session
token), starts and stops the Ontop child for the slot's assignment, proves the build with
the identity probe, and passes admitted SPARQL queries to the child on 127.0.0.1:8080.
"""
