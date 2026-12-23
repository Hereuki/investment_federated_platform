FROM ifp/python-base
# ifp/portal - build context: the repository root.
#   docker build -f portal/api/Dockerfile -t ifp/portal .
#   docker build -f portal/api/Dockerfile --target test .        (runs the unit tests)
#   docker build -f portal/api/Dockerfile --target openapi -o portal/api-contract .
#                                  (writes portal/api-contract/portal.openapi.json from the code)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# One image, two containers: portal-<cell> (serves on port 8000) and portal-migrate-<cell>
# (creates or upgrades the tables, then exits). IFP_SERVICE says which; see portal/__main__.py.

# ---- service: the Django project. One package per app (docs/contracts/api/portal.md, 4.1).
FROM ifp/python-base AS service
USER root
COPY portal/api/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY portal/api/manage.py /app/manage.py
COPY portal/api/portal /app/portal
COPY portal/api/core /app/core
COPY portal/api/platform_client /app/platform_client
COPY portal/api/accounts /app/accounts
COPY portal/api/contexts /app/contexts
COPY portal/api/ask /app/ask
COPY portal/api/conversations /app/conversations
COPY portal/api/feedback /app/feedback
COPY portal/api/library /app/library
COPY portal/api/stewardship /app/stewardship
COPY portal/api/oversight /app/oversight
RUN python -m compileall -q /app
ENV DJANGO_SETTINGS_MODULE=portal.settings
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "portal"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY portal/api/tests /app/tests
COPY portal/api-contract/portal.openapi.json /app/api-contract/portal.openapi.json
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxXs /app/tests

# ---- openapi: the OpenAPI document from the code, with throw-away keys and settings.
FROM service AS openapi-run
USER 10001:10001
RUN python /app/core/export_document.py /tmp/portal.openapi.json

FROM scratch AS openapi
COPY --from=openapi-run /tmp/portal.openapi.json /portal.openapi.json

# ---- run-time image (the last stage, so it is the default target).
FROM service
