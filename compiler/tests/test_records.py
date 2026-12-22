"""Record-table migrations (7.2): CMP-12, CMP-14, CMP-15; CMP-13 is the L2 case in test_l2.py."""

from __future__ import annotations

import json
import pathlib
import re
import shutil

import pytest

from compiler import ontology, records
from compiler.common import Problems
from conftest import FIXTURES, ROOT, edit_text, problems_with, refused

TAG_COLUMNS = ("walls", "residency", "valid_from", "valid_to", "known_at", "recorded_at", "source", "batch_id",
               "retracted")


def _tables(text: str) -> dict:
    return {m.group(1): m.group(2) for m in re.finditer(r"^CREATE TABLE (rec\.[a-z0-9_]+) \($(.*?)^\);", text,
                                                        re.MULTILINE | re.DOTALL)}


def test_cmp12_every_record_table_has_the_tags_and_the_guards(real):
    """CMP-12 (EP1, fix D2): the seven tag columns, walls text[] NOT NULL with the element check and
    no default, residency NOT NULL with its check, the tag trigger and the append-only triggers."""
    text = real.files["db/record/0002_rec_tables.sql"].decode()
    tables = _tables(text)
    onto = ontology.load(ROOT, Problems(ROOT))
    assert set(tables) == {t.name for t in records.record_tables(onto)}
    assert len(tables) == len(onto.classes) + len(onto.relations)
    for name, body in tables.items():
        columns = {line.split()[0]: line for line in body.strip().splitlines() if line.strip()}
        for column in TAG_COLUMNS:
            assert column in columns, (name, column)
        walls = columns["walls"]
        assert "text[]" in walls and "NOT NULL" in walls and "array_position(walls, NULL) IS NULL" in walls
        assert "DEFAULT" not in walls, name
        assert "NOT NULL" in columns["residency"] and "residency IN ('GLOBAL', 'EU', 'US')" in columns["residency"]
        short = name.split(".", 1)[1]
        for line in (f"CREATE TRIGGER {short}_tags BEFORE INSERT ON {name}",
                     f"CREATE TRIGGER {short}_append_only BEFORE UPDATE OR DELETE ON {name}",
                     f"CREATE TRIGGER {short}_no_truncate BEFORE TRUNCATE ON {name}",
                     f"ALTER TABLE {name} FORCE ROW LEVEL SECURITY;",
                     f"CREATE POLICY sel_builder ON {name} FOR SELECT TO builder_reader",
                     f"CREATE POLICY sel_steward ON {name} FOR SELECT TO steward_ro USING (walls = '{{}}');"):
            assert line in text, line
        keys = "src_id, dst_id" if short.startswith("rel_") else "id"
        assert f"UNIQUE ({keys}, valid_from, known_at)" in body


def test_cmp12_property_columns_and_types(real):
    tables = _tables(real.files["db/record/0002_rec_tables.sql"].decode())
    holding = tables["rec.holding"]
    assert re.search(r"^\s+quantity\s+numeric,$", holding, re.MULTILINE)
    assert re.search(r"^\s+weight_pct\s+numeric,$", holding, re.MULTILINE)
    assert re.search(r"^\s+revenue_share_pct\s+numeric,$", tables["rec.rel_supplies_to"], re.MULTILINE)
    assert re.search(r"^\s+name\s+text\s+NOT NULL,$", tables["rec.issuer"], re.MULTILINE)


def test_cmp12_the_other_files(real):
    ctl = real.files["db/record/0001_ctl.sql"].decode()
    for name in ("ctl.wall", "ctl.data_product", "ctl.ingest_batch", "ctl.enforce_tags()", "ctl.forbid_change()",
                 "ctl.count_outside_scope("):
        assert name in ctl
    assert "SECURITY DEFINER" in ctl and "'ifp:unknown_wall'" in ctl and "'ifp:wrong_residency'" in ctl
    assert r"'^rec\.[a-z_]+$'" in ctl
    ts = real.files["db/record/0003_ts_tables.sql"].decode()
    assert "PARTITION BY RANGE (ts)" in ts and "ts.series_value_y2026m01" in ts and "ts.tick_default" in ts
    assert "CREATE POLICY ins_tick ON ts.tick FOR INSERT TO tick_writer" in ts
    assert "CREATE POLICY ins_ingest ON ts.tick" not in ts
    assert "quarantine.rejected_record" in real.files["db/record/0004_quarantine.sql"].decode()
    stw = real.files["db/record/0005_stw_views.sql"].decode()
    assert "CREATE VIEW stw.holding WITH (security_invoker = true)" in stw
    assert "GRANT SELECT ON stw.rejected_record TO steward_allwalls;" in stw


