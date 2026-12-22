# Image of the end-to-end demo check: Python and one script, nothing else.
# No package is installed; the script uses the standard library only.
#
# Build context: this folder. compose.yaml here builds it.

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /demo
COPY demo_check.py /demo/

USER 10001:10001
ENTRYPOINT ["python", "/demo/demo_check.py"]
