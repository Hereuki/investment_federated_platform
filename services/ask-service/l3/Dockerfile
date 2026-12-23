FROM ifp/python-base
# The images of the stack test of ask-service (../compose.l3.yaml, checks/l3.sh).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- tap: in front of agent-risk-m001-eu; keeps the session tokens the agent receives (ASK-16).
FROM ifp/python-base AS tap
COPY services/ask-service/l3/tap.py /app/tap.py
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "tap:app"]

# ---- runner: pytest with the tests of l3/tests; it plays the portal.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/ask-service/l3/tests /app/tests
COPY services/ask-service/checks/slice_check.py /app/tests/slice_check.py
USER 10001:10001
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rxXs"]
