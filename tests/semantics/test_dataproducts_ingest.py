"""Data products: the generated rows against the rules ingestion will enforce.

No ingestion service exists yet (branch 12). These checks put the generated
packs through the row pipeline of docs/contracts/api/ingest.md, A9, in plain
Python (dplib.simulate_ingest): wall tag, residency tag, shape, time, entity
resolution, duplicate. The shape stage uses the shapes of the ontology.

What this shows: every generated row would be accepted, except the five
planted rows, and each of those fails at the stage its reason names.
"""

import datetime
import re

import pytest

import dplib
import semlib
from dplib import CELLS

semlib.require_folder("data-products")
semlib.require_folder("ontology")

WORLD = dplib.world()
PRODUCTS = dplib.products()
DEMO_DATE = WORLD["demo_date"]
LAST_KNOWN_AT = WORLD["last_known_at"]

NEEDS_INGEST = (
    "runs in the ingestion L2 (sh services/ingest/checks/l2.sh: test_main.py, the packs loaded and exactly the five "
    "planted rows refused); not in this checker (relabelled in branch 37)"
)


@pytest.mark.skip(reason=NEEDS_INGEST)
def test_dpr15_the_ingestion_image_accepts_the_packs():
    """DPR-15: every product is accepted except the planted bad rows, refused with their reasons."""


def expected_rejects(cell):
    return sorted(
        (case["product"], case["object"], dplib.region_text(case["id"], cell), case["reason"]) for case in WORLD["rejects"]
    )


def found_rejects(result):
    out = []
    for ident, name, _, row, reason, _ in result["rejected"]:
        key = dplib.primary_key(ident, name)[0]
        out.append((ident, name, row[key], reason))
    return sorted(out)


def accepted_entities(cell):
    """(class, id) -> the products that write it, from the accepted rows."""
    out = {}
    for ident, name, _, row, _, _ in dplib.simulate_ingest(cell)["accepted"]:
        for entity in PRODUCTS[ident]["mapping"]["objects"][name]["entities"]:
            out.setdefault((entity["class"][4:], dplib.fill(entity["id"], row)), set()).add(ident)
    return out


# --- The five planted rows, and nothing else, are rejected ---------------------------------------


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p4_exactly_the_five_planted_rows_are_rejected_each_for_its_reason(cell):
    result = dplib.simulate_ingest(cell)
    assert found_rejects(result) == expected_rejects(cell)
    counts = {}
    for ident, _, _, _, _, _ in result["rejected"]:
        counts[ident] = counts.get(ident, 0) + 1
    assert counts == WORLD["rows_rejected"]
    assert sorted(reason for _, _, _, _, reason, _ in result["rejected"]) == sorted(
        ["missing_wall_tag", "unknown_wall", "wrong_residency", "shape_violation", "unresolved_entity"]
    )
    assert result["duplicates"] == [], "no row is written twice"
    lines = sum(1 for scope in ("global", cell) for _ in dplib.all_rows(scope))
    assert len(result["accepted"]) == lines - 5


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p4_the_shape_violation_is_the_negative_weight(cell):
    """The shape of ifp:Holding allows a weight from 0 to 100. Nothing else in the packs breaks a shape."""
    result = dplib.simulate_ingest(cell)
    shape = [(row["holding_id"], row["weight_pct"], detail) for _, _, _, row, reason, detail in result["rejected"] if reason == "shape_violation"]
    assert len(shape) == 1
    holding, weight, detail = shape[0]
    assert (holding, weight) == (f"HLD-PRT-{CELLS[cell]}-M001-INS-GL-0053", "-3.0")
    assert detail == "ifp:weightPct sh:MinInclusiveConstraintComponent"


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p4_the_unresolved_row_names_an_instrument_no_product_makes(cell):
    result = dplib.simulate_ingest(cell)
    details = [detail for _, _, _, _, reason, detail in result["rejected"] if reason == "unresolved_entity"]
    assert details == ["ifp:Instrument INS-GL-9999"]
    assert ("Instrument", "INS-GL-9999") not in accepted_entities(cell)
    assert ("Portfolio", f"PRT-{CELLS[cell]}-M002") in accepted_entities(cell), "the other end of that row exists"


