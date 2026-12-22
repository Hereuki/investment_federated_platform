FROM ifp/python-base
# ifp/llm-gateway - build context: the repository root.
#   docker build -f services/llm-gateway/Dockerfile -t ifp/llm-gateway .
#   docker build -f services/llm-gateway/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/llm-gateway/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY services/llm-gateway/app /app/app
COPY generated/policy/data.json /app/generated/policy/data.json
# The registered instructions. Until the compiler writes generated/instructions/, the image
# takes each agent's instructions.md as it is (demo branch).
COPY agents/research/instructions.md /app/generated/instructions/research.md
COPY agents/risk/instructions.md /app/generated/instructions/risk.md
COPY agents/client/instructions.md /app/generated/instructions/client.md
COPY agents/trading/instructions.md /app/generated/instructions/trading.md
COPY agents/ops/instructions.md /app/generated/instructions/ops.md
RUN python -m compileall -q /app/app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/llm-gateway/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
