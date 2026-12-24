"""Data products: the generators and the runner the jobs will call.

Test cases DPR-06 and DPR-07 of docs/test-plans/data-products.md, and the
cases of docs/contracts/api/ingest.md, part B, that need no service (26 to
31). The landing files are written by the entry point itself:
python -m seedlib, in a process of its own.
"""

import decimal
import hashlib
import json
import re
import shutil

import pytest
from rdflib.namespace import SKOS

import dplib
import semlib
from dplib import CELLS, DATA_PRODUCTS, MANIFEST, SCOPES, SEED
from semlib import IFP

semlib.require_folder("data-products")

WORLD = dplib.world()
PRODUCTS = dplib.products()
BATCH = dplib.batch_ids()
FILES = [
    (scope, ident, name)
    for ident in BATCH
    for scope in dplib.scopes_of(ident)
    for name in dplib.objects(ident)
]
FILE_IDS = [f"{scope}:{ident}/{name}" for scope, ident, name in FILES]
PACKED = [(scope, ident) for ident in BATCH for scope in dplib.scopes_of(ident)]
PACKED_IDS = [f"{scope}:{ident}" for scope, ident in PACKED]

NEEDS_JOBS = (
    "runs as the jobs ref-publish and seed-data-<cell> (their tests: services/seed-data/tests/test_seed_data.py, "
    "test_04 a second run changes nothing; run in every start); not in this checker (relabelled in branch 37)"
)
NEEDS_STACK = ("runs in the ingestion L2 (services/ingest/l2/tests/test_main.py, test_ing01_record_rows_per_product_are_the_budget_of_demo_world, after a load into empty databases) and was seen on the clean run of branch 37 (ingest-batch-eu: 4,038 rows read, 4,033 accepted, 5 refused); not in this checker")

SCALES = semlib.scales(semlib.terms_graph())


def good_rows(scope, ident, name):
    """The lines of one landing file without the planted rows that ingestion must reject."""
    bad = [
        (case["key"], dplib.region_text(case["id"], scope))
        for case in WORLD["rejects"]
        if (case["product"], case["object"]) == (ident, name) and scope in CELLS
    ]
    return [row for row in dplib.rows(scope, ident, name) if not any(row[key] == value for key, value in bad)]


def record_rows(scope, ident, series=None):
    """The record rows a product writes in one scope: line by line, what each line writes.

    `series` True counts series points only, False graph rows only.
    """
    total = 0
    for name in dplib.objects(ident):
        if series is not None and bool(PRODUCTS[ident]["mapping"]["objects"][name]["series"]) != series:
            continue
        total += sum(dplib.rows_written(ident, name, row) for row in good_rows(scope, ident, name))
    return total


# --- DPR-06: the same seed gives the same bytes ------------------------------------------


@pytest.mark.parametrize("scope", SCOPES)
def test_dpr06_two_runs_with_the_same_seed_give_identical_files(scope):
    """Two processes, two folders, another hash seed of Python: every byte the same, manifests too."""
    first = dplib.pack_files(dplib.packs()["first"][scope])
    second = dplib.pack_files(dplib.packs()["second"][scope])
    assert sorted(first) == sorted(second)
    assert first, "the run wrote nothing"
    different = [name for name in first if first[name] != second[name]]
    assert not different, different


def test_dpr06_another_seed_gives_other_data_and_the_same_planted_values():
    folder = dplib.new_folder()
    result = dplib.run_seedlib("--scope", "global", "--seed", "7", "--out", str(folder), "--product", "market.eod_prices")
    assert result.returncode == 0, result.stdout + result.stderr
    other = (folder / "market.eod_prices" / "prices.jsonl").read_text(encoding="utf-8").splitlines()
    mine = list(dplib.raw_lines("global", "market.eod_prices", "prices.jsonl"))
    assert len(other) == len(mine) and other != mine
    for instrument, facts in WORLD["anchors"]["instruments"].items():
        row = {"instrument_id": instrument, "price_date": WORLD["demo_date"]}
        planted = [json.loads(line) for line in other if all(json.loads(line)[key] == value for key, value in row.items())]
        assert [line["close"] for line in planted] == [facts["close"]], instrument
    assert json.loads((folder / "market.eod_prices" / MANIFEST).read_text(encoding="utf-8"))["seed"] == 7