REPAIRS = {
    "missing_wall_tag": {"mandate_id": "M-<R>-001"},
    "wrong_residency": {"domicile_region": "<R>"},
    "shape_violation": {"weight_pct": "3.0"},
    "unresolved_entity": {"instrument_id": "INS-GL-0052", "holding_id": "HLD-PRT-<R>-M002-INS-GL-0052"},
}


@pytest.mark.parametrize("reason", sorted(REPAIRS))
def test_p4_a_planted_row_has_only_the_fault_its_reason_names(reason):
    """Mend the one fault and the row is accepted: it was rejected for that reason and no other.

    The row with the unknown wall is not in this list. Its portfolio
    (PRT-<R>-M999) does not exist either. That cannot be avoided: the id of
    the holding is planted, and it names that portfolio. The wall stage comes
    first, so its reason is unknown_wall all the same.
    """
    cell = "eu"
    base = dplib.simulate_ingest(cell)
    target = [(ident, name, number) for ident, name, number, _, found, _ in base["rejected"] if found == reason]
    assert len(target) == 1
    values = tuple((key, dplib.region_text(value, cell)) for key, value in REPAIRS[reason].items())
    mended = dplib.simulate_ingest(cell, repair=(*target[0], values))
    assert len(mended["rejected"]) == 4
    assert reason not in [found for _, _, _, _, found, _ in mended["rejected"]]
    assert target[0] in [(ident, name, number) for ident, name, number, _, _, _ in mended["accepted"]]


def test_p4_the_row_with_the_unknown_wall_fails_at_the_wall_stage():
    for cell in sorted(CELLS):
        row = [row for _, _, _, row, reason, _ in dplib.simulate_ingest(cell)["rejected"] if reason == "unknown_wall"][0]
        assert row["mandate_id"] not in WORLD["walls"][cell]
        assert dplib.tags("internal.holdings", row, cell)[0] == "unknown_wall"
        # A wall of the wrong kind is unknown too: a restricted list is not a mandate.
        wrong_kind = {**row, "mandate_id": f"RL-{CELLS[cell]}-01"}
        assert dplib.tags("internal.holdings", wrong_kind, cell)[0] == "unknown_wall"
        # A wall of the other cell is not registered here.
        other = "US" if CELLS[cell] == "EU" else "EU"
        assert dplib.tags("internal.holdings", {**row, "mandate_id": f"M-{other}-001"}, cell)[0] == "unknown_wall"


# --- Load order (ingest.md, case 22) ----------------------------------------------------------------


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_a_load_order_exists(cell):
    """Every product can be loaded after the products it needs: both ends of its links, and its lineage inputs."""
    order = dplib.load_order(cell)
    assert sorted(order) == dplib.batch_ids()
    for later, earlier in (
        ("internal.holdings", "reference.security_master"),
        ("internal.holdings", "internal.mandates"),
        ("reference.security_master", "reference.issuers"),
        ("internal.mandates", "internal.clients"),
        ("derived.factor_exposures", "internal.mandates"),
        ("derived.factor_exposures", "reference.risk_factors"),
        ("market.eod_prices", "reference.security_master"),
        # The from end of a link counts as well.
        ("alternative.macro_linkages", "reference.issuers"),
        ("alternative.supply_chain", "reference.issuers"),
        ("reference.officers", "reference.issuers"),
        ("reference.sector_classification", "reference.issuers"),
        ("internal.mandates", "reference.sector_classification"),
        ("internal.engagements", "reference.issuers"),
        # A lineage input that no link points at.
        ("derived.factor_exposures", "internal.holdings"),
        ("derived.factor_exposures", "market.factor_returns"),
    ):
        assert order.index(earlier) < order.index(later), f"{later} must come after {earlier}"


def test_no_global_product_points_at_an_entity_of_a_cell():
    """The global pack is loaded on its own in both cells."""
    order = dplib.load_order("eu")
    cell_products = {ident for ident in order if dplib.scopes_of(ident) != ("global",)}
    made_by_cell = {key for key, makers in accepted_entities("eu").items() if makers & cell_products}
    for ident, name, _, row, _, _ in dplib.simulate_ingest("eu")["accepted"]:
        if ident in cell_products:
            continue
        item = PRODUCTS[ident]["mapping"]["objects"][name]
        for relation in item["relations"]:
            for end in ("from", "to"):
                assert (relation[end]["class"][4:], dplib.fill(relation[end]["id"], row)) not in made_by_cell