def test_the_manifest_records_what_each_file_created(real):
    manifest = json.loads(real.files["db/record/manifest.json"])
    assert manifest["ontology_version"] == "1.0.0"
    files = [m["file"] for m in manifest["migrations"]]
    assert files == ["0001_ctl.sql", "0002_rec_tables.sql", "0003_ts_tables.sql", "0004_quarantine.sql",
                     "0005_stw_views.sql"]
    creates = manifest["migrations"][1]["creates"]
    assert {"ifp:Holding", "ifp:heldIn", "ifp:Holding.weightPct", "ifp:suppliesTo.revenueSharePct"} <= set(creates)
    for entry in manifest["migrations"]:
        assert entry["sha256"] == __import__("hashlib").sha256(real.files["db/record/" + entry["file"]]).hexdigest()


# --- The small fixture ontology: additions and breaking changes ---------------------------------------


@pytest.fixture()
def small(tmp_path) -> pathlib.Path:
    (tmp_path / "ontology").mkdir()
    shutil.copy(ROOT / "ontology" / "ifp.ttl", tmp_path / "ontology" / "ifp.ttl")
    shutil.copytree(FIXTURES / "small" / "instruments", tmp_path / "ontology" / "instruments")
    return tmp_path


def _compile(root: pathlib.Path):
    problems = Problems(root)
    onto = ontology.load(root, problems)
    problems.raise_if_any()
    files, found = records.migrations(onto, root / "generated" / records.FOLDER)
    return files, found


def _release(root: pathlib.Path, files: dict) -> None:
    folder = root / "generated"
    for path, data in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else (json.dumps(data, indent=2, sort_keys=True) + "\n").encode())


def test_the_small_ontology_gives_the_five_files(small):
    files, problems = _compile(small)
    assert not problems
    assert sorted(files) == ["db/record/0001_ctl.sql", "db/record/0002_rec_tables.sql", "db/record/0003_ts_tables.sql",
                             "db/record/0004_quarantine.sql", "db/record/0005_stw_views.sql", "db/record/manifest.json"]
    assert set(_tables(files["db/record/0002_rec_tables.sql"].decode())) == {"rec.instrument", "rec.issuer",
                                                                            "rec.rel_issued_by"}


def test_released_files_are_read_back_unchanged(small):
    first, _ = _compile(small)
    _release(small, first)
    again, problems = _compile(small)
    assert not problems and again == first


def test_cmp14_a_new_class_is_one_new_migration(small):
    """CMP-14 (fix C6): one new numbered file; the earlier ones stay byte for byte."""
    first, _ = _compile(small)
    _release(small, first)
    with (small / "ontology" / "instruments" / "classes.ttl").open("a", encoding="utf-8") as handle:
        handle.write('\nifp:Venue a owl:Class ;\n    rdfs:label "Venue" ;\n    skos:definition "A trading place." ;\n'
                     '    ifp:domain "instruments" ;\n    ifp:coreGraph "security_corporate" ;\n'
                     '    ifp:noFiboEquivalent true .\n')
    with (small / "ontology" / "instruments" / "shapes.ttl").open("a", encoding="utf-8") as handle:
        handle.write("\nifp:VenueShape a sh:NodeShape ;\n    sh:targetClass ifp:Venue ;\n"
                     "    sh:property [ sh:path ifp:name ; sh:datatype xsd:string ; sh:minCount 1 ; sh:maxCount 1 ] .\n")
    second, problems = _compile(small)
    assert not problems
    for path, data in first.items():
        if path.endswith(".sql"):
            assert second[path] == data, path
    added = sorted(set(second) - set(first))
    assert added == ["db/record/0006_ontology_1_0_0.sql"]
    text = second[added[0]].decode()
    assert "CREATE TABLE rec.venue (" in text and "CREATE VIEW stw.venue WITH (security_invoker = true)" in text
    assert "CREATE TRIGGER venue_tags BEFORE INSERT ON rec.venue" in text
    manifest = second["db/record/manifest.json"]
    assert manifest["migrations"][-1]["creates"] == ["ifp:Venue", "ifp:Venue.name"]