def test_dpr06_the_two_cells_differ():
    """The same generator with another cell gives other bytes: the cell is part of the input.

    The two files of the stand-in ESG topics are the one exception: the
    topics are a taxonomy, "the same in both cells"
    (docs/contracts/demo-world.md, 7.8). Their manifest names the cell.
    """
    eu = dplib.pack_files(dplib.pack("eu"))
    us = dplib.pack_files(dplib.pack("us"))
    assert sorted(eu) == sorted(us)
    same = sorted(name for name in eu if eu[name] == us[name])
    assert same == sorted(f"internal.engagements/{name}.jsonl" for name in WORLD["engagements"]["same_in_both_cells"])


# --- Which products a scope writes (ingest.md, case 29) ---------------------------------


def test_scopes_are_disjoint_and_together_are_all_batch_products():
    written = {scope: sorted(path.name for path in dplib.pack(scope).iterdir()) for scope in SCOPES}
    assert written["eu"] == written["us"]
    assert not set(written["global"]) & set(written["eu"])
    assert sorted(written["global"] + written["eu"]) == BATCH
    assert written["global"] == [ident for ident in BATCH if PRODUCTS[ident]["product"]["residency"]["kind"] == "global"]
    assert "internal.clients" in written["eu"], "a product with a column residency rule belongs to the cell"


def test_the_stream_product_gets_no_landing_file():
    for scope in SCOPES:
        assert not (dplib.pack(scope) / "market.ticks").exists()
    folder = dplib.new_folder()
    result = dplib.write_pack("eu", folder)
    assert "market.ticks: a stream product has no landing file" in result.stdout
    module = dplib.generator_module("market.ticks")
    target = dplib.new_folder()
    assert module.generate("eu", "EU", SEED, target) is None
    assert list(target.iterdir()) == []


# --- The manifest (section 3.6; ingest.md, B4 and case 28) -------------------------------


@pytest.mark.parametrize(("scope", "ident"), PACKED, ids=PACKED_IDS)
def test_dpr07_manifest_is_correct(scope, ident):
    folder = dplib.pack(scope) / ident
    raw = (folder / MANIFEST).read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    manifest = json.loads(raw)
    assert list(manifest) == ["product", "contract_version", "cell", "seed", "files", "complete"]
    assert manifest["product"] == ident
    assert manifest["contract_version"] == PRODUCTS[ident]["contract"]["version"]
    assert manifest["cell"] == (None if scope == "global" else scope)
    assert manifest["seed"] == SEED == WORLD["seed"]
    assert manifest["complete"] is True
    expected = sorted(dplib.file_name(ident, name) for name in dplib.objects(ident))
    assert [item["name"] for item in manifest["files"]] == expected
    assert sorted(path.name for path in folder.iterdir()) == sorted(expected + [MANIFEST]), "no other file, no .tmp"
    for item in manifest["files"]:
        assert list(item) == ["name", "rows", "sha256"]
        content = (folder / item["name"]).read_bytes()
        assert item["rows"] == content.count(b"\n") == len(content.splitlines())
        assert item["sha256"] == hashlib.sha256(content).hexdigest()


# --- The landing files (section 3.6) --------------------------------------------------------


