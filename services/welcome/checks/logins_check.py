"""JWL-10 on the running platform: every login the welcome banner printed signs in, in each of its
cells, and sees exactly the working contexts printed for it.

Fed to Python after portal/api/checks/browser.py (one stream on stdin) by checks/stack_check.sh,
in a throw-away container in the network view of `edge`: http://localhost:8080, :8081 and :8082
are the front door, as for a person's browser on the host. BANNER_B64 holds the banner as
welcome printed it on stdout (base64).

For each row of the table: for each cell printed (EU -> 8080, US -> 8081) the scripted browser
signs in with the printed user name and password through Keycloak's page, reads
GET /api/v1/contexts and signs out. The labels seen in all its cells together must be the
printed working contexts. A row without a cell ("-") must not get a context in either cell.

One line "ok" or "FAIL" per login; exit code 0 only when every line is ok.
"""

import base64
import os
import sys

banner = base64.b64decode(os.environ["BANNER_B64"]).decode("utf-8")
lines = banner.splitlines()
header = next(i for i, line in enumerate(lines) if line.startswith(" USER ") and "WORKING CONTEXTS" in line)
column = lines[header].index("WORKING CONTEXTS")
rows = []
for line in lines[header + 1:]:
    if not line.strip():
        break
    if line[1] != " ":
        head = line[:column].split()
        rows.append({"user": head[0], "password": head[1], "role": head[2], "cells": " ".join(head[3:]),
                     "contexts": line[column:]})
    else:
        rows[-1]["contexts"] += " " + line[column:].strip()

failures = 0
print(f"      | {len(rows)} logins in the banner")
for row in rows:
    printed = [] if row["contexts"].strip() == "-" else [c.strip() for c in row["contexts"].split(";") if c.strip()]
    cells = [] if row["cells"] == "-" else [c.strip().lower() for c in row["cells"].split(",")]
    seen, notes = [], []
    good = True
    for cell in cells or ["eu", "us"]:
        browser = Browser()
        try:
            signed = browser.sign_in(row["user"], row["password"], cell=cell)
            items = browser.api("GET", "/api/v1/contexts", cell=cell)
            me = browser.api("GET", "/api/v1/me", cell=cell).json()
            labels = [item["label"] for item in items.json().get("items", [])] if items.status == 200 else []
            notes.append(f"{cell.upper()}: signed in ({me.get('user', {}).get('username')}), contexts {items.status} {labels}")
            if cells:
                good = good and me.get("signed_in") is True and me.get("cell") == cell and items.status == 200
            else:
                good = good and not labels
            seen += labels
            browser.api("POST", "/api/v1/auth/logout", cell=cell)
        except AssertionError as exc:
            notes.append(f"{cell.upper()}: no sign-in ({str(exc)[:80]})")
            if cells:
                good = False
    if cells:
        good = good and sorted(seen) == sorted(printed)
    if not good:
        failures += 1
    print(f"{'ok   ' if good else 'FAIL '} JWL-10 {row['user']} ({row['cells']}): printed {printed or '-'}; " + "; ".join(notes))
    sys.stdout.flush()

print("every printed login: all ok" if failures == 0 else f"every printed login: {failures} FAIL")
sys.exit(0 if failures == 0 and len(rows) > 0 else 1)
