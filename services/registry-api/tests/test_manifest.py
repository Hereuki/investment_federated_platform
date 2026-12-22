"""The manifest of a publish (api/registry-api.md, 5.11; contract test 10; REG-03).

The manifest is the report "the publish tests passed". check_manifest() must refuse every
manifest that is not that report for exactly this build.
"""

import copy
import datetime

import pytest

from ifp_common.errors import IfpError

from app.manifest import check_manifest, manifest_sha256

UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 21, 8, 41, 31, tzinfo=UTC)
BUILD_ID = "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e"


def build_row(**changes) -> dict:
    row = {
        "build_id": BUILD_ID, "projection": "risk", "wall_scope": "eu-m001", "walls": ["M-EU-001"], "region": "EU",
        "kind": "standing", "time_mode": "latest", "as_of": None, "known_at": None,
        "created_at": datetime.datetime(2026, 12, 21, 8, 40, 11, 250000, tzinfo=UTC), "manifest_sha256": None,
    }
    row.update(changes)
    return row


def manifest(**changes) -> dict:
    """The example of data-model.md, 3.4."""
    document = {
        "build_id": BUILD_ID, "projection": "risk", "wall_scope": "eu-m001", "walls": ["M-EU-001"], "region": "EU",
        "kind": "standing",
        "time_pair": {"mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z"},
        "data_cutoff": "2026-12-21T08:40:11Z",
        "spec_version": "1.0.0", "contract_version": "1.0.0", "ontology_version": "1.0.0",
        "mapping_version": "sha256:" + "a" * 64, "policy_version": "sha256:" + "b" * 64,
        "release": "sha256:" + "c" * 64,
        "embedding_model": "BAAI/bge-small-en-v1.5", "embedding_dimensions": 384,
        "sources": [{"data_product": "internal.holdings", "last_batch_id": "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f",
                     "synthetic": True, "records_availability": True}],
        "sources_left_out": [],
        "row_counts": {"n_holding": 80, "e_holds_instrument": 80, "chunk": 212},
        "synthetic": True, "resident": True, "items_outside_view": 117,
        "publish_tests": {"mode": "full", "passed": 14, "failed": 0},
        "built_at": "2026-12-21T08:40:58Z",
    }
    document.update(changes)
    return document


def check(document, row=None, sha=None, now=NOW, rollback=False, row_cap=50000):
    return check_manifest(document, sha if sha is not None else manifest_sha256(document), row or build_row(), now,
                          rollback=rollback, row_cap=row_cap)


def code_of(document, **kw) -> str:
    with pytest.raises(IfpError) as refused:
        check(document, **kw)
    assert refused.value.status == 422
    return refused.value.code


def test_the_manifest_of_the_contract_is_accepted_and_gives_the_row_its_values():
    facts = check(manifest())
    assert facts.as_of == datetime.date(2026, 12, 21)
    assert facts.known_at == facts.cutoff == datetime.datetime(2026, 12, 21, 8, 40, 11, tzinfo=UTC)
    assert facts.published_at == datetime.datetime(2026, 12, 21, 8, 40, 58, tzinfo=UTC)  # the manifest's built_at
    assert (facts.synthetic, facts.resident, facts.items_outside_view, facts.sources_left_out) == (True, True, 117, [])


def test_sources_left_out_is_taken_from_the_manifest():
    row = build_row(kind="requested", time_mode="fixed", as_of=datetime.date(2026, 6, 30),
                    known_at=datetime.datetime(2026, 7, 15, 23, 59, 59, tzinfo=UTC))
    document = manifest(kind="requested", sources_left_out=["internal.engagements"],
                        time_pair={"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"},
                        data_cutoff="2026-07-15T23:59:59Z", publish_tests={"mode": "structural", "passed": 5, "failed": 0})
    assert check(document, row=row).sources_left_out == ["internal.engagements"]