@pytest.mark.parametrize(("scope", "ident", "name"), FILES, ids=FILE_IDS)
def test_landing_file_has_the_contract_format(scope, ident, name):
    """One JSON object per line, LF, keys = the contract's property names in order, decimals as text."""
    raw = (dplib.pack(scope) / ident / dplib.file_name(ident, name)).read_bytes()
    assert raw and raw.endswith(b"\n") and b"\r" not in raw
    raw.decode("utf-8")
    properties = dplib.objects(ident)[name]["properties"]
    names = [prop["name"] for prop in properties]
    for number, (line, row) in enumerate(
        zip(dplib.raw_lines(scope, ident, dplib.file_name(ident, name)), dplib.rows(scope, ident, name)), start=1
    ):
        assert isinstance(row, dict), f"line {number} is not one JSON object"
        assert list(row) == names, f"line {number}: keys {list(row)}"
        assert line == json.dumps(row, ensure_ascii=False, separators=(",", ":")), f"line {number} is not compact JSON"
        for prop in properties:
            value = row[prop["name"]]
            assert not isinstance(value, (float, decimal.Decimal)), (
                f"line {number}: {prop['name']} is a JSON number with a fraction; decimals are written as text"
            )
            if value is None:
                continue
            kind = prop["logicalType"]
            if kind == "number":
                assert isinstance(value, (int, str)) and not isinstance(value, bool), (number, prop["name"])
                decimal.Decimal(value)
            elif kind == "integer":
                assert isinstance(value, int) and not isinstance(value, bool), (number, prop["name"])
            elif kind in ("string", "date", "timestamp"):
                assert isinstance(value, str), (number, prop["name"])


def decimal_columns():
    """Every source column that carries a decimal of the ontology: (product, object, column, scale)."""
    found = []
    for ident in BATCH:
        for name, item in PRODUCTS[ident]["mapping"]["objects"].items():
            for entity in item["entities"]:
                for prop, source in entity["properties"].items():
                    if prop in SCALES["properties"]:
                        found.append((ident, name, source, SCALES["properties"][prop]))
            for relation in item["relations"]:
                for attribute, source in (relation.get("attributes") or {}).items():
                    if attribute in SCALES["attributes"]:
                        found.append((ident, name, source, SCALES["attributes"][attribute]))
    return sorted(found)


DECIMAL_COLUMNS = decimal_columns()


def test_the_decimal_columns_are_the_ones_the_contract_lists():
    """docs/contracts/generated-layout.md, 2.4: the table of scales. Each one is written by a product."""
    by_scale = {}
    for _, _, source, scale in DECIMAL_COLUMNS:
        by_scale.setdefault(scale, set()).add(source)
    assert by_scale == {
        0: {"quantity", "total_score", "environment_score", "social_score", "governance_score", "limit_pct"},
        1: {"weight_pct", "revenue_share_pct"},
        2: {
            "nav_amount",
            "indicative_value",
            "exposure_value",
            "previous_exposure_value",
            "weekly_change",
            "sensitivity_beta",
        },
    }


@pytest.mark.parametrize(
    ("ident", "name", "source", "scale"),
    DECIMAL_COLUMNS,
    ids=[f"{ident}/{name}/{source}" for ident, name, source, _ in DECIMAL_COLUMNS],
)
def test_a_decimal_is_written_with_exactly_its_scale(ident, name, source, scale):
    """Text with exactly ifp:scale decimals; a whole JSON number only where the scale is 0; no minus on a zero.

    The planted bad rows are read too: their decimals have the right form
    (the negative weight is wrong in value, not in form).
    """
    form = re.compile(r"-?[0-9]+" if scale == 0 else rf"-?[0-9]+\.[0-9]{{{scale}}}")
    assert dplib.column(ident, name, source)["logicalType"] == "number"
    seen = 0
    for scope in dplib.scopes_of(ident):
        for number, row in enumerate(dplib.rows(scope, ident, name), start=1):
            value = row[source]
            if value is None:
                continue
            seen += 1
            if isinstance(value, int) and not isinstance(value, bool):
                assert scale == 0, f"{scope}, line {number}: {source} = {value} is a JSON number; its scale is {scale}"
                continue
            assert isinstance(value, str) and form.fullmatch(value), f"{scope}, line {number}: {source} = {value!r}"
            assert not (value.startswith("-") and decimal.Decimal(value) == 0), f"{scope}, line {number}: {value!r}"
    assert seen > 0


# --- DPR-07: row budgets ---------------------------------------------------------------------


