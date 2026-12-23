FROM ifp/python-base
# The images of the database tests of ask-service (../compose.test.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- fakes: every neighbour of ask-service (tests/neighbours.py) behind one port.
FROM ifp/python-base AS fakes
COPY generated/policy/data.json /app/generated/policy/data.json
COPY services/ask-service/tests/neighbours.py /app/tests/neighbours.py
COPY services/ask-service/l2/fakes_server.py /app/fakes_server.py
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fakes_server:app"]

# ---- runner: pytest with the tests of l2/tests.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/ask-service/l2/tests /app/tests
USER 10001:10001
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs", "-m", "not phase"]
