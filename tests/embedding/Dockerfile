# Image of the embedding checks: Python and one script, nothing else.
# No package is installed; the script uses the standard library only.
#
# Build context: the repository root.
#   docker build -f tests/embedding/Dockerfile -t ifp/embedding-checks .
#
# compose.yaml and check.sh in this folder build it. It is not part of "docker compose up".

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /checks
COPY tests/embedding/run_checks.py /checks/run_checks.py
RUN python -m py_compile /checks/run_checks.py

USER 10001:10001
ENTRYPOINT ["python", "/checks/run_checks.py"]