def test_dpr07_the_budgets_of_the_generators_are_the_budgets_of_the_contract():
    """Three places hold the row budget: the contract's table, product.yaml (row_budget) and seedlib.budget."""
    budget = dplib.seedlib().budget
    expected = {ident: item["rows"] for ident, item in WORLD["products"].items() if item["rows"] is not None}
    assert budget.RECORD_ROWS == expected
    for ident, item in PRODUCTS.items():
        assert "row_budget" in item["product"], ident
        assert item["product"]["row_budget"] == WORLD["products"][ident]["rows"], ident
    assert [ident for ident, item in PRODUCTS.items() if item["product"]["row_budget"] is None] == ["market.ticks"], (
        "null for the stream and for nothing else"
    )
    assert sorted(budget.LINES) == BATCH
    for ident in BATCH:
        assert sorted(budget.LINES[ident]) == sorted(dplib.file_name(ident, name) for name in dplib.objects(ident))


@pytest.mark.parametrize(("scope", "ident"), PACKED, ids=PACKED_IDS)
def test_dpr07_row_counts_are_the_budget(scope, ident):
    """Every file has the lines of its line budget; the record rows the good lines become are the row budget, exactly."""
    budget = dplib.seedlib().budget
    for name in dplib.objects(ident):
        lines = len(dplib.rows(scope, ident, name))
        assert lines == budget.LINES[ident][dplib.file_name(ident, name)], f"{name}: {lines} lines"
        for row in good_rows(scope, ident, name):
            # Every link column is filled, so a line writes each of its links.
            assert dplib.rows_written(ident, name, row) == dplib.record_rows(ident, name, 1), f"{name}: {row}"
    assert record_rows(scope, ident) == PRODUCTS[ident]["product"]["row_budget"], f"{record_rows(scope, ident)} record rows"
    assert record_rows(scope, ident) == WORLD["products"][ident]["rows"] == budget.RECORD_ROWS[ident]


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_dpr07_a_cell_holds_1567_graph_rows_and_3036_series_points(cell):
    """demo-world.md, section 6, "Row budget": 1,265 graph rows of the global products and 302 of the cell's own."""
    totals = WORLD["totals"]
    global_products = [ident for ident in BATCH if dplib.scopes_of(ident) == ("global",)]
    cell_products = [ident for ident in BATCH if ident not in global_products]
    from_global = sum(record_rows("global", ident, series=False) for ident in global_products)
    from_cell = sum(record_rows(cell, ident, series=False) for ident in cell_products)
    points = sum(record_rows("global", ident, series=True) for ident in global_products)
    points += sum(record_rows(cell, ident, series=True) for ident in cell_products)
    assert (from_global, from_cell) == (totals["graph_rows_global"], totals["graph_rows_cell"])
    assert from_global + from_cell == totals["graph_rows"]
    assert points == totals["series_points"]
    budgets = {ident: item["rows"] for ident, item in WORLD["products"].items() if item["rows"] is not None}
    assert sum(budgets.values()) == totals["graph_rows"] + totals["series_points"], "the table adds up to the totals"


def test_dpr07_a_generator_that_exceeds_its_budget_is_stopped():
    package = dplib.seedlib()
    folder = dplib.new_folder()
    columns = tuple(dplib.columns("reference.risk_factors", "risk_factors"))
    row = dict(dplib.rows("global", "reference.risk_factors", "risk_factors")[0])
    limit = package.budget.LINES["reference.risk_factors"]["risk_factors.jsonl"]
    assert package.landing.write(folder, "reference.risk_factors", "risk_factors.jsonl", columns, [row] * limit) == limit
    with pytest.raises(package.budget.BudgetExceeded):
        package.landing.write(folder, "reference.risk_factors", "risk_factors.jsonl", columns, [row] * (limit + 1))
    with pytest.raises(package.budget.BudgetExceeded):
        package.landing.write(folder, "reference.risk_factors", "not_in_the_budget.jsonl", columns, [row])


