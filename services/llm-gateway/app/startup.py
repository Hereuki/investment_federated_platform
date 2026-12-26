"""The start-up work of llm-gateway, done before the server listens, so that /healthz answers
200 only when it is finished:

  1. read the keys: the public key set (with the envelope key of query-api and the session
     key of session-service), the service's own assertion key and question-hash key;
  2. read the generated files of the image (app.generated.Release).

release.loaded is written afterwards, in the background (app.api.record_release), retried
until audit-service is up. Anything that goes wrong here stops the process with one plain
sentence (StartProblem, an exit with code 1) and no stack trace. A key is never part of a
message.

Instructions that differ from their release fingerprint do not stop the start: the service
starts, /readyz says generated = false, and runs are refused with 503
instructions_unregistered (api/llm-gateway.md, case 22).
"""

from __future__ import annotations

from dataclasses import dataclass

from ifp_common import keys
from ifp_common.keys import KeySet
from ifp_common.logging import log_event

from app.config import Settings
from app.generated import GENERATED_DIR, CapsInvalid, GeneratedProblem, Release


class StartProblem(SystemExit):
    """llm-gateway cannot start. Python prints the message on stderr and exits with `code` (1; 2
    for caps that cannot be used, api/llm-gateway.md 3)."""

    def __init__(self, message: str, code: int = 1):
        text = "llm-gateway cannot start: " + message
        if code == 1:
            super().__init__(text)
        else:
            import sys

            sys.stderr.write(text + "\n")
            sys.stderr.flush()
            super().__init__(code)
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
    except CapsInvalid as problem:
        log_event("caps_invalid", "error")
        raise StartProblem(str(problem), code=2) from None
    if not release.ready():
        log_event("instructions_unregistered", "error",
                  agents=[agent for agent, files in sorted(release.agents.items()) if not files.registered],
                  policy_data_ok=release.policy_data_ok)
    return release


def prepare(settings: Settings, folder: str = GENERATED_DIR) -> Prepared:
    keyset, question_key = read_keys(settings)
    release = read_generated(folder)
    log_event("start_prepared", release=release.document.get("release"), local_route=settings.local_route,
              hosted_configured=settings.hosted_configured(), registered=release.ready())
    return Prepared(keyset=keyset, question_key=question_key, release=release)