# --- Wall and residency tags on every row -------------------------------------------------------------


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_every_accepted_row_carries_the_tags_its_rule_gives(cell):
    region = CELLS[cell]
    registered = WORLD["walls"][cell]
    behind_wall = {wall: 0 for wall in registered}
    for ident, _, _, row, behind, residency in dplib.simulate_ingest(cell)["accepted"]:
        product = PRODUCTS[ident]["product"]
        if product["residency"]["kind"] == "global":
            assert residency == "GLOBAL"
            assert behind == (), f"{ident}: a global row sits behind no wall"
        else:
            assert residency == region, f"{ident}: {row}"
        if product["walls"]["kind"] == "none":
            assert behind == ()
        else:
            assert len(behind) == 1 and registered[behind[0]] == product["walls"]["wall_key"]
            assert behind[0] == row[product["walls"]["column"]]
            behind_wall[behind[0]] += 1
    assert all(count > 0 for count in behind_wall.values()), behind_wall
    # 20 holdings, 16 exposure lines (8 exposures in two versions), 1 client, 1 contact, 1 mandate,
    # 2 restrictions and 1 excluded sector per mandate.
    assert behind_wall == {f"M-{region}-001": 42, f"M-{region}-002": 42, f"RL-{region}-01": 2}


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_walled_rows_agree_on_their_wall(cell):
    """A portfolio, its holdings and its exposures sit behind the same mandate's wall."""
    wall_of = {}
    for row in dplib.rows(cell, "internal.mandates", "mandates"):
        wall_of[row["portfolio_id"]] = row["mandate_id"]
        wall_of[row["mandate_entity_id"]] = row["mandate_id"]
        wall_of[row["client_id"]] = row["mandate_id"]
    for ident, name, _, row, behind, _ in dplib.simulate_ingest(cell)["accepted"]:
        if not behind or ident == "internal.deal_events":
            continue
        for key in ("portfolio_id", "mandate_entity_id", "client_id"):
            if key in row:
                assert wall_of[row[key]] == behind[0], f"{ident}/{name}: {row}"


# --- Counts, identifiers, dates -------------------------------------------------------------------------


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_dpr07_entity_counts_are_the_counts_of_the_demo_world(cell):
    """The "Feeds" column: how many entities of each class a product writes."""
    entities = accepted_entities(cell)
    for ident, expected in WORLD["products"].items():
        for name, count in expected.get("feeds", {}).items():
            found = [key for key, makers in entities.items() if key[0] == name and ident in makers]
            assert len(found) == count, f"{ident}: {len(found)} entities of {name}"
    links = {}
    series = {}
    for ident, name, _, row, _, _ in dplib.simulate_ingest(cell)["accepted"]:
        item = PRODUCTS[ident]["mapping"]["objects"][name]
        for relation in item["relations"]:
            links[(ident, relation["relation"][4:])] = links.get((ident, relation["relation"][4:]), 0) + 1
        for entry in item["series"]:
            series.setdefault(ident, {}).setdefault(dplib.fill(entry["series_id"], row), []).append(row[entry["ts"]])
    for ident, expected in WORLD["products"].items():
        for relation, count in expected.get("links", {}).items():
            assert links[(ident, relation)] == count, f"{ident}: {relation}"
        if "series" in expected:
            assert len(series[ident]) == expected["series"]["series"], ident
            for points in series[ident].values():
                assert len(points) == len(set(points)) == expected["series"]["points_each"], ident
    assert links[("reference.officers", "holdsRoleAt")] == 90
    assert links[("reference.sector_classification", "classifiedAs")] == 65
    assert links[("reference.sector_classification", "partOfSector")] == 36
    assert links[("internal.engagements", "partOfTopic")] == 9
    assert links[("derived.factor_exposures", "exposureOf")] == 32


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_every_identifier_has_the_form_of_the_demo_world(cell):
    for (name, ident), makers in accepted_entities(cell).items():
        assert re.fullmatch(WORLD["id_patterns"][name], ident), f"{name} {ident}"
        assert re.fullmatch(semlib.ENTITY_ID_RE, ident)
        assert len(makers) == 1, f"{name} {ident} is written by {sorted(makers)}"
    for ident, name, _, row, _, _ in dplib.simulate_ingest(cell)["accepted"]:
        for entry in PRODUCTS[ident]["mapping"]["objects"][name]["series"]:
            assert re.fullmatch(WORLD["series_patterns"][entry["kind"]], dplib.fill(entry["series_id"], row))