def test_the_writer_refuses_a_row_that_is_not_the_contract():
    package = dplib.seedlib()
    folder = dplib.new_folder()
    columns = tuple(dplib.columns("reference.risk_factors", "risk_factors"))
    row = dict(dplib.rows("global", "reference.risk_factors", "risk_factors")[0])
    with pytest.raises(ValueError):
        package.landing.write(folder, "reference.risk_factors", "risk_factors.jsonl", columns, [{**row, "extra": "x"}])
    with pytest.raises(TypeError):
        package.landing.write(folder, "reference.risk_factors", "risk_factors.jsonl", columns, [{**row, columns[1]: 1.5}])
    with pytest.raises(TypeError):
        package.landing.text(1.5, 2)


def test_the_writer_refuses_a_moment_after_the_last_known_at():
    """demo-world.md, section 1: no known_at is later than 2026-12-18T18:00:00Z. One second later is refused."""
    package = dplib.seedlib()
    assert package.dates.LAST_KNOWN_AT == WORLD["last_known_at"]
    folder = dplib.new_folder()
    name = "risk_factors.jsonl"
    columns = tuple(dplib.columns("reference.risk_factors", "risk_factors"))
    row = dict(dplib.rows("global", "reference.risk_factors", "risk_factors")[0])
    known_at = dplib.products()["reference.risk_factors"]["mapping"]["objects"]["risk_factors"]["time"]["known_at"]
    last = {**row, known_at: WORLD["last_known_at"]}
    assert package.landing.write(folder, "reference.risk_factors", name, columns, [last]) == 1
    (folder / name).unlink()
    for late in ("2026-12-18T18:00:01Z", "2026-12-18T19:00:00Z", "2026-12-19T00:00:00Z", "2027-01-01T09:00:00Z"):
        with pytest.raises(package.landing.TooLate):
            package.landing.write(folder, "reference.risk_factors", name, columns, [last, {**row, known_at: late}])
        assert not (folder / name).exists(), "nothing is written when a row is refused"


# --- The runner: a second run, damaged folders, exit codes (ingest.md, B4 and B5) -------------


def test_a_second_run_into_the_same_folder_changes_nothing():
    folder = dplib.new_folder()
    first = dplib.write_pack("eu", folder)
    assert first.returncode == 0, first.stdout + first.stderr
    before = {path: (path.stat().st_mtime_ns, path.read_bytes()) for path in sorted(folder.rglob("*")) if path.is_file()}
    second = dplib.write_pack("eu", folder)
    assert second.returncode == 0
    after = {path: (path.stat().st_mtime_ns, path.read_bytes()) for path in sorted(folder.rglob("*")) if path.is_file()}
    assert before == after, "a file was written again"
    cell_products = [ident for ident in BATCH if dplib.scopes_of(ident) != ("global",)]
    for ident in cell_products:
        assert f"{ident}: already complete, skipped" in second.stdout
    assert "wrote" not in second.stdout


def test_a_folder_without_a_complete_manifest_is_written_again():
    folder = dplib.new_folder()
    ident = "reference.regional_funds"
    args = ("--scope", "cell", "--cell", "us", "--region", "US", "--seed", str(SEED), "--out", str(folder), "--product", ident)
    assert dplib.run_seedlib(*args).returncode == 0
    good = dplib.pack_files(folder)
    assert good == {f"{ident}/{name}": content for name, content in dplib.pack_files(dplib.pack("us") / ident).items()}

    # A run that stopped half way: no manifest, a damaged data file and a file that does not belong.
    (folder / ident / MANIFEST).unlink()
    (folder / ident / "funds.jsonl").write_bytes(b"{}\n")
    (folder / ident / "left_over.jsonl").write_bytes(b"{}\n")
    assert dplib.run_seedlib(*args).returncode == 0
    assert dplib.pack_files(folder) == good

    # A manifest that is not complete, one of another seed, one of another contract version.
    for change in ({"complete": False}, {"seed": SEED + 1}, {"contract_version": "0.9.0"}):
        path = folder / ident / MANIFEST
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest.update(change)
        path.write_text(json.dumps(manifest), encoding="utf-8")
        (folder / ident / "funds.jsonl").write_bytes(b"{}\n")
        result = dplib.run_seedlib(*args)
        assert result.returncode == 0 and f"{ident}: wrote" in result.stdout, change
        assert dplib.pack_files(folder) == good, change


