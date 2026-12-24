"""SLICE_ASK of POL-23 (stack/pol23.sh): asks the slice question as rob.risk in context eu-m001, the
way the portal does, and prints "<HTTP status> <error code or -> <body, cut>" of POST /v1/turns.

Run in portal-eu (it holds the portal's assertion key and OIDC client secret), fed on stdin, with
services/ask-service/checks/slice_check.py in SC_B64 (base64): its sign-in and its portal call are
used as they are.
"""

import base64
import json
import os
import types

sc = types.ModuleType("slice_check")
exec(compile(base64.b64decode(os.environ["SC_B64"]).decode(), "slice_check.py", "exec"), sc.__dict__)
person = sc.signin("rob.risk")
response = sc.ask("POST", "/v1/turns", person, sc.turn_body())
try:
    body = response.json()
except ValueError:
    body = {}
code = (body.get("error") or {}).get("code") if isinstance(body, dict) else None
print(response.status_code, code or "-", json.dumps(body)[:300])
