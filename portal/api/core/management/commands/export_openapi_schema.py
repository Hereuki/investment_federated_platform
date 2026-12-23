"""python manage.py export_openapi_schema --output <file>   (docs/contracts/api/portal.md, 7.8, 13)

Writes the OpenAPI document django-ninja generates from the code, in one fixed form (keys sorted,
two spaces, a final newline), so that the committed copy portal/api-contract/portal.openapi.json
can be compared byte for byte (test PRT-18). Without --output (or with "-") it goes to stdout.
"""

import json
import sys

from django.core.management.base import BaseCommand


def document_text() -> str:
    from ninja.responses import NinjaJSONEncoder

    from portal.api import api

    # Through JSON once, so that every key is a string (status codes are numbers in the schema).
    schema = json.loads(json.dumps(api.get_openapi_schema(), cls=NinjaJSONEncoder))
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


class Command(BaseCommand):
    help = "Writes the portal's OpenAPI document."

    def add_arguments(self, parser):
        parser.add_argument("--output", default="-", help="file to write; - for stdout")
        parser.add_argument("--api", default=None, help="ignored: the portal has one API (portal.api.api)")

    def handle(self, *args, **options):
        text = document_text()
        if options["output"] in (None, "-"):
            sys.stdout.write(text)
        else:
            with open(options["output"], "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
