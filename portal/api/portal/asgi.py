"""The ASGI entry of the portal: python -m ifp_common.serve portal.asgi:application --lifespan off"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "portal.settings")

application = get_asgi_application()
