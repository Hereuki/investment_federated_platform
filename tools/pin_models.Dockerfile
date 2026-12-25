# The developer tool tools/pin_models.py as an image, for a host that has only Docker.
# The build context is the repository root. No folder is mounted: the pins file goes in with
# COPY and the new one is printed.
#
#   docker compose -f tools/compose.tools.yaml build pin-models
#   docker compose -f tools/compose.tools.yaml run --rm -T pin-models > pins.new.json
#
# This image is a developer tool. It is not part of "docker compose up".

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /work
COPY tools/pin_models.py tools/pin_models.py
COPY services/model-fetch/pins.json services/model-fetch/pins.json
USER 10001:10001
ENTRYPOINT ["python", "tools/pin_models.py", "--output", "-"]