@pytest.mark.parametrize(
    "args",
    [
        ("--scope", "everything"),
        ("--scope", "cell"),
        ("--scope", "cell", "--cell", "eu"),
        ("--scope", "cell", "--cell", "eu", "--region", "US"),
        ("--scope", "cell", "--cell", "asia", "--region", "EU"),
        ("--scope", "global", "--seed", "twelve"),
        ("--scope", "global", "--product", "internal.holdings"),
        ("--scope", "global", "--product", "market.no_such_product"),
        (),
    ],
    ids=lambda args: " ".join(args) or "no-settings",
)
def test_bad_settings_end_with_code_2_and_write_nothing(args):
    folder = dplib.new_folder()
    result = dplib.run_seedlib(*args, "--out", str(folder / "landing"))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "bad settings" in result.stdout
    assert not (folder / "landing").exists() or list((folder / "landing").iterdir()) == []


def test_an_output_folder_that_cannot_be_written_ends_with_code_2():
    folder = dplib.new_folder()
    (folder / "landing").write_bytes(b"this is a file, not a folder")
    result = dplib.run_seedlib("--scope", "global", "--out", str(folder / "landing"))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "cannot be written" in result.stdout


def test_a_generator_that_raises_ends_with_code_1_and_leaves_no_manifest():
    """ingest.md, case 31. The other products of the scope are still written."""
    copy = dplib.new_folder() / "data-products"
    shutil.copytree(DATA_PRODUCTS, copy, ignore=shutil.ignore_patterns("__pycache__", "_lib"))
    broken = copy / "reference" / "regional_funds" / "generator.py"
    with broken.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            "\n\n_write_files = generate\n\n\n"
            "def generate(cell, region, seed, out_dir):\n"
            "    _write_files(cell, region, seed, out_dir)\n"
            "    raise RuntimeError('planted failure of this test')\n"
        )
    folder = dplib.new_folder()
    result = dplib.run_seedlib(*dplib.SCOPE_ARGS["eu"], "--out", str(folder), "--products", str(copy))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "reference.regional_funds: FAILED" in result.stdout and "planted failure of this test" in result.stdout
    assert (folder / "reference.regional_funds" / "funds.jsonl").is_file(), "the test did not get as far as it should"
    assert not (folder / "reference.regional_funds" / MANIFEST).exists()
    assert not (folder / "reference.regional_funds" / (MANIFEST + ".tmp")).exists()
    others = [ident for ident in BATCH if dplib.scopes_of(ident) != ("global",) and ident != "reference.regional_funds"]
    for ident in others:
        assert (folder / ident / MANIFEST).is_file(), ident
        assert dplib.pack_files(folder / ident) == dplib.pack_files(dplib.pack("eu") / ident)


