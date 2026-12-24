FROM ifp/python-base
# ifp/oversight-service - build context: the repository root.
#   docker build -f services/oversight-service/Dockerfile -t ifp/oversight-service .
#   docker build -f services/oversight-service/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- generated: the generated files this image holds (api/oversight-service.md, 2):
# policy/data.json, contracts/ and release.json. Nothing else of this stage stays in the image.
FROM ifp/python-base AS generated
USER root
COPY generated /src/generated
RUN mkdir -p /out/policy \
 && cp /src/generated/policy/data.json /out/policy/data.json \
 && cp /src/generated/release.json /out/release.json \
 && cp -R /src/generated/contracts /out/contracts \
 && chmod -R u=rwX,go=rX /out

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/oversight-service/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/oversight-service/app /app/app
COPY --from=generated /out /app/generated
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# They need no network: every callee (session-service with Keycloak's keys, registry-api,
# catalog-api, audit-service, steward-query) is a stand-in inside the tests.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/oversight-service/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
