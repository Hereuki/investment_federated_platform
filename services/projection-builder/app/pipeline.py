"""Steps 1 (rest) to 5 of a build between the selection and the write, without any I/O
(api/projection-builder.md, 5). The worker and the database tests both run them, so a test
build is made exactly the way the service makes one.
"""

from __future__ import annotations

from dataclasses import dataclass

from ifp_common import clock
from ifp_common.logging import log_event

from app import analysis, manifest as manifest_module, store
from app.failures import BuildFailed


def sources(plan: dict, items: list[dict], time_mode: str) -> tuple[dict, list[str], list[str]]:
    """(stamps by product, products used, products left out). Every product of the plan must be
    registered (source_not_registered). A build for an earlier date uses only the products
    that state when each row became available; the others are left out and reported."""
    by_product = {item["data_product"]: item for item in items}
    if set(plan["sources"]) - set(by_product):
        raise BuildFailed("source_not_registered", "select")
    if time_mode == "fixed":
        used = [p for p in plan["sources"] if by_product[p].get("records_availability") is True]
    else:
        used = list(plan["sources"])
    return by_product, used, sorted(set(plan["sources"]) - set(used))


@dataclass
class Analysed:
    data: analysis.Data
    reached: dict
    derived: dict
    scored: list
    chunks: list


def analyse(plan: dict, selection: store.Selection, region: str, ids: dict | None = None) -> Analysed:
    """Edges with a missing end left out; step 2 (weight); step 3 (chains, derived edges,
    scores); the chunk texts of step 4 (vectors come after)."""
    data = selection.data
    left = analysis.drop_loose_edges(plan, data)
    log_event("selected", ids=ids, nodes=sum(len(v) for v in data.nodes.values()),
              edges=sum(len(v) for v in data.edges.values()), edges_left_out=left, series=len(data.series))
    analysis.weigh(plan, data)
    reached = analysis.reach(plan, data, region)
    derived = analysis.derived_edges(plan, data, reached, region)
    scored = analysis.scores(plan, data, region)
    chunks = analysis.chunks(plan, data, region)
    return Analysed(data=data, reached=reached, derived=derived, scored=scored, chunks=chunks)


def compose(*, ctx: store.Ctx, plan: dict, gen, row_cap: int, selection: store.Selection, analysed: Analysed,
            by_product: dict, used: list[str], left_out: list[str], items: list[dict], tests_mode: str,
            tests_planned: int, ids: dict | None = None) -> store.Contents:
    """Step 5: row cap, source stamps, synthetic and resident stamps, the manifest, the identity
    row. Raises BuildFailed("row_cap_exceeded")."""
    data = analysed.data
    stamps = manifest_module.stamp_rows([by_product[p] for p in used])
    counts = store.row_counts(plan, data, analysed.reached, analysed.derived, analysed.scored, analysed.chunks,
                              stamps)
    cap = min(int(plan["row_cap"]), int(row_cap))
    if store.capped(counts) > cap:
        log_event("row_cap_exceeded", "error", ids=ids, rows=store.capped(counts), cap=cap)
        raise BuildFailed("row_cap_exceeded", "publish")
    synthetic = manifest_module.synthetic_stamp(stamps)
    business = [row for table in data.nodes.values() for row in table.values()]
    business += [row for table in data.edges.values() for row in table.values()]
    business += data.series + analysed.chunks + [r for rows in analysed.derived.values() for r in rows]
    resident = manifest_module.resident_stamp(business)
    contract = gen.contract_of(ctx.projection)
    document = manifest_module.manifest(
        ctx=ctx, plan=plan, contract_version=gen.contracts.get(contract, {}).get("version", "1.0.0"),
        release=gen.release, stamps=stamps, used=used, left_out=left_out, items=items, counts=counts,
        synthetic=synthetic, resident=resident, outside=selection.items_outside_view, tests_mode=tests_mode,
        tests_planned=tests_planned, built_at=clock.now())
    sha = manifest_module.sha256_of(document)
    identity = {"build_id": ctx.build_id, "projection": ctx.projection, "wall_scope": ctx.wall_scope,
                "region": ctx.region, "as_of": ctx.as_of, "known_at": ctx.known_at, "cutoff": ctx.cutoff,
                "synthetic": synthetic, "resident": resident, "manifest_sha256": sha}
    return store.Contents(data=data, reach=analysed.reached, derived=analysed.derived, scores=analysed.scored,
                          chunks=analysed.chunks, stamps=stamps, identity=identity, manifest=document,
                          manifest_sha256=sha, items_outside_view=selection.items_outside_view)


def check_vectors(chunks: list[dict], vectors: list, ids: dict | None = None) -> None:
    """Attach vectors; one that does not have 384 numbers fails the build."""
    for chunk, vector in zip(chunks, vectors):
        if not isinstance(vector, list) or len(vector) != manifest_module.EMBEDDING_DIMENSIONS:
            log_event("embedding_dimension_mismatch", "error", ids=ids,
                      got=len(vector) if isinstance(vector, list) else None)
            raise BuildFailed("embedding_dimension_mismatch", "embed")
        chunk["embedding"] = vector
