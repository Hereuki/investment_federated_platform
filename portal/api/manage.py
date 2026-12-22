#!/usr/bin/env python
"""Django's command line for the portal, for developers and for administration.

    python manage.py migrate --noinput      create or upgrade the portal tables
    python manage.py showmigrations         list them

The containers do not need it: the image starts with "python -m portal", which serves the
portal or runs the migrations, depending on IFP_SERVICE (see portal/__main__.py).
"""

import os
import sys


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "portal.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
