FROM ifp/python-base
# The images of the portal's L2 and L3 tests (portal/api/compose.test.yaml, compose.l3.yaml).
# Build context: the repository root. Nothing of this file is part of the platform.

# ---- fake-ask: the stand-in of ask-service-<cell> (l2/fake_ask.py).
FROM ifp/python-base AS fake-ask
COPY portal/api/l2/fake_ask.py /app/fake_ask.py
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "fake_ask:app"]

# ---- runner: pytest with the browser (checks/browser.py) and the tests of l2/tests.
FROM ifp/python-base AS runner
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY portal/api/checks/browser.py /app/tests/browser.py
COPY portal/api/checks/slice_check.py /app/tests/slice_check.py
COPY portal/api/l2/tests /app/tests
USER 10001:10001
WORKDIR /app/tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rxXs"]
