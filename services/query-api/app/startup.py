"""The start-up work of the agents instance, done before the server listens:

  1. the keys: the public key set (with the session key of session-service and this
     instance's own public keys), the own assertion key and the own envelope key;
  2. the generated files of the image (app.generated.Generated), checked for consistency;
  3. QUERY_ENGINE=translated_sql: every graph template carries its stored SQL, otherwise the
     instance does not start (exit code 2, log event template_without_sql).

Anything that goes wrong stops the process with one plain sentence and no stack trace (exit
code 1; 2 for the case of item 3). A key is never part of a message.
"""

from __future__ import annotations

import sys

from ifp_common import keys
from ifp_common.audit import AuditClient
from ifp_common.http import service_client
from ifp_common.keys import KeySet
from ifp_common.logging import log_event, setup_logging

from app import clients
from app.api import Runtime, create_agents_app
from app.generated import GENERATED_DIR, Generated, GeneratedProblem


class StartProblem(SystemExit):
    """query-api cannot start. Python prints the message on stderr and exits with `code`."""

    def __init__(self, message: str, code: int = 1):
        text = f"query-api cannot start: {message}"
        if code == 1:
            super().__init__(text)  # Python prints the text and exits with 1
        else:
            sys.stderr.write(text + "\n")
            sys.stderr.flush()
            super().__init__(code)
        self.message = message


def read_keys(settings) -> KeySet:
    try:
        keyset = KeySet.load(settings.ifp_keys_dir, cell=settings.ifp_cell)
        keys.own_private_key("assertion", settings.ifp_keys_dir)
        keys.own_private_key("envelope", settings.ifp_keys_dir)
    except Exception as exc:  # KeyFileError and anything else a broken key folder gives
        log_event("keys_unusable", "error", exception=type(exc).__name__)
        detail = str(exc) if isinstance(exc, keys.KeyFileError) else "the key folder cannot be read."
        raise StartProblem(f"{detail} The keys are made by keys-init and mounted at {settings.ifp_keys_dir}.") from None
    cell = settings.ifp_cell
    for kid, what in ((f"{cell}.session-service.session", "the session key of session-service"),
                      (f"{cell}.{settings.ifp_service}.envelope", "this instance's envelope key")):
        if keyset.find(kid) is None:
            raise StartProblem(f"the public key set has no {what} (public/keys.json).")
    return keyset


def read_generated(settings, folder: str = GENERATED_DIR) -> Generated:
    try:
        generated = Generated.load(folder, mode=settings.query_api_mode)
    except GeneratedProblem as problem:
        log_event("generated_files_unusable", "error")
        raise StartProblem(f"{problem}. The generated files are baked into the image.") from None
    if settings.query_engine == "translated_sql":
        missing = generated.templates_without_sql()
        if missing:
            log_event("template_without_sql", "error", templates=missing[:20])
            raise StartProblem("QUERY_ENGINE is translated_sql, but a graph template has no stored SQL.", code=2)
    return generated


def build_runtime(settings, folder: str = GENERATED_DIR) -> Runtime:
    keyset = read_keys(settings)
    generated = read_generated(settings, folder)
    log_event("start_prepared", release=generated.release.get("release"), contracts=sorted(generated.served),
              engine=settings.query_engine)
    return Runtime(
        settings=settings,
        generated=generated,
        keyset=keyset,
        audit=AuditClient(settings.audit_url),
        session_client=service_client("session-service", settings.session_url),
        registry=clients.Registry(settings.registry_url),
        policy=clients.Policy(settings.opa_url),
        slots=clients.Slots(settings.slot_url_template),
        build_db=clients.BuildDb(settings.build_db_pool_max, settings.query_timeout_seconds),
        # The systems instance has no network to the embedding server (and no EMBEDDING_URL).
        embedding=clients.Embedding(settings.embedding_url) if getattr(settings, "embedding_url", None) else None,
        catalog=clients.Catalog(settings.catalog_url),
    )


def build_agents_app(settings):
    setup_logging()
    return create_agents_app(build_runtime(settings))
