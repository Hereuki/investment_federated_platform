FROM ifp/python-base
# ifp/ask-service - build context: the repository root.
#   docker build -f services/ask-service/Dockerfile -t ifp/ask-service .
#   docker build -f services/ask-service/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stages below start from the same image again, with a name.

# ---- generated: the generated files this image holds (api/ask-service.md, 2; generated-layout.md,
# 7.1): contracts/, the routing forms questions/<agent>.json (never the test forms
# <agent>.tests.json: they hold expected values), policy/data.json, release.json. Nothing else of
# this stage stays in the image.
FROM ifp/python-base AS generated
USER root
COPY generated /src/generated
RUN mkdir -p /out/policy /out/questions \
 && cp /src/generated/policy/data.json /out/policy/data.json \
 && cp /src/generated/release.json /out/release.json \
 && cp -R /src/generated/contracts /out/contracts \
 && for agent in research risk client trading ops; do \
      cp "/src/generated/questions/$agent.json" "/out/questions/$agent.json"; \
    done \
 && chmod -R u=rwX,go=rX /out

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/ask-service/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/ask-service/app /app/app
COPY services/ask-service/migrations /app/migrations
COPY --from=generated /out /app/generated
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
# They need no database and no network but the loopback: every callee is a stand-in inside the
# tests (tests/neighbours.py, as strict as the real services), the database is a stand-in with
# the same methods (tests/memstore.py). The tests with the real PostgreSQL are in l2/
# (compose.test.yaml); the whole question path in checks/l3.sh.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/ask-service/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
