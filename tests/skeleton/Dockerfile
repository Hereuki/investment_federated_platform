# Image of the skeleton checks: Python and the two check scripts, nothing else.
# No package is installed; both scripts use the standard library only.
#
# Build context: this folder. compose.yaml here builds it.

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /checks
COPY netprobe.py front_door.py /checks/

USER 10001:10001
ENTRYPOINT ["python", "/checks/netprobe.py"]
