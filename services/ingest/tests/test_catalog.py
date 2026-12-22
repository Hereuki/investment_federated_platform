"""What ingestion sends to catalog-api (api/catalog-api.md 5.1-5.5; api/ingest.md A8, A10)."""

import uuid

import pytest

import catalog_demo
from app.catalog import BODY_FIELDS, lineage_event, registration_body, run_id


def test_every_body_equals_the_one_catalog_api_tests_with(files):
    """The body ingest-batch sends is the body services/catalog-api/tests/demo.py builds."""
    for pid, expected in catalog_demo.in_lineage_order("eu"):
        body = registration_body(files.plans[pid], files.products[pid], files.walls, "EU")
        assert body == expected, pid


def test_the_body_has_exactly_the_14_fields(files):
    assert len(BODY_FIELDS) == 14
    for pid, plan in files.plans.items():
        assert tuple(registration_body(plan, files.products[pid], files.walls, "EU")) == BODY_FIELDS


@pytest.mark.parametrize("pid, residency, walls", [
    ("internal.holdings", "EU", ["M-EU-001", "M-EU-002"]),
    ("internal.deal_events", "EU", ["RL-EU-01"]),
    ("internal.clients", "EU", ["M-EU-001", "M-EU-002"]),
    ("reference.issuers", "GLOBAL", []),
    ("market.ticks", "EU", ["M-EU-001", "M-EU-002", "RL-EU-01"]),
])
def test_residency_and_walls_of_a_registration(files, pid, residency, walls):
    body = registration_body(files.plans[pid], files.products[pid], files.walls, "EU")
    assert (body["residency"], body["walls"]) == (residency, walls)


def test_a_lineage_event(files):
    batch = "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f"
    assert run_id(batch) == "0c1d2e3f-4a5b-6c7d-8e9f-0a1b2c3d4e5f"
    uuid.UUID(run_id(batch))
    event = lineage_event("START", cell="eu", plan=files.plans["internal.holdings"], landing_file="holdings.jsonl",
                          batch_id=batch, event_time="2026-12-21T08:12:44Z")
    assert event["job"] == {"namespace": "ifp.eu", "name": "ingest.internal.holdings"}
    assert event["inputs"] == [{"namespace": "ifp.eu", "name": "landing:internal.holdings/holdings.jsonl"}]
    assert event["outputs"] == [{"namespace": "ifp.eu", "name": "product:internal.holdings"}]
    assert set(event) == {"eventType", "eventTime", "run", "job", "inputs", "outputs", "producer", "schemaURL"}


def test_a_derived_product_names_its_declared_inputs(files):
    """ING-16: the lineage event of a derived product carries its declared inputs."""
    event = lineage_event("COMPLETE", cell="eu", plan=files.plans["derived.factor_exposures"],
                          landing_file="exposures.jsonl", batch_id="bat_" + "a" * 32, event_time="2026-12-21T08:12:44Z")
    assert [d["name"] for d in event["inputs"]] == [
        "landing:derived.factor_exposures/exposures.jsonl", "product:internal.holdings", "product:internal.mandates",
        "product:market.factor_returns", "product:reference.security_master"]
