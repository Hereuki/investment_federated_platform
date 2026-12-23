"""The start-up work of ask-service, done before the server listens, so that /healthz answers
200 only when it is finished:

  1. read the keys: the public key set (with the envelope key of query-api and the session
     key of session-service), the service's own assertion key and question-hash key;
  2. read the generated files of the image (app.generated.Release);
  3. apply the migrations as ask_owner, under the advisory lock 7204.

Then, in the application's start (app.api, still before the server listens), every turn still
received, running or filing from before a restart is marked interrupted (run_interrupted).

release.loaded is written afterwards, in the background (app.api.record_release), retried
until audit-service is up. Anything that goes wrong here stops the process with one plain
sentence (StartProblem, an exit with code 1) and no stack trace. A key or a password is never
part of a message.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from ifp_common import keys
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.migrate import MigrationError, apply_migrations

from app.config import Settings
from app.generated import GENERATED_DIR, GeneratedProblem, Release

MIGRATIONS_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations")
LOCK_KEY = 7204
SCHEMA = "ask"
OWNER_ROLE = "ask_owner"
APP_ROLE = "ask_app"


class StartProblem(SystemExit):
    """ask-service cannot start. Python prints the message on stderr and exits with code 1."""

    def __init__(self, message: str):
        super().__init__("ask-service cannot start: " + message)
        self.message = message


@dataclass(frozen=True)
class Prepared:
    keyset: KeySet
    question_key: bytes
    release: Release


def read_keys(settings: Settings) -> tuple[KeySet, bytes]:
    try:
        keyset = KeySet.load(settings.ifp_keys_dir, cell=settings.ifp_cell)
        keys.own_private_key("assertion", settings.ifp_keys_dir)
        question_key = keys.load_secret("question-hash", settings.ifp_keys_dir)
    except Exception as exc:  # KeyFileError and anything else a broken key folder gives
        log_event("keys_unusable", "error", exception=type(exc).__name__)
        detail = str(exc) if isinstance(exc, keys.KeyFileError) else "the key folder cannot be read."
        raise StartProblem(f"{detail} The keys are made by keys-init and mounted at {settings.ifp_keys_dir}.") from None
    for kid, what in ((f"{settings.ifp_cell}.session-service.session", "the session key of session-service"),
                      (f"{settings.ifp_cell}.query-api.envelope", "the envelope key of query-api")):
        if keyset.find(kid) is None:
            raise StartProblem(f"the public key set has no {what} (public/keys.json).")
    return keyset, question_key


def read_generated(folder: str = GENERATED_DIR) -> Release:
    try:
        release = Release.load(folder)
    except GeneratedProblem as problem:
        log_event("generated_files_unusable", "error")
        raise StartProblem(str(problem)) from None
    if not release.files_ok:
        log_event("generated_files_differ_from_release", "error")
    return release


def migrate(settings: Settings, folder: str = MIGRATIONS_FOLDER) -> list[str]:
    try:
        return apply_migrations(
            host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
            user=OWNER_ROLE, password=settings.ifp_pw_ask_owner.get_secret_value(),
            folder=folder, lock_key=LOCK_KEY, schema=SCHEMA,
        )
    except MigrationError as problem:
        log_event("migrations_failed", "error")
        raise StartProblem(str(problem)) from None


def prepare(settings: Settings, folder: str = GENERATED_DIR) -> Prepared:
    keyset, question_key = read_keys(settings)
    release = read_generated(folder)
    applied = migrate(settings)
    log_event("start_prepared", migrations_applied=len(applied),
              release=release.document.get("release"), generated_ok=release.files_ok)
    return Prepared(keyset=keyset, question_key=question_key, release=release)
