"""The start-up work of the agents instance, done before the server listens:

  1. the keys: the public key set (with the session key of session-service and this
     instance's own public keys), the own assertion key and the own envelope key;
  2. the generated files of the image (app.generated.Generated), checked for consistency;
  3. QUERY_ENGINE=translated_sql: every graph template carries its stored SQL, otherwise the
     instance does not start (exit code 2, log event template_without_sql);
  4. the engine of every contract, QUERY_ENGINE_<CONTRACT> (app/engine.py): every template can
     run on its contract's engine (exit code 2, log event template_engine_missing); for a
     contract on neo4j, the caps of the Neo4j path from generated/policy/data.json and the
     deny expansion (graph/deny/<contract>.json) of every contract with a traversal or
     algorithm template.

Anything that goes wrong stops the process with one plain sentence and no stack trace (exit
code 1; 2 for the case of item 3). A key is never part of a message.
"""

from __future__ import annotations

import os
import sys

from ifp_common import keys
from ifp_common.caps import CapsProblem, caps_from_policy_data
from ifp_common.audit import AuditClient
from ifp_common.http import service_client
from ifp_common.keys import KeySet
from ifp_common.logging import log_event, setup_logging

from app import clients, engine
from app.algolock import AlgorithmLock
from app.api import Runtime, create_agents_app
from app.calls import CallCounter
from app.graph import GraphSlots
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


# The caps the Neo4j path reads (policy/caps.yaml, drawing 07 "Caps - final values").
GRAPH_CAPS = ("graph_budget_seconds", "algorithms_per_cell", "algorithm_lock_wait_seconds", "projection_max_nodes",
              "projection_max_relationships", "graph_calls_per_session", "algorithm_calls_per_person_per_hour")


def read_engines(settings, generated: Generated, environ=None) -> tuple[dict, dict | None]:
    """Item 4 of the start: the engine of every served contract and, when one is on neo4j, the
    caps of the Neo4j path."""
    try:
        engines, unused = engine.read_engines(os.environ if environ is None else environ, generated.served)
        if unused:
            log_event("engine_setting_unused", "warning", settings=unused[:20])
        served = {key: value for key, value in generated.templates.items() if key[0] in generated.served}
        engine.check_templates(engines, served)
    except engine.EngineProblem as problem:
        log_event("template_engine_missing" if problem.code == 2 else "engine_setting_invalid", "error")
        raise StartProblem(str(problem), code=problem.code) from None
    if "neo4j" not in engines.values():
        return engines, None
    try:
        caps = caps_from_policy_data(generated.policy, GRAPH_CAPS)
        for contract, chosen in sorted(engines.items()):
            if chosen == "neo4j" and any(template.get("kind") in engine.NEO4J_ONLY_KINDS
                                         for (name, _), template in generated.templates.items() if name == contract):
                generated.deny_expansion(contract)
    except (CapsProblem, GeneratedProblem) as problem:
        log_event("generated_files_unusable", "error")
        raise StartProblem(f"{problem}. The generated files are baked into the image.") from None
    return engines, caps


def build_runtime(settings, folder: str = GENERATED_DIR) -> Runtime:
    keyset = read_keys(settings)
    generated = read_generated(settings, folder)
    engines, graph_caps = read_engines(settings, generated)
    log_event("start_prepared", release=generated.release.get("release"), contracts=sorted(generated.served),
              engine=settings.query_engine,
              engines=sorted(f"{contract}={chosen}" for contract, chosen in engines.items()))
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
        engines=engines,
        graph_caps=graph_caps,
        graph_slots=GraphSlots(settings.graph_slot_url_template),
        algorithm_lock=AlgorithmLock(cell=settings.ifp_cell,
                                     wait_seconds=(graph_caps or {}).get("algorithm_lock_wait_seconds", 3)),
        graph_calls=CallCounter(),
    )


def build_agents_app(settings):
    setup_logging()
    return create_agents_app(build_runtime(settings))