def test_shares_and_bonds_are_numbered_as_the_contract_says():
    """0001-0060 = the ordinary shares of the issuer with the same number; 0101-0130 = bonds."""
    rows = dplib.rows("global", "reference.security_master", "instruments")
    shares = [row for row in rows if row["instrument_type"] == "equity"]
    bonds = [row for row in rows if row["instrument_type"] == "bond"]
    assert [row["instrument_id"] for row in shares] == [f"INS-GL-{number:04d}" for number in range(1, 61)]
    assert [row["instrument_id"] for row in bonds] == [f"INS-GL-{number:04d}" for number in range(101, 131)]
    assert len(shares) + len(bonds) == len(rows) == 90
    for row in shares:
        assert row["issuer_id"] == row["instrument_id"].replace("INS", "ISS")
    names = {row["issuer_id"]: row["name"] for row in dplib.rows("global", "reference.issuers", "issuers")}
    for row in rows:
        assert row["name"].startswith(names[row["issuer_id"]]), "an instrument is named after its issuer"


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_no_row_is_dated_after_the_demo_date_except_the_planted_quality_case(cell):
    """Otherwise a standing build of the demo date would miss it, or ingestion on the demo date would refuse it."""
    future = []
    for ident, name, _, row, _, _ in dplib.simulate_ingest(cell)["accepted"]:
        time = PRODUCTS[ident]["mapping"]["objects"][name]["time"]
        if str(row[time["valid_from"]])[:10] > DEMO_DATE:
            future.append(row.get("assessment_id"))
        if time["known_at"]:
            assert row[time["known_at"]] <= LAST_KNOWN_AT, f"{ident}/{name}: {row}"
            assert row[time["known_at"]][:10] >= row[time["valid_from"]][:10] or ident == "alternative.esg_scores", (
                f"{ident}/{name}: known before it became true: {row}"
            )
    assert sorted(future) == WORLD["quality_case"]["assessments"]


@pytest.mark.parametrize("scope", dplib.SCOPES)
def test_no_moment_is_later_than_the_last_known_at(scope):
    """demo-world.md, section 1: "no known_at is later than 2026-12-18T18:00:00Z".

    Every line of every landing file is read, the planted bad rows too, and
    every column that holds a moment, whether the mapping names it known_at or not.
    """
    assert LAST_KNOWN_AT == f"{DEMO_DATE}T18:00:00Z"
    moments = 0
    for ident, name, number, row in dplib.all_rows(scope):
        for prop in dplib.objects(ident)[name]["properties"]:
            value = row.get(prop["name"])
            if prop["logicalType"] == "timestamp" and value is not None:
                assert dplib.STAMP_RE.match(value), f"{ident}/{name}, line {number}: {value!r}"
                assert value <= LAST_KNOWN_AT, f"{ident}/{name}, line {number}: {prop['name']} = {value}"
                moments += 1
    assert moments > 0
    known_at_columns = {
        (ident, name, item["time"]["known_at"])
        for ident in dplib.batch_ids()
        for name, item in PRODUCTS[ident]["mapping"]["objects"].items()
        if item["time"]["known_at"]
    }
    for ident, name, column_name in known_at_columns:
        assert dplib.column(ident, name, column_name)["logicalType"] == "timestamp", "so the loop above reads it"


@pytest.mark.parametrize("scope", dplib.SCOPES)
def test_what_people_did_is_dated_on_a_weekday(scope):
    """A report, a publication, an assessment or a meeting is not dated on a Saturday or a Sunday.

    Not asked by the contract. The end of a period (the last day of a month)
    and the day a fact starts to hold may be any calendar day.
    """
    days_of_action = {("alternative.esg_scores", "assessed_on"), ("internal.engagements", "engagement_date")}
    checked = 0
    for ident, name, number, row in dplib.all_rows(scope):
        for prop in dplib.objects(ident)[name]["properties"]:
            value = row.get(prop["name"])
            if value is None:
                continue
            if prop["logicalType"] == "timestamp" or (ident, prop["name"]) in days_of_action:
                day = datetime.date.fromisoformat(value[:10])
                assert day.weekday() < 5, f"{ident}/{name}, line {number}: {prop['name']} = {value} is a {day:%A}"
                checked += 1
    assert checked > 0


