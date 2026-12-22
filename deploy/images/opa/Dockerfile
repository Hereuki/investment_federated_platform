# ifp/opa - the policy engine with the policy bundle baked in.
# Build context: the repository root.
#
# The bundle (generated/policy/bundle/) is part of the image. Nothing can change
# it at run time: the bundle is not mounted, and the rule system.authz refuses
# every write to OPA's own interface.

FROM openpolicyagent/opa:1.23.3 AS runtime-base
COPY generated/policy/bundle/ /policy/bundle/

# ---------------------------------------------------------------------------
# test: docker build -f deploy/images/opa/Dockerfile --target test .
# (The OPA image has no shell, so the steps use the exec form.)
# ---------------------------------------------------------------------------
FROM runtime-base AS test
COPY deploy/images/opa/tests/ /policy/tests/
RUN ["/opa", "check", "--strict", "--bundle", "/policy/bundle"]
RUN ["/opa", "test", "--verbose", "/policy/bundle", "/policy/tests"]

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
USER 1000:1000
EXPOSE 8181
ENTRYPOINT ["/opa"]
CMD ["run", "--server", "--addr", "0.0.0.0:8181", "--bundle", "/policy/bundle", "--authorization=basic", "--set", "decision_logs.console=false"]
