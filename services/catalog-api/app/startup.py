"""The start-up work of catalog-api, done before the server listens, so that /healthz answers
200 only when it is finished (api/catalog-api.md, section 7):

  1. read the keys: the public key set and the service's own assertion key;
  2. apply the migrations as catalog_owner, under the advisory lock 7803.

Anything that goes wrong stops the process with one plain sentence (StartProblem, an exit with
code 1) and no stack trace. A password is never part of a message.

release.loaded is written later, in the background (app.api.record_release).
"""

from __future__ import annotations

import os

from ifp_common import keys
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.migrate import MigrationError, apply_migrations

from app.config import Settings

MIGRATIONS_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations")
LOCK_KEY = 7803
SCHEMA = "cat"
OWNER_ROLE = "catalog_owner"
APP_ROLE = "catalog_app"


class StartProblem(SystemExit):
    """catalog-api cannot start. Python prints the message on stderr and exits with code 1."""

    def __init__(self, message: str):
        super().__init__("catalog-api cannot start: " + message)
        self.message = message


def read_keys(settings: Settings) -> KeySet:
    try:
        keyset = KeySet.load(settings.ifp_keys_dir, cell=settings.ifp_cell)
        keys.own_private_key("assertion", settings.ifp_keys_dir)
    except Exception as exc:  # KeyFileError and anything else a broken key folder gives
        log_event("keys_unusable", "error", exception=type(exc).__name__)
        detail = str(exc) if isinstance(exc, keys.KeyFileError) else "the key folder cannot be read."
        raise StartProblem(f"{detail} The keys are made by keys-init and mounted at {settings.ifp_keys_dir}.") from None
    return keyset


def migrate(settings: Settings, folder: str = MIGRATIONS_FOLDER) -> list[str]:
    try:
        return apply_migrations(
            host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
            user=OWNER_ROLE, password=settings.ifp_pw_catalog_owner.get_secret_value(),
            folder=folder, lock_key=LOCK_KEY, schema=SCHEMA,
        )
    except MigrationError as problem:
        log_event("migrations_failed", "error")
        raise StartProblem(str(problem)) from None


def prepare(settings: Settings) -> KeySet:
    keyset = read_keys(settings)
    applied = migrate(settings)
    log_event("start_prepared", migrations_applied=len(applied))
    return keyset
