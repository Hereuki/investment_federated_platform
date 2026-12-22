# ifp/keycloak - Keycloak with the realm "ifp" baked in.
# Build context: the repository root.
#
# The realm file (deploy/keycloak/realm-ifp.json) is committed. tools/render_realm.py makes
# it from deploy/keycloak/realm-ifp.template.json and deploy/keycloak/demo-users.yaml:
#
#   docker build -f deploy/images/keycloak/Dockerfile --target realm-export \
#       --output type=local,dest=deploy/keycloak .

# ---------------------------------------------------------------------------
# The realm renderer and its unit tests (plain Python, no Keycloak needed)
# ---------------------------------------------------------------------------
FROM python:3.13-slim AS realm-render
WORKDIR /work
COPY deploy/keycloak/requirements.txt deploy/keycloak/requirements-test.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY deploy/keycloak/demo-users.yaml deploy/keycloak/realm-ifp.template.json ./deploy/keycloak/
COPY tools/render_realm.py ./tools/render_realm.py
RUN python tools/render_realm.py --out /out/realm-ifp.json

# realm-export: writes a fresh realm-ifp.json to the folder given with --output.
FROM scratch AS realm-export
COPY --from=realm-render /out/realm-ifp.json /realm-ifp.json

# ---------------------------------------------------------------------------
# Keycloak, configured at build time for PostgreSQL and the health endpoints,
# so that a start does not have to rebuild itself.
# ---------------------------------------------------------------------------
FROM quay.io/keycloak/keycloak:26.8.4 AS kc-build
ENV KC_DB=postgres \
    KC_HEALTH_ENABLED=true
RUN /opt/keycloak/bin/kc.sh build

FROM quay.io/keycloak/keycloak:26.8.4 AS runtime-base
COPY --from=kc-build /opt/keycloak/lib/quarkus/ /opt/keycloak/lib/quarkus/
COPY --chown=1000:0 deploy/keycloak/realm-ifp.json /opt/keycloak/data/import/realm-ifp.json
COPY --chmod=0755 deploy/images/keycloak/ifp-entrypoint.sh /opt/ifp/ifp-entrypoint.sh
ENV KC_DB=postgres \
    KC_HEALTH_ENABLED=true
USER 1000
EXPOSE 8080 9000
ENTRYPOINT ["/opt/ifp/ifp-entrypoint.sh"]
CMD ["start", "--import-realm"]

# ---------------------------------------------------------------------------
# test: docker build -f deploy/images/keycloak/Dockerfile --target test .
# Unit tests of the renderer, and "the committed realm file is up to date".
# The sign-in test against a running Keycloak is compose.test.yaml (see TESTPLAN.md).
# ---------------------------------------------------------------------------
# KCK-01, KCK-02, the file halves of KCK-12 and KCK-18 (deploy/keycloak/tests/test_kck_files.py)
# read the policy data of branch 07 and the Compose files as well; they only read them.
FROM realm-render AS test
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements-test.txt
COPY deploy/keycloak/realm-ifp.json ./deploy/keycloak/realm-ifp.json
COPY policy/walls.yaml policy/role_agents.yaml policy/wall_scopes.yaml ./policy/
COPY deploy/compose/global.yaml deploy/compose/cell-eu.yaml deploy/compose/cell-us.yaml ./deploy/compose/
COPY deploy/keycloak/tests/ ./deploy/keycloak/tests/
RUN python tools/render_realm.py --check \
 && python -m pytest -q -p no:cacheprovider deploy/keycloak/tests

# signin-test: the image of the "test" service in compose.test.yaml.
FROM python:3.13-slim AS signin-test
COPY deploy/keycloak/requirements.txt /opt/ifp/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r /opt/ifp/requirements.txt
COPY deploy/keycloak/demo-users.yaml deploy/keycloak/realm-ifp.template.json /opt/ifp/deploy/keycloak/
COPY tools/render_realm.py /opt/ifp/tools/render_realm.py
# The welcome banner is rendered here with welcome's own code from the realm file, so that
# KCK-05 signs in with exactly the logins the banner prints.
COPY deploy/keycloak/realm-ifp.json /opt/ifp/deploy/keycloak/realm-ifp.json
COPY generated/policy/data.json /opt/ifp/generated/policy/data.json
COPY services/welcome/app/__init__.py services/welcome/app/banner.py services/welcome/app/status.py services/welcome/app/users.py /opt/ifp/welcome/app/
COPY deploy/images/keycloak/tests/signin_test.py deploy/images/keycloak/tests/stack_test.py /opt/ifp/
ENV PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["python", "/opt/ifp/signin_test.py"]

# ---------------------------------------------------------------------------
# runtime (default target)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
