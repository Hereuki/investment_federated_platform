"""The start-up work of session-service, done before the server listens, so that /healthz
answers 200 only when it is finished (api/session-service.md, section 9):

  1. read the keys: the public key set, the service's own assertion key and session key;
  2. read the generated files of the image: the policy data, the contracts, release.json;
  3. apply the migrations as session_owner, under the advisory lock 7203.

release.loaded is written afterwards, in the background (app.api.record_release), retried
until audit-service is up. Anything that goes wrong here stops the process with one plain
sentence (StartProblem, an exit with code 1) and no stack trace. A password is never part of
a message.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from ifp_common import keys
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.migrate import MigrationError, apply_migrations

from app import release as release_module
from app.config import Settings
from app.policydata import Policy, PolicyDataProblem, load_policy

MIGRATIONS_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations")
LOCK_KEY = 7203
SCHEMA = "ses"
OWNER_ROLE = "session_owner"
APP_ROLE = "session_app"


class StartProblem(SystemExit):
    """session-service cannot start. Python prints the message on stderr and exits with code 1."""

    def __init__(self, message: str):
        super().__init__("session-service cannot start: " + message)
        self.message = message


@dataclass(frozen=True)
class Prepared:
    policy: Policy
    keyset: KeySet
    release: dict


def read_keys(settings: Settings) -> KeySet:
    try:
        keyset = KeySet.load(settings.ifp_keys_dir, cell=settings.ifp_cell)
        keys.own_private_key("assertion", settings.ifp_keys_dir)
        keys.own_private_key("session", settings.ifp_keys_dir)
    except Exception as exc:  # KeyFileError and anything else a broken key folder gives
        log_event("keys_unusable", "error", exception=type(exc).__name__)
        detail = str(exc) if isinstance(exc, keys.KeyFileError) else "the key folder cannot be read."
        raise StartProblem(f"{detail} The keys are made by keys-init and mounted at {settings.ifp_keys_dir}.") from None
    if keyset.find(f"{settings.ifp_cell}.session-service.session") is None:
        raise StartProblem("the public key set has no session key of session-service (public/keys.json).")
    return keyset


def read_generated(settings: Settings) -> tuple[Policy, dict]:
    try:
        policy = load_policy(settings.ifp_cell)
        release = release_module.load_release()
    except (PolicyDataProblem, release_module.ReleaseProblem) as problem:
        log_event("generated_files_unusable", "error")
        raise StartProblem(str(problem)) from None
    return policy, release


def migrate(settings: Settings, folder: str = MIGRATIONS_FOLDER) -> list[str]:
    try:
        return apply_migrations(
            host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
            user=OWNER_ROLE, password=settings.ifp_pw_session_owner.get_secret_value(),
            folder=folder, lock_key=LOCK_KEY, schema=SCHEMA,
        )
    except MigrationError as problem:
        log_event("migrations_failed", "error")
        raise StartProblem(str(problem)) from None


def prepare(settings: Settings) -> Prepared:
    keyset = read_keys(settings)
    policy, release = read_generated(settings)
    applied = migrate(settings)
    log_event("start_prepared", migrations_applied=len(applied), release=release.get("release"),
              wall_scopes=len(policy.scopes_of(settings.ifp_cell)), systems=len(policy.registered_systems()))
    return Prepared(policy=policy, keyset=keyset, release=release)
