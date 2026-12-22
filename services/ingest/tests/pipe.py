"""Run the row pipeline of app.rows over lines in memory, the way app.store does it."""

from __future__ import annotations

import json

from app.rows import ChunkState, FilePipeline, Outcome
from conftest import NOW, MemoryStore

EU_WALLS = {"M-EU-001": "mandate", "M-EU-002": "mandate", "RL-EU-01": "restricted_list"}


def pipeline(files, columns, product: str, obj: str | None = None, *, plan=None, checks=None, wall_stage=True,
             walls=None, now=NOW) -> FilePipeline:
    plan = plan or files.plans[product]
    obj = obj or plan.object_order()[0]
    return FilePipeline(plan, obj, files.checks[product] if checks is None else checks, cell="eu", region="EU",
                        walls=EU_WALLS if walls is None else walls, batch_id="bat_" + "0" * 32, started=now, now=now,
                        columns=columns, class_of_table=files.class_of_table, wall_stage=wall_stage)


def run(pipe: FilePipeline, rows: list, store: MemoryStore | None = None) -> list[Outcome]:
    """Every line through the pipeline as one chunk; accepted writes go into the store."""
    store = store if store is not None else MemoryStore()
    lines = [(i + 1, (r if isinstance(r, str) else json.dumps(r)).encode()) for i, r in enumerate(rows)]
    firsts = [pipe.first_stages(n, raw) for n, raw in lines]
    drafts = [f for f in firsts if not isinstance(f, Outcome)]
    known, existing = FilePipeline.prefetch(store, drafts)
    state = ChunkState()
    outcomes = [f if isinstance(f, Outcome) else pipe.last_stages(f, known, existing, state) for f in firsts]
    for outcome in outcomes:
        if outcome.status == "accepted":
            for write in outcome.writes:
                store.add(write)
    return outcomes


def seeded(*tables) -> MemoryStore:
    """A store holding one row for each (table, id)."""
    store = MemoryStore()
    for table, entity in tables:
        store.rows.setdefault(table, []).append({"id": entity, "retracted": False})
    return store
