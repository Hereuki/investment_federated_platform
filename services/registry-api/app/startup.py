"""The start-up work of registry-api, done before the server listens, so that /healthz
answers 200 only when it is finished (api/registry-api.md, section 7):

  1. read the keys: the public key set and the service's own assertion key;
  2. read the policy data of the image;
  3. apply the migrations as registry_owner, under the advisory lock 7802;
  4. as registry_app: make sure reg.slot has the rows 1 to REGISTRY_SLOT_COUNT, reg.slot the rows
     1 to REGISTRY_GRAPH_SLOT_COUNT of pool neo4j (drawing 07) and reg.cell_state
     its one row.

Anything that goes wrong stops the process with one plain sentence (StartProblem, an exit
with code 1) and no stack trace. A password is never part of a message.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import psycopg

from ifp_common import clock, keys
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.migrate import MigrationError, apply_migrations

from app.config import Settings
from app.policy import Policy, PolicyDataProblem, load_policy

MIGRATIONS_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations")
LOCK_KEY = 7802
SCHEMA = "reg"
OWNER_ROLE = "registry_owner"
APP_ROLE = "registry_app"

SEED_SLOTS = (
    "INSERT INTO reg.slot (pool, slot_no, state, generation, updated_at) "
    "SELECT 'ontop', n, 'idle', 0, %s FROM generate_series(1, %s) AS n ON CONFLICT (pool, slot_no) DO NOTHING"
)
SEED_GRAPH_SLOTS = (
    "INSERT INTO reg.slot (pool, slot_no, state, generation, updated_at) "
    "SELECT 'neo4j', n, 'idle', 0, %s FROM generate_series(1, %s) AS n ON CONFLICT (pool, slot_no) DO NOTHING"
)
SEED_CELL_STATE = "INSERT INTO reg.cell_state (one_row) VALUES (true) ON CONFLICT (one_row) DO NOTHING"
HIGHEST_SLOT = "SELECT max(slot_no) FROM reg.slot WHERE pool = 'ontop'"
HIGHEST_GRAPH_SLOT = "SELECT coalesce(max(slot_no), 0) FROM reg.slot WHERE pool = 'neo4j'"


class StartProblem(SystemExit):
    """registry-api cannot start. Python prints the message on stderr and exits with code 1."""

    def __init__(self, message: str):
        super().__init__("registry-api cannot start: " + message)
        self.message = message


@dataclass(frozen=True)
class Prepared:
    policy: Policy
    keyset: KeySet


def read_keys(settings: Settings) -> KeySet:
    try:
        keyset = KeySet.load(settings.ifp_keys_dir, cell=settings.ifp_cell)
        keys.own_private_key("assertion", settings.ifp_keys_dir)
    except Exception as exc:  # KeyFileError and anything else a broken key folder gives
        log_event("keys_unusable", "error", exception=type(exc).__name__)
        detail = str(exc) if isinstance(exc, keys.KeyFileError) else "the key folder cannot be read."
        raise StartProblem(f"{detail} The keys are made by keys-init and mounted at {settings.ifp_keys_dir}.") from None
    return keyset


def slots_inside_the_cap(settings: Settings, policy: Policy) -> int:
    """The slots "inside the cap" (caps.slots_per_cell; api/registry-api.md 3, topology.md 9.2):
    the Ontop pool (REGISTRY_SLOT_COUNT, until branch 54) plus one Neo4j slot per standing build
    whose projection is switched (REGISTRY_ENGINE_<PROJECTION>=neo4j). The 2 extra Neo4j spares and
    the second slots of an agent at its switch's gate (engine both) are outside it."""
    switched = sum(1 for projection in policy.standing_projections if settings.engine_of(projection) == "neo4j")
    return settings.registry_slot_count + switched


def read_policy(settings: Settings, path: str | None = None) -> Policy:
    try:
        policy = load_policy(settings.ifp_cell, path) if path else load_policy(settings.ifp_cell)
    except PolicyDataProblem as problem:
        log_event("policy_data_unusable", "error")
        raise StartProblem(str(problem)) from None
    inside = slots_inside_the_cap(settings, policy)
    if policy.slots_per_cell is not None and policy.slots_per_cell != inside:
        raise StartProblem(
            f"REGISTRY_SLOT_COUNT is {settings.registry_slot_count} and {inside - settings.registry_slot_count} "
            f"standing builds are on Neo4j: {inside} slots inside the cap, but the policy data says "
            f"caps.slots_per_cell is {policy.slots_per_cell}. Inside the cap are the Ontop pool and the Neo4j "
            "slots of the switched agents (api/registry-api.md, section 3)."
        )
    if policy.is_empty():
        # The placeholder of the skeleton: the service runs, and knows no wall scope.
        log_event("policy_data_registers_nothing", "warning", wall_scopes=len(policy.scope_ids()),
                  projections=len(policy.projections))
    return policy


def migrate(settings: Settings, folder: str = MIGRATIONS_FOLDER) -> list[str]:
    try:
        return apply_migrations(
            host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
            user=OWNER_ROLE, password=settings.ifp_pw_registry_owner.get_secret_value(),
            folder=folder, lock_key=LOCK_KEY, schema=SCHEMA,
        )
    except MigrationError as problem:
        log_event("migrations_failed", "error")
        raise StartProblem(str(problem)) from None


def seed(settings: Settings) -> None:
    """Rows 1 to REGISTRY_SLOT_COUNT of reg.slot and the one row of reg.cell_state."""
    try:
        with psycopg.connect(
            host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
            user=APP_ROLE, password=settings.ifp_pw_registry_app.get_secret_value(),
            connect_timeout=5, application_name="registry-api-start",
        ) as connection:
            connection.execute(SEED_SLOTS, (clock.now(), settings.registry_slot_count))
            connection.execute(SEED_GRAPH_SLOTS, (clock.now(), settings.registry_graph_slot_count))
            connection.execute(SEED_CELL_STATE)
            highest = connection.execute(HIGHEST_SLOT).fetchone()[0]
            highest_graph = connection.execute(HIGHEST_GRAPH_SLOT).fetchone()[0]
    except psycopg.Error as exc:
        log_event("seed_failed", "error", exception=type(exc).__name__, sqlstate=getattr(exc, "sqlstate", None))
        raise StartProblem(
            f"the database {settings.db_name} on {settings.platform_db_host} could not be prepared as role "
            f"{APP_ROLE} (the slot rows and the cell state row)."
        ) from None
    if highest != settings.registry_slot_count:
        raise StartProblem(
            f"reg.slot holds slot {highest}, but REGISTRY_SLOT_COUNT is {settings.registry_slot_count}. "
            "The number of slots of a cell is not lowered on a database that was used with more; "
            "reset the platform database volume."
        )
    if highest_graph != settings.registry_graph_slot_count:
        raise StartProblem(
            f"reg.slot holds Neo4j slot {highest_graph}, but REGISTRY_GRAPH_SLOT_COUNT is "
            f"{settings.registry_graph_slot_count}. The Neo4j pool of a cell is not made smaller on a database "
            "that was used with more; reset the platform database volume."
        )


def prepare(settings: Settings) -> Prepared:
    keyset = read_keys(settings)
    policy = read_policy(settings)
    applied = migrate(settings)
    seed(settings)
    log_event("start_prepared", migrations_applied=len(applied), slots=settings.registry_slot_count,
              graph_slots=settings.registry_graph_slot_count,
              wall_scopes=len(policy.scope_ids()), projections=len(policy.projections))
    return Prepared(policy=policy, keyset=keyset)
