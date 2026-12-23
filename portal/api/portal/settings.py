"""Django settings of the portal. Every value comes from the environment (portal/config.py).

Nothing a person types is stored by the portal (docs/contracts/data-model.md, section 7).
There are no Django users: people exist only in Keycloak. Installed Django parts: content
types and the CSRF middleware (docs/contracts/api/portal.md, 4). Not installed: auth, admin,
sessions, messages.
"""

import logging
import secrets

from ifp_common.logging import setup_logging

from portal import config

# One JSON object per line on stdout; Django's own logging set-up is switched off.
# Django's request logger writes the request path into its messages ("Not Found: /..."), and
# a path can carry business identifiers. It is switched off; the portal's own middleware and
# portal/apps.py log the status and any unhandled exception instead.
LOGGING_CONFIG = None
setup_logging()
logging.getLogger("django.request").disabled = True
logging.getLogger("django.security.csrf").disabled = True

IFP = config.load()  # stops the start with a plain message if a variable is missing
SERVING = isinstance(IFP, config.PortalSettings)

if SERVING:
    # The three key files; a missing one stops the start (portal.md, 12).
    IFP_KEYS = config.load_keys(IFP.ifp_keys_dir)
    SECRET_KEY = IFP_KEYS.django_secret
else:
    # portal-migrate has no key files (portal.md, 10). Nothing it does signs anything.
    IFP_KEYS = None
    SECRET_KEY = secrets.token_urlsafe(64)
DEBUG = False

# The portal is reached through the front door (edge), by Docker's health check, and by its
# service name. Any other Host header is refused with 400 (core/middleware.py).
if SERVING:
    ALLOWED_HOSTS = IFP.allowed_hosts()
else:
    ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

INSTALLED_APPS = [
    # core first: its management commands (export_openapi_schema, purge_sessions) win.
    "core",
    "django.contrib.contenttypes",
    "ninja",
    "portal",
    "platform_client",
    "accounts",
    "contexts",
    "ask",
    "conversations",
    "feedback",
    "library",
    "stewardship",
    "oversight",
]

MIDDLEWARE = [
    "core.middleware.request_context",  # request id, error bodies, no-store, one log line
    "core.middleware.body_limit",  # 413 payload_too_large over 64 KiB
    "django.middleware.csrf.CsrfViewMiddleware",  # reads and sets the CSRF cookie
    "accounts.middleware.web_session",  # CSRF on changing requests, the web session
]

ROOT_URLCONF = "portal.urls"
ASGI_APPLICATION = "portal.asgi.application"

# Only for the browsable page of PORTAL_DEV_DOCS (django-ninja's template).
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True, "OPTIONS": {}}]

if IFP.portal_db_engine == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": IFP.portal_db_host,
            "PORT": "5432",
            "NAME": IFP.portal_db_name,
            "USER": IFP.portal_db_user,
            "PASSWORD": config.database_password(IFP),
            "CONN_MAX_AGE": 0,
            "OPTIONS": {"connect_timeout": 3},
        }
    }
else:  # unit tests only
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": IFP.portal_db_name,
        }
    }

# The role the serving container signs in as. The migration job gives it its rights on the
# tables (portal/apps.py). The name is fixed by data-model.md, section 7.
PORTAL_APP_ROLE = "portal_app"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
USE_I18N = False

# A request body is at most 64 KiB (portal.md, 6: 413 payload_too_large).
MAX_BODY_BYTES = 64 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_BODY_BYTES

# Cookies (portal.md, 5.1). They carry the cell, because browsers share cookies across the ports
# of one host. The session cookie is the portal's own (accounts/); Django's session app is not
# installed. The CSRF cookie is Django's.
if SERVING:
    SESSION_COOKIE_NAME = IFP.session_cookie_name
    CSRF_COOKIE_NAME = IFP.csrf_cookie_name
    SESSION_COOKIE_SECURE = IFP.cookie_secure
    CSRF_COOKIE_SECURE = IFP.cookie_secure
    CSRF_COOKIE_AGE = IFP.session_max_seconds
    # The only trusted origin is the address a browser uses (portal.md, 5.6).
    CSRF_TRUSTED_ORIGINS = [IFP.portal_public_url]
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # the page reads it
CSRF_COOKIE_PATH = "/"
CSRF_HEADER_NAME = "HTTP_X_CSRFTOKEN"
CSRF_USE_SESSIONS = False
CSRF_FAILURE_VIEW = "core.views.csrf_failed"