def test_the_settings_of_the_jobs_work_without_options():
    """ingest.md, B3: SEED_SCOPE, SEED_OUT_DIR, SEED_VALUE, IFP_CELL, IFP_REGION."""
    folder = dplib.new_folder()
    env = {"SEED_SCOPE": "cell", "SEED_OUT_DIR": str(folder), "SEED_VALUE": str(SEED), "IFP_CELL": "us", "IFP_REGION": "US"}
    result = dplib.run_seedlib(env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert dplib.pack_files(folder) == dplib.pack_files(dplib.pack("us"))
    # The global job runs inside a cell's settings too; it passes no cell to the generators.
    folder = dplib.new_folder()
    result = dplib.run_seedlib(env={**env, "SEED_SCOPE": "global", "SEED_OUT_DIR": str(folder)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert dplib.pack_files(folder) == dplib.pack_files(dplib.pack("global"))


def test_the_runner_can_be_called_from_python():
    package = dplib.seedlib()
    from seedlib import runner  # noqa: PLC0415 - dplib.seedlib() has put the package on the path

    assert package.__version__
    folder = dplib.new_folder()
    lines = []
    code = runner.run(
        scope="cell", cell="eu", region="EU", seed=SEED, out_dir=folder, only="internal.holdings", log=lines.append
    )
    assert code == runner.EXIT_OK == 0
    assert dplib.pack_files(folder / "internal.holdings") == dplib.pack_files(dplib.pack("eu") / "internal.holdings")
    assert runner.run(scope="cell", cell="eu", region="US", seed=SEED, out_dir=folder, log=lines.append) == 2
    assert runner.run(scope="global", cell="eu", region="EU", seed=SEED, out_dir=folder, log=lines.append) == 2
    assert runner.run(scope="global", cell=None, region=None, seed="7", out_dir=folder, log=lines.append) == 2
    assert [entry["id"] for entry in runner.discover()] == dplib.product_ids()


# --- The helper package agrees with its sources --------------------------------------------


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_the_small_yaml_reader_reads_what_a_full_reader_reads(ident):
    """The runner reads four values with a reader of its own; they must be the values PyYAML reads."""
    miniyaml = dplib.seedlib().miniyaml
    folder = PRODUCTS[ident]["folder"]
    product = miniyaml.top_level((folder / "product.yaml").read_text(encoding="utf-8"))
    contract = miniyaml.top_level((folder / "contract.odcs.yaml").read_text(encoding="utf-8"))
    full = PRODUCTS[ident]
    assert product["product"] == full["product"]["product"]
    assert product["residency"]["kind"] == full["product"]["residency"]["kind"]
    assert product["ingest"] == full["product"]["ingest"]
    assert product["walls"]["kind"] == full["product"]["walls"]["kind"]
    assert contract["version"] == full["contract"]["version"]
    for key in ("family", "owner", "synthetic", "records_availability", "public_approved_by", "quality_target"):
        assert product[key] == full["product"][key], key


def test_the_small_yaml_reader_refuses_what_it_cannot_read():
    miniyaml = dplib.seedlib().miniyaml
    assert miniyaml.top_level('a: "x # y"  # note\nb: { k: v, n: 1 }\nc:\n  d: 1\n') == {"a": "x # y", "b": {"k": "v", "n": "1"}}
    with pytest.raises(miniyaml.MiniYamlError):
        miniyaml.top_level("residency: { kind: cell\n")
    with pytest.raises(miniyaml.MiniYamlError):
        miniyaml.top_level("just some words\n")


def test_the_taxonomy_lists_of_the_generators_are_the_schemes_of_the_ontology():
    """seedlib.standin is a copy of ontology/taxonomies/*.ttl. The copy may not drift."""
    semlib.require_folder("ontology")
    standin = dplib.seedlib().standin

    def scheme(name):
        graph = semlib.taxonomy_graph(name)
        out = {}
        for concept in semlib.concepts(name):
            broader = graph.value(concept, SKOS.broader)
            out[str(graph.value(concept, SKOS.notation))] = (
                str(graph.value(concept, SKOS.prefLabel)),
                int(graph.value(concept, IFP.level)),
                str(graph.value(broader, SKOS.notation)) if broader is not None else None,
            )
        return out

    lists = {
        "sector-standin": {node["code"]: (node["name"], node["level"], node["parent"]) for node in standin.SECTOR_NODES},
        "esg-standin": {node["code"]: (node["name"], node["level"], node["parent"]) for node in standin.ESG_TOPICS},
        "riskfactor-standin": {code: (name, 1, None) for code, name in standin.RISK_FACTORS},
        "regulation-standin": {code: (name, 1, None) for code, name in standin.REGULATIONS},
        "macro-standin": {code: (name, 1, None) for code, name, _ in standin.MACRO_INDICATORS},
    }
    assert sorted(lists) == sorted(semlib.SCHEMES), "all five schemes, the ESG scheme included"
    for name, expected in lists.items():
        assert expected == scheme(name), name
    # The ids: the id prefix of the scheme and the code.
    make_id = {
        "sector-standin": standin.sector_id,
        "esg-standin": standin.topic_id,
        "riskfactor-standin": standin.factor_id,
        "regulation-standin": standin.regulation_id,
        "macro-standin": standin.indicator_id,
    }
    for name, codes in lists.items():
        assert {code: make_id[name](code) for code in codes} == semlib.concept_ids(name), name
    # The order of the eight factors is fixed (docs/contracts/CHANGES-AFTER-SEMANTICS.md, 2.8).
    assert [code for code, _ in standin.RISK_FACTORS] == [factor[4:] for factor in WORLD["anchors"]["risk_factors"]]
    assert {
        node["code"]: [node["name"], node["level"], node["parent"]] for node in standin.ESG_TOPICS
    } == WORLD["engagements"]["topics"]


# Scheme -> the schema object that loads its concepts.
SCHEME_OBJECTS = {
    "sector-standin": ("global", "reference.sector_classification", "sector_nodes"),
    "esg-standin": ("eu", "internal.engagements", "esg_topics"),
    "riskfactor-standin": ("global", "reference.risk_factors", "risk_factors"),
    "regulation-standin": ("global", "reference.funds", "regulations"),
    "macro-standin": ("global", "alternative.macro_linkages", "indicators"),
}


@pytest.mark.parametrize("scheme", semlib.SCHEMES)
def test_a_row_that_loads_a_scheme_carries_a_code_the_deny_list_allows(scheme, denylist):
    """Every concept of the scheme is loaded once, with its code, its id and its label; no code has a refused form."""
    semlib.require_folder("ontology")
    assert sorted(SCHEME_OBJECTS) == sorted(semlib.SCHEMES)
    scope, ident, name = SCHEME_OBJECTS[scheme]
    entities = PRODUCTS[ident]["mapping"]["objects"][name]["entities"]
    assert [dplib.term(entity["class"]) for entity in entities] == [semlib.concept_class(scheme)]
    entity = entities[0]
    assert entity["properties"]["code"] == "code", "the code of a concept is loaded from the column code"
    graph = semlib.taxonomy_graph(scheme)
    labels = {str(graph.value(concept, SKOS.notation)): str(graph.value(concept, SKOS.prefLabel)) for concept in semlib.concepts(scheme)}
    ids = semlib.concept_ids(scheme)
    scopes = dplib.scopes_of(ident)
    assert scope in scopes
    for where in scopes:
        rows = dplib.rows(where, ident, name)
        assert sorted(row["code"] for row in rows) == sorted(ids), f"{where}: the rows are the concepts of {scheme}"
        for row in rows:
            assert semlib.refused_code(scheme, row["code"], denylist) == [], row["code"]
            assert dplib.fill(entity["id"], row) == ids[row["code"]]
            assert row[entity["properties"]["name"]] == labels[row["code"]]


def test_the_code_check_finds_a_code_of_a_refused_form(denylist):
    """The check is not empty: the old sector codes and the two old factor codes are refused."""
    assert semlib.refused_code("sector-standin", "101010", denylist)
    assert semlib.refused_code("riskfactor-standin", "YIELD", denylist)
    assert semlib.refused_code("riskfactor-standin", "LIQUIDITY", denylist)
    assert semlib.refused_code("esg-standin", "E1", denylist)
    assert semlib.refused_code("sector-standin", "A1a", denylist) == []


def test_the_planted_values_of_the_generators_carry_the_contract_seed():
    planted = dplib.seedlib().planted
    assert planted.SEED == WORLD["seed"] == SEED
    assert planted.CELLS == WORLD["cells"] == CELLS
    assert dplib.seedlib().dates.DEMO_DATE.isoformat() == WORLD["demo_date"]
    assert dplib.seedlib().dates.LAST_KNOWN_AT == WORLD["last_known_at"]


# --- What needs a later branch ----------------------------------------------------------------


@pytest.mark.skip(reason=NEEDS_JOBS)
def test_dpr14_the_jobs_write_the_packs_into_empty_volumes():
    """DPR-14: ref-publish then seed-data-eu into empty volumes; a second run changes nothing."""


@pytest.mark.skip(reason=NEEDS_STACK)
def test_dpr20_row_counts_in_the_record_tables_after_a_clean_start():
    """DPR-20: row counts per product equal the manifests minus the refused rows."""