def link_ends(cell, repair=None):
    """Every end of every accepted link row, and the ends that no product of the packs writes.

    Returns (ends, hanging): ends holds (product, object, "from" or "to");
    hanging holds (product, object, line, end, class, id).
    """
    result = dplib.simulate_ingest(cell, repair=repair)
    entities = set()
    for ident, name, _, row, _, _ in result["accepted"]:
        for entity in PRODUCTS[ident]["mapping"]["objects"][name]["entities"]:
            entities.add((entity["class"][4:], dplib.fill(entity["id"], row)))
    ends = []
    hanging = []
    for ident, name, number, row, _, _ in result["accepted"]:
        for relation in PRODUCTS[ident]["mapping"]["objects"][name]["relations"]:
            for end in ("from", "to"):
                key = (relation[end]["class"][4:], dplib.fill(relation[end]["id"], row))
                ends.append((ident, name, end))
                if key not in entities:
                    hanging.append((ident, name, number, end, *key))
    return ends, hanging


# The schema objects that write links and no entity. Nothing else looks at their near end.
LINK_ONLY = sorted(
    (ident, name)
    for ident in dplib.batch_ids()
    for name, item in PRODUCTS[ident]["mapping"]["objects"].items()
    if item["relations"] and not item["entities"]
)


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_both_ends_of_every_link_are_entities_of_the_packs(cell):
    """A link row names two entities. Both must be written by some product of the global pack or of this cell's pack.

    The mapping marks every end the row does not write itself with resolve:
    must_exist (generated-layout.md, 3.3), so ingestion looks up both ends.
    This check looks at the accepted rows a second time, without the mapping's
    marks: no link hangs in the air. The five planted bad rows are not among
    the accepted rows.
    """
    ends, hanging = link_ends(cell)
    assert hanging == []
    assert len(ends) > 1000
    assert sorted(LINK_ONLY) == sorted(
        [
            ("alternative.macro_linkages", "sensitivities"),
            ("alternative.supply_chain", "supplier_links"),
            ("alternative.supply_chain", "peer_links"),
            ("reference.officers", "roles"),
            ("reference.sector_classification", "issuer_sectors"),
            ("reference.sector_classification", "sector_hierarchy"),
            ("internal.mandates", "restriction_sectors"),
            ("internal.engagements", "esg_topic_hierarchy"),
        ]
    )
    for ident, name in LINK_ONLY:
        assert {end for found, obj, end in ends if (found, obj) == (ident, name)} == {"from", "to"}


@pytest.mark.parametrize(("ident", "name"), LINK_ONLY, ids=[f"{ident}/{name}" for ident, name in LINK_ONLY])
def test_a_link_from_an_entity_nobody_writes_is_rejected(ident, name):
    """resolve: must_exist stands on the from end too: the row pipeline rejects such a row as unresolved_entity."""
    relation = PRODUCTS[ident]["mapping"]["objects"][name]["relations"][0]
    columns = dplib.placeholders(relation["from"]["id"])
    assert len(columns) == 1 and relation["from"]["resolve"] == "must_exist"
    cell = "eu"
    row = dplib.rows("global" if dplib.scopes_of(ident) == ("global",) else cell, ident, name)[0]
    # The same kind of id with a number no entity has.
    nowhere = re.sub(r"[0-9]+$", "", row[columns[0]]) + "999999"
    assert nowhere != row[columns[0]]
    repair = (ident, name, 1, ((columns[0], nowhere),))
    result = dplib.simulate_ingest(cell, repair=repair)
    found = [
        (reason, detail) for product, obj, number, _, reason, detail in result["rejected"] if (product, obj, number) == (ident, name, 1)
    ]
    assert found == [("unresolved_entity", f"{relation['from']['class']} {nowhere}")]
    assert len(result["rejected"]) == 6, "the five planted rows and this one"
    assert (ident, name, 1) not in [(product, obj, number) for product, obj, number, _, _, _ in result["accepted"]]
    _, hanging = link_ends(cell, repair=repair)
    assert hanging == [], "nothing that was accepted hangs in the air"


