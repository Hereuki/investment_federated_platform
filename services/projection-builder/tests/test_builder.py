"""Unit cases of projection-builder at demo depth (see TESTPLAN.md)."""

import datetime
import decimal
import json

import httpx
import pytest

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'RECORD_DB_HOST', 'IFP_PW_BUILDER_READER', 'SERVING_DB_HOST',
            'IFP_PW_BUILDER', 'IFP_PW_BUILD_VERIFIER', 'REGISTRY_URL', 'SESSION_URL', 'OPA_URL', 'CATALOG_URL',
            'AUDIT_URL', 'EMBEDDING_URL', 'SLOT_URL_TEMPLATE']


def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "projection-builder", "cell": "eu"}


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_the_image_holds_the_risk_plan_templates_and_test_questions():
    from app import generated

    gen = generated.load("/app/generated", "/app/agents")
    assert "risk" in gen.plans and "factor_exposure_changes" in gen.templates["risk"]
    assert gen.agent_of_projection("risk") == "risk"
    assert any(q["id"] == "risk-slice" for q in gen.questions["risk"])
    assert gen.mapping_versions["risk"].startswith("sha256:")


def test_the_slice_template_is_filled_with_typed_values():
    from app import generated
    from app.questions import fill

    template = generated.load("/app/generated", "/app/agents").templates["risk"]["factor_exposure_changes"]
    platform = {"_build_id": "b_" + "1" * 32, "_projection": "risk", "_wall_scope": "eu-m001", "_region": "EU"}
    text = fill(template, {"portfolio": "PRT-EU-M001"}, platform)
    assert "<https://ifp.example/id/portfolio/PRT-EU-M001>" in text and '"b_' + "1" * 32 + '"' in text
    assert "{{" not in text
    with pytest.raises(ValueError):
        fill(template, {"portfolio": 'x> . ?s ?p ?o . <y'}, platform)


def _rows(*facts):
    base = "https://ifp.example/id/"
    return [{"factor": {"type": "uri", "value": base + "risk_factor/" + f}, "weekly_change": {"type": "literal", "value": c},
             "exposure_value": {"type": "literal", "value": "0.1"}, "previous_value": {"type": "literal", "value": "0.1"},
             "portfolio": {"type": "uri", "value": base + "portfolio/PRT-EU-M001"},
             "factor_name": {"type": "literal", "value": f}} for f, c in facts]


def test_matches_compares_ids_decimals_counts_and_markers():
    from app import generated
    from app.questions import matches

    template = generated.load("/app/generated", "/app/agents").templates["risk"]["factor_exposure_changes"]
    entry = {"id": "t", "expect": {"facts": [{"values": {"factor": "FAC-MOMENTUM", "weekly_change": "-0.12"}}],
                                   "fact_count": 1, "must_not_contain": ["WALLMARK-MEU002-"]}}
    assert matches(entry, _rows(("FAC-MOMENTUM", "-0.120")), template, "{}") == []
    assert matches(entry, _rows(("FAC-MOMENTUM", "-0.13")), template, "{}") == ["fact 1: no row"]
    assert matches(entry, _rows(("FAC-MOMENTUM", "-0.12"), ("FAC-SIZE", "0.08")), template, "{}") == ["fact_count"]
    assert matches(entry, _rows(("FAC-MOMENTUM", "-0.12")), template, "WALLMARK-MEU002-X") == ["must_not_contain 1"]


def test_fixed_writes_decimals_half_up_without_minus_zero():
    from app.questions import fixed

    assert fixed("4.50", 1) == "4.5" and fixed("0.125", 2) == "0.13" and fixed("-0.125", 2) == "-0.13"
    assert fixed("-0.001", 2) == "0.00"
    with pytest.raises(TypeError):
        fixed(0.1, 2)


def _small_plan():
    return {
        "nodes": [{"build_table": "n_holding", "columns": [{"name": "weight_pct", "scale": 1, "type": "numeric"}]},
                  {"build_table": "n_portfolio", "columns": [{"name": "name", "type": "text"}]},
                  {"build_table": "n_instrument", "columns": [{"name": "name", "type": "text"}]},
                  {"build_table": "n_issuer", "columns": [{"name": "name", "type": "text"}]}],
        "edges": [{"build_table": "e_held_in", "from": "n_holding", "to": "n_portfolio",
                   "weight": {"kind": "constant", "value": "1.0"}},
                  {"build_table": "e_holds_instrument", "from": "n_holding", "to": "n_instrument",
                   "weight": {"kind": "attribute", "table": "n_holding", "column": "weight_pct", "scale": "0.01"}},
                  {"build_table": "e_issued_by", "from": "n_instrument", "to": "n_issuer",
                   "weight": {"kind": "constant", "value": "1.0"}}],
        "chunks": [{"profile": "holding_summary", "subject": "n_holding",
                    "text": "{heldIn.name} holds {holdsInstrument.name}: weight {weightPct} percent.",
                    "refs": [[{"edge": "e_holds_instrument", "reverse": False}, {"edge": "e_issued_by", "reverse": False}]]}],
    }