def test_cmp14_a_new_property_is_an_added_column(small):
    first, _ = _compile(small)
    _release(small, first)
    edit_text(small / "ontology" / "instruments" / "shapes.ttl", "sh:property [ sh:path ifp:issuedBy",
              "sh:property [ sh:path ifp:weightPct ; sh:datatype xsd:decimal ; sh:maxCount 1 ] ;\n"
              "    sh:property [ sh:path ifp:issuedBy")
    second, problems = _compile(small)
    assert not problems
    text = second["db/record/0006_ontology_1_0_0.sql"].decode()
    assert "ALTER TABLE rec.instrument ADD COLUMN weight_pct numeric;" in text
    assert "CREATE OR REPLACE VIEW stw.instrument WITH (security_invoker = true)" in text
    assert second["db/record/manifest.json"]["migrations"][-1]["creates"] == ["ifp:Instrument.weightPct"]
    _release(small, second)
    third, problems = _compile(small)
    assert not problems and sorted(third) == sorted(second), "a second compile adds nothing"


def test_cmp15_a_renamed_class_is_a_non_additive_change(small):
    """CMP-15 (fix C6): the compile fails with "non-additive change" and what to do."""
    first, _ = _compile(small)
    _release(small, first)
    for name in ("classes.ttl", "shapes.ttl"):
        path = small / "ontology" / "instruments" / name
        path.write_text(path.read_text(encoding="utf-8").replace("ifp:Issuer", "ifp:Emitter"), encoding="utf-8")
    _, problems = _compile(small)
    assert problems and {p.code for p in problems} == {"breaking_ontology_change"}
    text = " ".join(p.message for p in problems)
    assert "non-additive change" in text and "ifp:Issuer" in text
    assert "docker compose down -v" in text and "add a new one" in text


def test_cmp15_a_changed_type_is_a_non_additive_change(small):
    first, _ = _compile(small)
    _release(small, first)
    edit_text(small / "ontology" / "instruments" / "classes.ttl", "rdfs:range xsd:string ;", "rdfs:range xsd:date ;")
    edit_text(small / "ontology" / "instruments" / "shapes.ttl", "sh:path ifp:name ; sh:datatype xsd:string",
              "sh:path ifp:name ; sh:datatype xsd:date")
    edit_text(small / "ontology" / "instruments" / "shapes.ttl", "sh:path ifp:name ;     sh:datatype xsd:string",
              "sh:path ifp:name ;     sh:datatype xsd:date")
    _, problems = _compile(small)
    assert any("change of type" in p.message for p in problems)


def test_cmp15_a_released_file_changed_by_hand(small):
    first, _ = _compile(small)
    _release(small, first)
    path = small / "generated" / "db" / "record" / "0001_ctl.sql"
    path.write_text(path.read_text(encoding="utf-8") + "-- edited\n", encoding="utf-8")
    _, problems = _compile(small)
    assert any("changed after its release" in p.message for p in problems)


def test_cmp15_through_the_whole_compiler(root):
    """The real repository: removing a released property stops the compile at the gate or here."""
    edit_text(root / "ontology" / "clients" / "shapes.ttl",
              "    sh:property [ sh:path ifp:jobTitle ;   sh:datatype xsd:string ; sh:maxCount 1 ] ;\n", "")
    error = refused(root)
    assert problems_with(error, "breaking_ontology_change") or problems_with(error, "unknown_term")