@pytest.mark.parametrize(("ident", "name"), LINK_ONLY, ids=[f"{ident}/{name}" for ident, name in LINK_ONLY])
def test_a_link_to_an_entity_nobody_writes_is_rejected(ident, name):
    """The far end, as before: must_exist on the to end."""
    relation = PRODUCTS[ident]["mapping"]["objects"][name]["relations"][0]
    columns = dplib.placeholders(relation["to"]["id"])
    assert len(columns) == 1 and relation["to"]["resolve"] == "must_exist"
    cell = "eu"
    row = dplib.rows("global" if dplib.scopes_of(ident) == ("global",) else cell, ident, name)[0]
    nowhere = re.sub(r"[0-9]+$", "", row[columns[0]]) + "999999"
    assert nowhere != row[columns[0]]
    result = dplib.simulate_ingest(cell, repair=(ident, name, 1, ((columns[0], nowhere),)))
    found = [
        (reason, detail) for product, obj, number, _, reason, detail in result["rejected"] if (product, obj, number) == (ident, name, 1)
    ]
    assert found == [("unresolved_entity", f"{relation['to']['class']} {nowhere}")]


def test_an_end_that_must_exist_is_met_by_an_entity_of_an_earlier_file_of_the_same_product():
    """The topic hierarchy points at topics on both ends; the topics are the file written just before it."""
    result = dplib.simulate_ingest("eu")
    accepted = [(ident, name) for ident, name, _, _, _, _ in result["accepted"] if ident == "internal.engagements"]
    assert accepted == [("internal.engagements", "esg_topics")] * 12 + [("internal.engagements", "esg_topic_hierarchy")] * 9 + [
        ("internal.engagements", "engagements")
    ] * 6
    item = PRODUCTS["internal.engagements"]["mapping"]["objects"]["esg_topic_hierarchy"]
    assert [relation[end]["resolve"] for relation in item["relations"] for end in ("from", "to")] == ["must_exist"] * 2


def test_a_link_with_an_empty_end_is_not_written_and_is_no_error():
    """generated-layout.md, 3.3: a relation whose from or to id is built from a null or empty column writes no link."""
    ident, name = "internal.engagements", "engagements"
    item = PRODUCTS[ident]["mapping"]["objects"][name]
    row = dict(dplib.rows("eu", ident, name)[0])
    assert [relation["relation"] for relation in dplib.links(item, row)] == ["ifp:engagesWith", "ifp:concernsTopic"]
    assert dplib.rows_written(ident, name, row) == 3
    for empty in (None, ""):
        without = {**row, "topic_id": empty}
        assert [relation["relation"] for relation in dplib.links(item, without)] == ["ifp:engagesWith"]
        assert dplib.rows_written(ident, name, without) == 2
        assert dplib._targets(item, without) == [("ifp:Issuer", row["issuer_id"])], "an end that is not there is not looked up"
    # The contract makes every link column required, so such a row is stopped before: at the shape stage.
    result = dplib.simulate_ingest("eu", repair=(ident, name, 1, (("topic_id", None),)))
    found = [(reason, detail) for product, obj, number, _, reason, detail in result["rejected"] if (product, obj, number) == (ident, name, 1)]
    assert found == [("shape_violation", "required:topic_id")]


def test_sector_membership_is_dated_and_never_overlaps():
    """An issuer that moved has two rows; the old one ends on the day the new one starts."""
    rows = dplib.rows("global", "reference.sector_classification", "issuer_sectors")
    nodes = {row["sector_id"]: row for row in dplib.rows("global", "reference.sector_classification", "sector_nodes")}
    membership = [
        {"member": row["issuer_id"], "concept": row["sector_id"], "valid_from": row["valid_from"], "valid_to": row["valid_to"]}
        for row in rows
    ]
    assert semlib.check_membership(membership, set(nodes)) == []
    by_issuer = {}
    for row in rows:
        by_issuer.setdefault(row["issuer_id"], []).append(row)
    assert len(by_issuer) == 60
    moved = {issuer: versions for issuer, versions in by_issuer.items() if len(versions) > 1}
    assert len(moved) == 5
    for issuer, versions in by_issuer.items():
        assert len([row for row in versions if row["valid_to"] is None]) == 1, issuer
        assert all(nodes[row["sector_id"]]["hierarchy_level"] == 3 for row in versions), "an issuer sits at the lowest level"
    for versions in moved.values():
        old, new = sorted(versions, key=lambda row: row["valid_from"])
        assert old["valid_to"] == new["valid_from"] and old["sector_id"] != new["sector_id"]


