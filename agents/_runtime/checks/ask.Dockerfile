FROM ifp/python-base
# The test client of the agent runtime's stack test (agents/_runtime/compose.test.yaml): it plays
# ask-service for one turn with checks/slice_check.py. Build context: the repository root.
# Nothing of this file is part of the platform.
FROM ifp/python-base AS ask
COPY agents/_runtime/checks/slice_check.py /app/checks/slice_check.py
USER 10001:10001
WORKDIR /app/checks
CMD ["python", "slice_check.py", "turn"]