@pytest.mark.parametrize("field,value", [
    ("build_id", "b_" + "0" * 32),
    ("projection", "research"),
    ("wall_scope", "eu-m002"),          # contract test 10: another wall scope
    ("wall_scope", "eu-public"),
    ("walls", []),                       # a narrower wall set
    ("walls", ["M-EU-001", "M-EU-002"]),  # a wider one
    ("walls", ["M-EU-001", "M-EU-001"]),
    ("walls", ["M-EU-002"]),
    ("region", "US"),
    ("kind", "requested"),
])
def test_reg_03_a_manifest_of_another_build_scope_or_wall_set_is_a_mismatch(field, value):
    assert code_of(manifest(**{field: value})) == "manifest_mismatch"


def test_a_wrong_hash_is_a_mismatch():
    """Contract test 10."""
    assert code_of(manifest(), sha="0" * 64) == "manifest_mismatch"
    changed = manifest(items_outside_view=118)
    assert code_of(changed, sha=manifest_sha256(manifest())) == "manifest_mismatch"


@pytest.mark.parametrize("tests", [
    {"mode": "full", "passed": 13, "failed": 1},      # a test failed
    {"mode": "full", "passed": 0, "failed": 0},       # no test ran
    {"mode": "structural", "passed": 14, "failed": 0},  # not the tests a standing build needs
    {"mode": "none", "passed": 14, "failed": 0},
])
def test_reg_03_a_manifest_that_does_not_report_passed_tests_is_a_mismatch(tests):
    assert code_of(manifest(publish_tests=tests)) == "manifest_mismatch"


@pytest.mark.parametrize("built_at", [
    "2026-12-21T08:40:04Z",   # before the build was claimed (08:40:11)
    "2026-12-20T08:40:58Z",
    "2026-12-21T08:41:40Z",   # in the future (now is 08:41:31)
    "2027-01-01T00:00:00Z",
])
def test_tests_that_passed_before_the_claim_or_in_the_future_are_a_mismatch(built_at):
    assert code_of(manifest(built_at=built_at)) == "manifest_mismatch"


def test_a_cut_off_after_the_tests_passed_is_a_mismatch():
    assert code_of(manifest(data_cutoff="2026-12-21T08:41:20Z")) == "manifest_mismatch"


