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
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.db import connection

from ifp_common.logging import log_event

CHECK_TIMEOUT_SECONDS = 2
MAX_BODY_BYTES = 64 * 1024

# No proxy: both addresses are inside the Compose network. No credential is sent.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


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
    finally:
        connection.close()


def _get(url: str) -> tuple[int | None, dict | None]:
    """Status and JSON body of a plain GET. (None, None) when there was no answer."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with _OPENER.open(request, timeout=CHECK_TIMEOUT_SECONDS) as response:
            status, raw = response.status, response.read(MAX_BODY_BYTES)
    except urllib.error.HTTPError as exc:
        with exc:
            status, raw = exc.code, exc.read(MAX_BODY_BYTES)
    except Exception:
        return None, None
    try:
        body = json.loads(raw.decode("utf-8"))
    except Exception:
        body = None
    return status, body if isinstance(body, dict) else None


def jwks_url() -> str:
    """The key address of the realm, at Keycloak's address inside Docker. The realm's path is
    the path of KEYCLOAK_ISSUER (the address a browser sees)."""
    realm_path = urllib.parse.urlsplit(settings.IFP.keycloak_issuer).path.rstrip("/")
    return settings.IFP.keycloak_internal_url.rstrip("/") + realm_path + "/protocol/openid-connect/certs"


def keycloak_ready() -> bool:
    status, _ = _get(jwks_url())
    if status != 200:
        log_event("ready_check_failed", "warning", check="keycloak", status=status)
    return status == 200


def ask_service_checks() -> tuple[bool, bool]:
    """(ask_service, local_model) from one call of GET {ASK_URL}/readyz."""
    status, body = _get(settings.IFP.ask_url.rstrip("/") + "/readyz")
    if status != 200:
        log_event("ready_check_failed", "warning", check="ask_service", status=status)
    checks = (body or {}).get("checks")
    local_model = isinstance(checks, dict) and checks.get("local_model") is True
    return status == 200, local_model


# Replaceable one by one in the tests.
READY_CHECKS = {"portal_db": database_ready, "keycloak": keycloak_ready, "ask": ask_service_checks}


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
