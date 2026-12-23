FROM ifp/python-base
# ifp/tick-replay - build context: the repository root.
#   docker build -f services/tick-replay/Dockerfile -t ifp/tick-replay .
#   docker build -f services/tick-replay/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.

# ---- service: the files of this image.
FROM ifp/python-base AS service
USER root
COPY services/tick-replay/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
# The generator of market.ticks and its helper package seedlib (stream.md 5.1).
COPY data-products/_lib/seedlib /app/data-products/_lib/seedlib
COPY data-products/market/ticks/generator.py /app/data-products/market/ticks/generator.py
COPY services/tick-replay/app /app/app
RUN python -m compileall -q /app/app /app/data-products
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "ifp_common.serve", "app.main:app"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY services/tick-replay/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