def test_a_requested_build_is_published_for_exactly_the_time_pair_asked_for():
    row = build_row(kind="requested", time_mode="fixed", as_of=datetime.date(2026, 6, 30),
                    known_at=datetime.datetime(2026, 7, 15, 23, 59, 59, tzinfo=UTC))
    tests = {"mode": "structural", "passed": 5, "failed": 0}
    good = manifest(kind="requested", publish_tests=tests, data_cutoff="2026-07-15T23:59:59Z",
                    time_pair={"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"})
    check(good, row=row)
    for pair in ({"mode": "fixed", "as_of": "2026-06-29", "known_at": "2026-07-15T23:59:59Z"},
                 {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:58Z"},
                 {"mode": "latest", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}):
        assert code_of(manifest(kind="requested", publish_tests=tests, data_cutoff="2026-07-15T23:59:59Z",
                                time_pair=pair), row=row) == "manifest_mismatch"


def test_a_rollback_needs_the_manifest_the_build_had():
    document = manifest()
    row = build_row(manifest_sha256=manifest_sha256(document))
    check(document, row=row, rollback=True)
    other = manifest(items_outside_view=1)
    assert code_of(other, row=row, rollback=True) == "manifest_mismatch"


def _without(name):
    document = manifest()
    del document[name]
    return document


@pytest.mark.parametrize("document", [
    _without("build_id"), _without("walls"), _without("time_pair"), _without("data_cutoff"),
    _without("built_at"), _without("synthetic"), _without("resident"), _without("items_outside_view"),
    _without("sources_left_out"), _without("publish_tests"),
    manifest(walls="M-EU-001"),
    manifest(walls=[1]),
    manifest(time_pair={"mode": "latest"}),
    manifest(time_pair={"mode": "latest", "as_of": "21.12.2026", "known_at": "2026-12-21T08:40:11Z"}),
    manifest(time_pair={"mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21 08:40:11"}),
    manifest(built_at="2026-12-21T08:40:58+00:00"),
    manifest(synthetic="true"),
    manifest(resident=1),
    manifest(items_outside_view=-1),
    manifest(items_outside_view="117"),
    manifest(items_outside_view=True),
    manifest(sources_left_out="internal.engagements"),
    manifest(sources_left_out=["a product with spaces"]),
    manifest(publish_tests={"mode": "full", "passed": 14}),
    manifest(publish_tests={"mode": "full", "passed": "14", "failed": 0}),
    manifest(publish_tests="passed"),
    manifest(quality=0.9),   # a floating-point number has no canonical form
    [],
    "manifest",
    None,
])
def test_a_document_that_is_not_a_manifest_is_validation_failed(document):
    with pytest.raises(IfpError) as refused:
        check_manifest(document, "0" * 64, build_row(), NOW)
    assert (refused.value.status, refused.value.code) == (422, "validation_failed")


@pytest.mark.parametrize("sha", ["", "abc", "0" * 63, "0" * 65, "G" * 64, "sha256:" + "0" * 64, None, 5])
def test_a_hash_that_is_not_64_hex_is_validation_failed(sha):
    with pytest.raises(IfpError) as refused:
        check_manifest(manifest(), sha, build_row(), NOW)
    assert (refused.value.status, refused.value.code) == (422, "validation_failed")


def test_the_hash_is_over_the_canonical_form_so_key_order_does_not_matter():
    document = manifest()
    shuffled = dict(reversed(list(copy.deepcopy(document).items())))
    assert manifest_sha256(shuffled) == manifest_sha256(document)
    check(shuffled, sha=manifest_sha256(document))


# ------------------------------------------------------------------ REG-07: the row cap


def test_reg_07_a_manifest_at_the_row_cap_is_accepted_and_one_row_more_is_refused_with_the_cap_named():
    at_the_cap = manifest(row_counts={"n_holding": 20000, "e_holds_instrument": 20000, "chunk": 10000})
    assert check(at_the_cap).items_outside_view == 117
    above = manifest(row_counts={"n_holding": 20000, "e_holds_instrument": 20000, "chunk": 10001})
    with pytest.raises(IfpError) as refused:
        check(above)
    assert (refused.value.status, refused.value.code) == (422, "row_cap_exceeded")
    assert "caps.build_row_cap" in refused.value.message
    # the cap is the one given (the policy data), not a number of this module
    assert check(above, row_cap=50001).items_outside_view == 117
    assert code_of(manifest(), row_cap=371) == "row_cap_exceeded"   # 80 + 80 + 212 rows
    assert check(manifest(), row_cap=372).items_outside_view == 117


def test_reg_07_the_rows_that_count_are_those_of_the_capped_tables():
    """data-model.md, 3.3: all n_, e_, d_, reach_, chunk and tick_slice tables."""
    counted = manifest(row_counts={"n_a": 10000, "e_b": 10000, "d_c": 10000, "reach_d": 10000, "chunk": 5000,
                                   "tick_slice": 5001})
    assert code_of(counted) == "row_cap_exceeded"
    not_counted = manifest(row_counts={"n_a": 50000, "score": 90000, "source_stamp": 12, "build_identity": 1})
    assert check(not_counted).items_outside_view == 117


@pytest.mark.parametrize("row_counts", [..., None, [], "372", {"n_holding": "80"}, {"n_holding": -1},
                                        {"n_holding": True}, {"score": "many"}, {"": 1}])
def test_reg_07_a_manifest_that_does_not_count_its_rows_is_validation_failed(row_counts):
    document = manifest()
    if row_counts is ...:
        del document["row_counts"]
    else:
        document["row_counts"] = row_counts
    assert code_of(document) == "validation_failed"


def test_reg_07_only_the_manifest_of_this_build_with_passed_tests_is_measured():
    """A manifest above the cap that is also not this build's report is a mismatch: the row
    cap is named only for a build that would otherwise go live."""
    huge = {"n_holding": 9_100_000}
    assert code_of(manifest(row_counts=huge, wall_scope="eu-m002")) == "manifest_mismatch"
    assert code_of(manifest(row_counts=huge, publish_tests={"mode": "full", "passed": 13, "failed": 1})) == \
        "manifest_mismatch"
    assert code_of(manifest(row_counts=huge)) == "row_cap_exceeded"
