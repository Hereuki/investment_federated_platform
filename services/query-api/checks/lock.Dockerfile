FROM ifp/python-base
# QRY-38 at L2: the query API's algorithm lock and its check, nothing else (checks/compose.lock.yaml).
COPY services/query-api/app /app/app
COPY services/query-api/checks/lock_check.py /check/lock_check.py
ENTRYPOINT ["python", "/check/lock_check.py"]
