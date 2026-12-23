"""The health answers of the portal (docs/contracts/api/portal.md, 7.1).

The portal answers them twice: at /healthz and /readyz (Docker's health check calls the
container directly) and at /api/healthz and /api/readyz (the front door passes /api/ on, and
the welcome job polls /api/readyz through it).

GET healthz  200 {"status": "ok", "service": "portal", "cell": "<cell>"}
GET readyz   200 {"status": "ready", "checks": {"portal_db": true, "keycloak": true,
                                                 "ask_service": true, "local_model": true}}
             503 {"status": "not_ready", "checks": {...}}

Checks:
  portal_db     SELECT 1 on the portal database
  keycloak      the JWKS address of the realm answers 200 (asked at KEYCLOAK_INTERNAL_URL)
  ask_service   GET {ASK_URL}/readyz answers 200
  local_model   for information only, it never changes "status": the value of
                checks.local_model in the body of that same ask-service answer, and false
                when ask-service gave no answer or does not report it

The two outside checks go through platform_client, the only module that calls out.
"""

from django.conf import settings
from django.db import connection

from ifp_common.logging import log_event

from platform_client import ask, keycloak


def healthz_body() -> dict:
    return {"status": "ok", "service": settings.IFP.ifp_service, "cell": settings.IFP.ifp_cell}


def database_ready() -> bool:
    """True if the portal can sign in to its database and run a query."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return True
    except Exception as exc:
        log_event("ready_check_failed", "warning", check="portal_db", exception=type(exc).__name__)
        return False


# Replaceable one by one in the tests.
READY_CHECKS = {"portal_db": database_ready, "keycloak": keycloak.jwks_ready, "ask": ask.readyz}


def readyz_answer() -> tuple[int, dict]:
    ask_service, local_model = READY_CHECKS["ask"]()
    checks = {
        "portal_db": bool(READY_CHECKS["portal_db"]()),
        "keycloak": bool(READY_CHECKS["keycloak"]()),
        "ask_service": bool(ask_service),
        "local_model": bool(local_model),
    }
    ready = checks["portal_db"] and checks["keycloak"] and checks["ask_service"]
    return (200 if ready else 503), {"status": "ready" if ready else "not_ready", "checks": checks}
