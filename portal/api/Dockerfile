FROM ifp/python-base
# ifp/portal - build context: the repository root.
#   docker build -f portal/api/Dockerfile -t ifp/portal .
#   docker build -f portal/api/Dockerfile --target test .        (runs the unit tests)
#
# Line 1 is fixed for every in-house image: the Compose files make the name ifp/python-base
# resolve to the base image built in the same run. A first line cannot also name a stage,
# so the stage below starts from the same image again, with a name.
#
# One image, two containers: portal-<cell> (serves on port 8000) and portal-migrate-<cell>
# (creates or upgrades the tables, then exits). IFP_SERVICE says which; see portal/__main__.py.

# ---- service: the Django project.
FROM ifp/python-base AS service
USER root
COPY portal/api/requirements.txt /opt/ifp/service-requirements.txt
RUN pip install --no-deps -r /opt/ifp/service-requirements.txt && pip check
COPY portal/api/manage.py /app/manage.py
COPY portal/api/portal /app/portal
RUN python -m compileall -q /app/portal /app/manage.py
ENV DJANGO_SETTINGS_MODULE=portal.settings
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "portal"]

# ---- test: the unit tests run while this stage is built. Build with --target test.
FROM service AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY portal/api/tests /app/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider /app/tests

# ---- run-time image (the last stage, so it is the default target).
FROM service
