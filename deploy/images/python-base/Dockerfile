# ifp/python-base: the base of every in-house Python image.
# Build context: the repository root.
#   docker build -f deploy/images/python-base/Dockerfile -t ifp/python-base .
#   docker build -f deploy/images/python-base/Dockerfile --target test .     (unit tests of libs/ifp_common)
#
# Holds: Python 3.13, the pinned packages of libs/ifp_common/requirements.txt, the package
# ifp_common, and the user 10001. No compiler and no build tool stays in the image.

# ---- wheel: builds the ifp_common wheel. Nothing of this stage stays in the image.
FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS wheel
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore
COPY libs/ifp_common/pyproject.toml /src/ifp_common/pyproject.toml
COPY libs/ifp_common/ifp_common /src/ifp_common/ifp_common
RUN pip wheel --no-deps --wheel-dir /wheels /src/ifp_common

# ---- base: what the run-time image and the test stage share.
FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS base
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore \
    HOME=/tmp
RUN groupadd --gid 10001 ifp \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin ifp \
 && mkdir -p /app /opt/ifp
COPY libs/ifp_common/requirements.txt /opt/ifp/requirements.txt
COPY libs/ifp_common/requirements-test.txt /opt/ifp/requirements-test.txt
RUN pip install --no-deps -r /opt/ifp/requirements.txt && pip check
RUN --mount=type=bind,from=wheel,source=/wheels,target=/wheels \
    pip install --no-deps --no-index /wheels/ifp_common-*.whl && pip check
WORKDIR /app

# ---- test: unit tests of libs/ifp_common. Build with --target test.
FROM base AS test
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY libs/ifp_common/tests /opt/ifp/tests/ifp_common
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /opt/ifp/tests/ifp_common
# The health probe of every in-house container is written with bash's /dev/tcp. A base image
# without bash, or with a bash that lacks it, must fail here and not at the first start.
RUN bash -c 'exec 3<>/dev/tcp/127.0.0.1/1' 2>/tmp/probe.txt; grep -q "Connection refused" /tmp/probe.txt

# ---- run-time image (the last stage, so it is the default target).
FROM base
USER 10001:10001
