"""Django settings of the portal. Every value comes from the environment (portal/config.py).

Nothing a person types is stored by the portal (docs/contracts/data-model.md, section 7).
There are no Django users: people exist only in Keycloak.
"""

import logging
from urllib.parse import urlsplit

from ifp_common.logging import setup_logging

from portal import config

# One JSON object per line on stdout; Django's own logging set-up is switched off.
# Django's request logger writes the request path into its messages ("Not Found: /..."), and
# a path can carry business identifiers. It is switched off; the portal's own middleware and
# portal/apps.py log the status and any unhandled exception instead.
LOGGING_CONFIG = None
setup_logging()
logging.getLogger("django.request").disabled = True

IFP = config.load()  # stops the start with a plain message if a variable is missing

SECRET_KEY = config.django_secret_key(IFP.ifp_keys_dir)
DEBUG = False

# The portal is reached through the front door (edge), by Docker's health check, and by its
# service name. Any other Host header is refused with 400 (portal/middleware.py).
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]", "edge", f"portal-{IFP.ifp_cell}"]
if isinstance(IFP, config.PortalSettings):
    _public_host = urlsplit(IFP.portal_public_url).hostname
    if _public_host and _public_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_public_host)

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "portal",
    "portal.accounts",
]

MIDDLEWARE = [
    "portal.middleware.request_context",
]

ROOT_URLCONF = "portal.urls"
ASGI_APPLICATION = "portal.asgi.application"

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

# Cookies. Nothing sets a cookie yet; the names are fixed here so that the portal branch
# cannot get them wrong. They carry the cell, because browsers share cookies across the
# ports of one host.
if isinstance(IFP, config.PortalSettings):
    SESSION_COOKIE_NAME = IFP.session_cookie_name
    CSRF_COOKIE_NAME = IFP.csrf_cookie_name
    SESSION_COOKIE_SECURE = IFP.cookie_secure
    CSRF_COOKIE_SECURE = IFP.cookie_secure
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
