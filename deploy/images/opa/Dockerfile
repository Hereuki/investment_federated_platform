# ifp/opa - the policy engine with the policy bundle baked in.
# Build context: the repository root.
#
#   docker build -f deploy/images/opa/Dockerfile -t ifp/opa .                 the image the stack runs
#   docker build -f deploy/images/opa/Dockerfile --target test .              POL-01 to POL-18, POL-22, POL-25
#   docker build -f deploy/images/opa/Dockerfile --target bundle-export \
#       --output type=local,dest=<folder> .                                    the bundle rendered from policy/
#
# The image the stack runs holds generated/policy/bundle/ (api/opa-policy.md, 2), which the
# schema compiler writes. The rules and the data come from policy/; the test stage renders them
# into a bundle of its own, runs the rule tests on it with the OPA image itself, and checks that
# generated/policy/ is that same bundle (expected to fail until the compiler, branch 08, writes it).
#
# Nothing can change the bundle at run time: it is not mounted, and the rule system.authz
# refuses every write to OPA's own interface (POL-19).

# ---------------------------------------------------------------------------
# render: the bundle from policy/ and the contracts, and the Python test tools
# ---------------------------------------------------------------------------
FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS render
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore \
    POLICY_ROOT=/work \
    PYTHONPATH=/work/libs/ifp_common
COPY policy/requirements-test.txt /work/policy/requirements-test.txt
RUN pip install --no-deps -r /work/policy/requirements-test.txt && pip check
COPY --from=openpolicyagent/opa:1.23.3@sha256:012b67c82077e3cefb3e461a619d76f02edc1ecac8bb6c5eb1488946ecf92b74 /opa /usr/local/bin/opa
WORKDIR /work
COPY policy/ policy/
COPY agents/ agents/
COPY systems/ systems/
COPY deploy/keycloak/demo-users.yaml deploy/keycloak/realm-ifp.json deploy/keycloak/
COPY docs/test-plans/policy-bundle.md docs/test-plans/policy-bundle.md
COPY deploy/images/opa/tests/ deploy/images/opa/tests/
COPY libs/ifp_common/ifp_common/ libs/ifp_common/ifp_common/
COPY generated/policy/ generated/policy/
RUN python policy/render_bundle.py --root /work --out /out/policy \
 && for kind in session query model build; do \
        mkdir -p /out/rego-tests/fixtures/$kind \
        && cp policy/tests/fixtures/$kind.json /out/rego-tests/fixtures/$kind/data.json; \
    done \
 && cp policy/rego/*_test.rego /out/rego-tests/

# ---------------------------------------------------------------------------
# bundle-export: the rendered generated/policy/ files, for --output
# ---------------------------------------------------------------------------
FROM scratch AS bundle-export
COPY --from=render /out/policy/ /

# ---------------------------------------------------------------------------
# opa-test: the rule tests, run by the OPA image itself (POL-01). No shell: exec form.
# ---------------------------------------------------------------------------
FROM openpolicyagent/opa:1.23.3@sha256:012b67c82077e3cefb3e461a619d76f02edc1ecac8bb6c5eb1488946ecf92b74 AS opa-test
COPY --from=render /out/policy/bundle/ /policy/bundle/
COPY --from=render /out/rego-tests/ /policy/tests/
COPY generated/policy/bundle/ /policy/generated-bundle/
RUN ["/opa", "check", "--strict", "--bundle", "/policy/bundle"]
RUN ["/opa", "check", "--strict", "--bundle", "/policy/generated-bundle"]
RUN ["/opa", "check", "--strict", "/policy/bundle", "/policy/tests"]
RUN ["/opa", "test", "--verbose", "/policy/bundle", "/policy/tests"]

# ---------------------------------------------------------------------------
# test: docker build -f deploy/images/opa/Dockerfile --target test .
# The Python tests: rendering, fingerprint (POL-22), consistency with the realm and the demo
# people (POL-25), the property test (POL-18), coverage (POL-01), traceability of the plan.
# ---------------------------------------------------------------------------
FROM render AS test
COPY --from=opa-test /policy/bundle/.manifest /tmp/opa-test-passed
RUN useradd --uid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin tester
USER 10001:10001
RUN python -m pytest -q -s -rsxX -p no:cacheprovider --basetemp=/tmp/pytest policy/tests

# ---------------------------------------------------------------------------
# The run-time image. Its health probe is OPA's own binary (the image has no shell and no HTTP
# client): two steps, so that a closed port leaves the query without a result and exits 1
# (topology.yaml, healthchecks.opa; timing from healthcheck_timing).
# ---------------------------------------------------------------------------
FROM openpolicyagent/opa:1.23.3@sha256:012b67c82077e3cefb3e461a619d76f02edc1ecac8bb6c5eb1488946ecf92b74 AS runtime-base
USER 1000:1000
EXPOSE 8181
HEALTHCHECK --interval=30s --timeout=5s --retries=4 --start-period=120s --start-interval=2s \
    CMD ["/opa", "eval", "--fail", "r := http.send({\"method\":\"GET\",\"url\":\"http://127.0.0.1:8181/health\",\"raise_error\":false}); r.status_code == 200"]
ENTRYPOINT ["/opa"]
CMD ["run", "--server", "--addr", "0.0.0.0:8181", "--bundle", "/policy/bundle", "--authorization=basic", "--set", "decision_logs.console=false"]

# preview: the run-time image with the bundle rendered from policy/. For the L2 checks
# (deploy/images/opa/tests/l2/) until generated/policy/ holds the real bundle. Not used by the stack.
FROM runtime-base AS preview
COPY --from=render /out/policy/bundle/ /policy/bundle/

# runtime (the default target, the last stage): the bundle of generated/policy/.
FROM runtime-base AS runtime
COPY generated/policy/bundle/ /policy/bundle/
