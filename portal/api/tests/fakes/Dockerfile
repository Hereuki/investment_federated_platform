FROM ifp/python-base
# The stand-ins of ask-service and session-service, and the slice check of the portal.
# Build context: the repository root. Used by portal/api/compose.test.yaml only.
FROM ifp/python-base AS fakes
COPY portal/api/tests/fakes /app/fakes
COPY portal/api/tests/slice /app/slice
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["python", "-m", "ifp_common.serve", "fakes.ask:app"]