def _tags(**row):
    return dict(row, walls=["M-EU-001"], residency="EU", source="internal.holdings",
                valid_from=datetime.date(2026, 12, 18), known_at=None, valid_to=None)


def _small_data():
    return {"nodes": {
        "n_holding": {"H1": _tags(id="H1", weight_pct=decimal.Decimal("4.50"))},
        "n_portfolio": {"P1": _tags(id="P1", name="Mandate Alpha Portfolio")},
        "n_instrument": {"I1": _tags(id="I1", name="Cobalt shares"), "I2": _tags(id="I2", name="Delta notes")},
        "n_issuer": {"S1": _tags(id="S1", name="Cobalt"), "S2": _tags(id="S2", name="Delta Holdings")}},
        "edges": {"e_held_in": [_tags(src_id="H1", dst_id="P1")],
                  "e_holds_instrument": [_tags(src_id="H1", dst_id="I2"), _tags(src_id="H1", dst_id="I1")],
                  "e_issued_by": [_tags(src_id="I1", dst_id="S1")]}}


def test_weights_follow_the_plan():
    from app.build import weigh

    data = _small_data()
    weigh(_small_plan(), data)
    assert data["edges"]["e_held_in"][0]["weight"] == 1.0
    assert data["edges"]["e_holds_instrument"][0]["weight"] == pytest.approx(0.045)


def test_chunk_text_ids_and_references():
    from app.build import chunks

    [chunk] = chunks(_small_plan(), _small_data())
    assert chunk["chunk_id"] == "holding_summary:holding/H1"
    # two targets in id order joined by ", "; a decimal of scale 1 written as 4.5
    assert chunk["text"] == "Mandate Alpha Portfolio holds Cobalt shares, Delta notes: weight 4.5 percent."
    # subject, every step of the refs path, and a node whose whole name stands in the text
    # ("Cobalt" as a whole word); "Delta Holdings" does not stand in the text
    assert chunk["refs"] == ["holding/H1", "instrument/I1", "instrument/I2", "issuer/S1", "portfolio/P1"]


_REAL_CLIENT = httpx.Client


class _Settings:
    embedding_url = "http://embedding"
    builder_embed_batch = 2


def _patch_embedding(monkeypatch, handler):
    from app import build

    real = _REAL_CLIENT
    calls = []

    def counted(request):
        calls.append(request)
        return handler(request)

    monkeypatch.setattr(build.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(counted), **kw))
    return calls


def test_embedding_in_batches_with_384_numbers(monkeypatch):
    from app.build import Job, embed

    calls = _patch_embedding(monkeypatch, lambda r: httpx.Response(200, json=[[0.0] * 384] * len(json.loads(r.content)["inputs"])))
    vectors = embed(_Settings(), Job.__new__(Job), ["a", "b", "c"])
    assert len(vectors) == 3 and len(calls) == 2
    assert json.loads(calls[0].content) == {"inputs": ["a", "b"], "normalize": True, "truncate": True}


def test_a_caller_error_of_the_embedding_server_fails_at_once(monkeypatch):
    from app.build import BuildFailed, Job, embed

    job = Job.__new__(Job)
    job.build_id = "b_" + "1" * 32
    calls = _patch_embedding(monkeypatch, lambda r: httpx.Response(422, text="no"))
    with pytest.raises(BuildFailed) as failed:
        embed(_Settings(), job, ["a"])
    assert failed.value.code == "dependency_unavailable" and len(calls) == 1


def test_a_server_failure_is_tried_again_and_a_wrong_length_fails(monkeypatch):
    from app.build import BuildFailed, DependencyDown, Job, embed

    _patch_embedding(monkeypatch, lambda r: httpx.Response(503))
    with pytest.raises(DependencyDown):
        embed(_Settings(), Job.__new__(Job), ["a"])
    _patch_embedding(monkeypatch, lambda r: httpx.Response(200, json=[[0.0] * 383]))
    with pytest.raises(BuildFailed) as failed:
        embed(_Settings(), Job.__new__(Job), ["a"])
    assert failed.value.code == "embedding_dimension_mismatch"
