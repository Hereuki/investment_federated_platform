"""Writes the OpenAPI document of the code without a running platform (Dockerfile target openapi).

    python /app/core/export_document.py <file>

The serving settings need the three key files and the wiring variables; this script makes
throw-away ones in a temporary folder (nothing leaves it), then runs the same code as
`python manage.py export_openapi_schema --output <file>`. The document does not depend on any
of these values.
"""

import base64
import os
import secrets
import sys
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

THROW_AWAY_ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "portal",
    "PORTAL_PUBLIC_URL": "http://localhost:8080",
    "PORTAL_DB_HOST": "portal-db-eu",
    "PORTAL_DB_NAME": ":memory:",
    "PORTAL_DB_USER": "portal_app",
    "PORTAL_DB_ENGINE": "sqlite",
    "ASK_URL": "http://ask-service-eu:8000",
    "KEYCLOAK_ISSUER": "http://localhost:8082/realms/ifp",
    "KEYCLOAK_INTERNAL_URL": "http://keycloak:8080",
    "OIDC_CLIENT_ID": "ifp-portal-eu",
    "OIDC_CLIENT_SECRET": "throw-away",
    "PLATFORM_AUDIENCE": "ifp-platform-eu",
    "SESSION_COOKIE_NAME": "ifp_eu_session",
    "CSRF_COOKIE_NAME": "ifp_eu_csrf",
    "COOKIE_SECURE": "false",
    "IFP_LOG_LEVEL": "error",
}


def write_key_files(folder: str) -> None:
    """The three key files of the portal, as keys-init writes them (tokens.md, 1.4)."""
    own = os.path.join(folder, "own")
    os.makedirs(own, exist_ok=True)
    pem = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    files = {
        "assertion.key": pem,
        "django-secret.key": secrets.token_urlsafe(48)[:64].ljust(64, "x").encode("ascii") + b"\n",
        "token-enc.key": base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=") + b"\n",
    }
    for name, data in files.items():
        path = os.path.join(own, name)
        with open(path, "wb") as handle:
            handle.write(data)
        os.chmod(path, 0o400)


def main(argv: list[str]) -> int:
    output = argv[1] if len(argv) > 1 else "-"
    folder = tempfile.mkdtemp(prefix="portal-keys-")
    write_key_files(folder)
    os.environ.update(THROW_AWAY_ENV)
    os.environ["IFP_KEYS_DIR"] = folder
    os.environ["DJANGO_SETTINGS_MODULE"] = "portal.settings"
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import django

    django.setup()
    from django.core.management import call_command

    call_command("export_openapi_schema", output=output)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
