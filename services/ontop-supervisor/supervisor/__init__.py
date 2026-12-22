"""The supervisor of an Ontop container (docs/contracts/api/ontop-supervisor.md).

It is the only listener of the container. It admits a query only if the caller is an allowed
platform service and the session token matches what the endpoint serves; it starts, stops and
probes the Ontop child (Java), which listens on the loopback address only.

Modules: settings (section 3), assignment (section 5), child (section 4), manager (states and
re-pointing), app (section 6), main and __main__ (start-up and stop).
"""
