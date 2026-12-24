"""The start-up work of oversight-service, done before the server listens:

  1. the keys: the public key set (the session key of session-service, the envelope key of
     steward-query, the assertion keys of the callers) and the own assertion key;
  2. the generated files of the image (app.generated.Generated).

Anything that goes wrong stops the process with one plain sentence and no stack trace (exit
code 1). A key is never part of a message. Keycloak's keys are fetched later, from
session-service, when the first token is checked (the identity check of /readyz says so).
"""

from __future__ import annotations

from ifp_common import keys
from ifp_common.audit import AuditClient
from ifp_common.keycloak import KeycloakVerifier, session_service_jwks
from ifp_common.keys import KeySet
from ifp_common.logging import log_event

from app.api import Runtime
from app.callees import Callees
from app.generated import GENERATED_DIR, Generated, GeneratedProblem


class StartProblem(SystemExit):
    def __init__(self, message: str):
        super().__init__(f"oversight-service cannot start: {message}")
        self.message = message


def read_keys(settings) -> KeySet:
    try:
        keyset = KeySet.load(settings.ifp_keys_dir, cell=settings.ifp_cell)
        keys.own_private_key("assertion", settings.ifp_keys_dir)
    except Exception as exc:  # KeyFileError and anything else a broken key folder gives
        log_event("keys_unusable", "error", exception=type(exc).__name__)
        detail = str(exc) if isinstance(exc, keys.KeyFileError) else "the key folder cannot be read."
        raise StartProblem(f"{detail} The keys are made by keys-init and mounted at {settings.ifp_keys_dir}.") from None
    cell = settings.ifp_cell
    for kid, what in ((f"{cell}.session-service.session", "the session key of session-service"),
                      (f"{cell}.steward-query.envelope", "the envelope key of steward-query")):
        if keyset.find(kid) is None:
            raise StartProblem(f"the public key set has no {what} (public/keys.json).")
    return keyset


def read_generated(folder: str = GENERATED_DIR) -> Generated:
    try:
        return Generated.load(folder)
    except GeneratedProblem as problem:
        log_event("generated_files_unusable", "error")
        raise StartProblem(f"{problem}. The generated files are baked into the image.") from None


def build_runtime(settings, folder: str = GENERATED_DIR) -> Runtime:
    keyset = read_keys(settings)
    generated = read_generated(folder)
    log_event("start_prepared", release=generated.release.get("release"), contracts=sorted(generated.contracts),
              role_gate=settings.role_gate)
    return Runtime(
        settings=settings, generated=generated, keyset=keyset, audit=AuditClient(settings.audit_url),
        keycloak=KeycloakVerifier(settings.keycloak_issuer, session_service_jwks(settings.session_url),
                                  settings.platform_audience, [f"ifp-portal-{settings.ifp_cell}"],
                                  cache_seconds=settings.keycloak_jwks_cache_seconds),
        callees=Callees(settings),
    )
