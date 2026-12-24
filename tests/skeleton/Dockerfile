# Image of the skeleton checks: Python and the two check scripts, nothing else.
# No package is installed; both scripts use the standard library only.
#
# Build context: this folder. compose.yaml here builds it.

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /checks
COPY netprobe.py front_door.py /checks/

USER 10001:10001
ENTRYPOINT ["python", "/checks/netprobe.py"]