def test_the_sector_nodes_are_the_nodes_of_the_stand_in_scheme():
    rows = dplib.rows("global", "reference.sector_classification", "sector_nodes")
    graph = semlib.taxonomy_graph("sector-standin")
    from rdflib.namespace import SKOS  # noqa: PLC0415

    expected = {
        f"SEC-{graph.value(concept, SKOS.notation)}": str(graph.value(concept, SKOS.prefLabel))
        for concept in semlib.concepts("sector-standin")
    }
    assert {row["sector_id"]: row["name"] for row in rows} == expected
    assert all(row["sector_id"] == f"SEC-{row['code']}" for row in rows)
    parents = {row["sector_id"]: row["parent_sector_id"] for row in dplib.rows("global", "reference.sector_classification", "sector_hierarchy")}
    for row in rows:
        if row["hierarchy_level"] == 1:
            assert row["sector_id"] not in parents
        else:
            # A1 is part of A, A1a is part of A1: the parent's code is the code without its last character.
            assert parents[row["sector_id"]] == row["sector_id"][:-1]


def test_price_series_are_thirty_trading_days_ending_on_the_demo_date():
    rows = dplib.rows("global", "market.eod_prices", "prices")
    days = sorted({row["price_date"] for row in rows})
    assert len(days) == 30 and days[-1] == DEMO_DATE
    assert all(datetime.date.fromisoformat(day).weekday() < 5 for day in days), "no price on a Saturday or Sunday"
    assert sorted({row["return_date"] for row in dplib.rows("global", "market.factor_returns", "returns")}) == days
    currency = {row["instrument_id"]: row["currency"] for row in dplib.rows("global", "reference.security_master", "instruments")}
    kind = {row["instrument_id"]: row["instrument_type"] for row in dplib.rows("global", "reference.security_master", "instruments")}
    whole_units = 0
    for row in rows:
        assert row["currency"] == currency[row["instrument_id"]]
        assert float(row["close"]) > 0
        assert re.fullmatch(r"\d+\.\d{2}", row["close"]), row["close"]
        assert row["published_at"].startswith(row["price_date"])
        if row["currency"] == "JPY" and kind[row["instrument_id"]] == "equity":
            # Not asked by the contract: a share in yen is quoted in whole yen, in the hundreds or thousands.
            assert row["close"].endswith(".00") and float(row["close"]) >= 400, row
            whole_units += 1
    assert whole_units > 0
    months = sorted({row["period_end"] for row in dplib.rows("global", "market.macro_series", "observations")})
    assert len(months) == 12 and months[-1] < DEMO_DATE
    for month in months:
        day = datetime.date.fromisoformat(month)
        assert (day + datetime.timedelta(days=1)).day == 1, f"{month} is not the last day of a month"


def test_supply_and_peer_links_are_well_formed():
    suppliers = dplib.rows("global", "alternative.supply_chain", "supplier_links")
    peers = dplib.rows("global", "alternative.supply_chain", "peer_links")
    assert all(row["supplier_id"] != row["customer_id"] for row in suppliers)
    assert all(row["issuer_id"] != row["peer_id"] for row in peers)
    assert len({(row["supplier_id"], row["customer_id"]) for row in suppliers}) == len(suppliers)
    assert len({(row["issuer_id"], row["peer_id"]) for row in peers}) == len(peers)
    assert all(0 < float(row["revenue_share_pct"]) <= 100 for row in suppliers)
    by_supplier = {}
    for row in suppliers:
        by_supplier[row["supplier_id"]] = by_supplier.get(row["supplier_id"], 0) + float(row["revenue_share_pct"])
    assert all(total <= 100 for total in by_supplier.values()), "a supplier cannot sell more than all it sells"
