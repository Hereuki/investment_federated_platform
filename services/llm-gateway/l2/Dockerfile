FROM ifp/python-base
# The images of the container tests of llm-gateway (../compose.test.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- fakes: the stand-ins for session-service and audit-service (IFP_SERVICE says which).
FROM ifp/python-base AS fakes
COPY services/llm-gateway/l2/fakes.py /app/fakes.py
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fakes:app"]

# ---- runner: pytest with the tests of l2/tests.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/llm-gateway/l2/tests /app/tests
# A new named volume at /state takes this owner: the runner keeps a run there across a restart.
RUN mkdir /state && chown 10001:10001 /state
USER 10001:10001
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs", "-m", "not phase"]
