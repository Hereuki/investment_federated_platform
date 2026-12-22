"""Cases of seed-data. The numbers in the test names are the case numbers of TESTPLAN.md."""

import json
import os
import shutil
import stat
import subprocess
import sys

import pytest

from app import landing
from app.__main__ import EXIT_NOT_WRITTEN

CELL_ENV = {
    "IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "seed-data",
    "SEED_SCOPE": "cell", "SEED_VALUE": "20261221",
}
GLOBAL_ENV = {
    "IFP_CELL": "global", "IFP_REGION": "GLOBAL", "IFP_SERVICE": "ref-publish",
    "SEED_SCOPE": "global", "SEED_VALUE": "20261221",
}


@pytest.fixture
def out(tmp_path):
    folder = tmp_path / "landing"
    folder.mkdir()
    return str(folder)


def run_job(env, out_dir):
    environment = {"PATH": os.environ["PATH"], "HOME": "/tmp", "SEED_OUT_DIR": out_dir}
    environment.update(env)
    return subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=environment, capture_output=True, text=True)


def marker(out_dir):
    with open(os.path.join(out_dir, "_seed.json"), encoding="utf-8") as handle:
        return json.load(handle)


def last_log(result):
    return json.loads(result.stdout.strip().splitlines()[-1])


CELL_PRODUCTS = [
    "derived.factor_exposures", "internal.clients", "internal.deal_events", "internal.engagements",
    "internal.holdings", "internal.mandates", "reference.regional_funds",
]
GLOBAL_PRODUCT_COUNT = 13


def product_folders(out_dir):
    """The folders a reader takes as products: those with a _manifest.json."""
    return sorted(
        name for name in os.listdir(out_dir)
        if os.path.isdir(os.path.join(out_dir, name)) and os.path.isfile(os.path.join(out_dir, name, "_manifest.json"))
    )


def manifest_rows(out_dir, products):
    total = 0
    for product in products:
        with open(os.path.join(out_dir, product, "_manifest.json"), encoding="utf-8") as handle:
            total += sum(item["rows"] for item in json.load(handle)["files"])
    return total


def tree(folder):
    """Every file under the folder with its bytes."""
    found = {}
    for root, _, files in os.walk(folder):
        for name in files:
            path = os.path.join(root, name)
            with open(path, "rb") as handle:
                found[os.path.relpath(path, folder)] = handle.read()
    return found


# ---- what it must do

def test_01_a_cell_run_writes_the_cell_products_and_the_marker(out):
    result = run_job(CELL_ENV, out)
    assert result.returncode == 0, result.stderr
    assert sorted(os.listdir(out)) == sorted(CELL_PRODUCTS + ["_seed.json"])
    assert product_folders(out) == CELL_PRODUCTS
    rows = manifest_rows(out, CELL_PRODUCTS)
    assert rows > 0
    assert marker(out) == {
        "version": 1, "scope": "cell", "cell": "eu", "seed": 20261221,
        "products": CELL_PRODUCTS, "rows": rows, "complete": True,
    }
    for product in CELL_PRODUCTS:
        with open(os.path.join(out, product, "_manifest.json"), encoding="utf-8") as handle:
            manifest = json.load(handle)
        assert manifest["product"] == product and manifest["cell"] == "eu" and manifest["complete"] is True
    log = last_log(result)
    assert log["event"] == "seed_data.done" and log["service"] == "seed-data"
    assert log["detail"] == {"scope": "cell", "seed": 20261221, "products": 7, "rows": rows}


def test_02_a_global_run_under_the_name_ref_publish_writes_cell_null(out):
    result = run_job(GLOBAL_ENV, out)
    assert result.returncode == 0, result.stderr
    assert marker(out)["scope"] == "global" and marker(out)["cell"] is None
    assert last_log(result)["service"] == "ref-publish"
    products = product_folders(out)
    assert len(products) == GLOBAL_PRODUCT_COUNT and marker(out)["products"] == products
    assert not set(products) & set(CELL_PRODUCTS)
    assert "market.ticks" not in products          # a stream product has no landing file
    assert marker(out)["rows"] == manifest_rows(out, products)


def test_03_the_marker_is_plain_json_with_lf_and_mode_0644(out):
    assert run_job(CELL_ENV, out).returncode == 0
    path = os.path.join(out, "_seed.json")
    with open(path, "rb") as handle:
        data = handle.read()
    assert data.endswith(b"}\n") and b"\r" not in data
    assert stat.S_IMODE(os.lstat(path).st_mode) == 0o644
    assert not os.path.exists(path + ".tmp")


def test_04_a_second_run_skips_and_changes_nothing(out):
    assert run_job(CELL_ENV, out).returncode == 0
    path = os.path.join(out, "_seed.json")
    before = (os.lstat(path).st_mtime_ns, open(path, "rb").read())
    result = run_job(CELL_ENV, out)
    assert result.returncode == 0
    assert last_log(result)["event"] == "seed_data.already_complete"
    assert (os.lstat(path).st_mtime_ns, open(path, "rb").read()) == before


def test_05_the_same_seed_gives_the_same_bytes(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir(), second.mkdir()
    assert run_job(CELL_ENV, str(first)).returncode == 0
    assert run_job(CELL_ENV, str(second)).returncode == 0
    assert tree(first) == tree(second)


def test_06_each_product_folder_has_its_manifest_and_the_files_match_it(out):
    assert run_job(CELL_ENV, out).returncode == 0
    for product in product_folders(out):
        folder = os.path.join(out, product)
        with open(os.path.join(folder, "_manifest.json"), encoding="utf-8") as handle:
            manifest = json.load(handle)
        names = sorted(name for name in os.listdir(folder) if name != "_manifest.json")
        assert names == [item["name"] for item in manifest["files"]]
        for item in manifest["files"]:
            with open(os.path.join(folder, item["name"]), "rb") as handle:
                assert handle.read().count(b"\n") == item["rows"]


def test_07_other_files_in_the_folder_are_left_alone(out):
    with open(os.path.join(out, "keep.txt"), "w", encoding="ascii") as handle:
        handle.write("mine\n")
    assert run_job(CELL_ENV, out).returncode == 0
    assert open(os.path.join(out, "keep.txt"), encoding="ascii").read() == "mine\n"


# ---- what it must refuse

@pytest.mark.parametrize(
    "first, second",
    [
        (CELL_ENV, dict(CELL_ENV, SEED_VALUE="7")),
        (CELL_ENV, dict(CELL_ENV, IFP_CELL="us", IFP_REGION="US")),
        (GLOBAL_ENV, CELL_ENV),
    ],
)
def test_20_a_folder_filled_by_another_run_is_refused_and_kept(out, first, second):
    assert run_job(first, out).returncode == 0
    before = open(os.path.join(out, "_seed.json"), "rb").read()
    result = run_job(second, out)
    assert result.returncode == EXIT_NOT_WRITTEN
    assert "was filled by another run" in result.stderr and "docker compose down -v" in result.stderr
    assert open(os.path.join(out, "_seed.json"), "rb").read() == before


def test_20b_a_folder_marked_complete_with_another_product_list_is_refused(out, monkeypatch):
    """A volume kept from a version with other products (for example the skeleton, which had
    none) is not taken for filled."""
    assert run_job(CELL_ENV, out).returncode == 0          # the marker of this version
    before = open(os.path.join(out, "_seed.json"), "rb").read()
    monkeypatch.setitem(landing.PRODUCTS, "cell", (("ref.instruments", None),))
    with pytest.raises(landing.SeedError, match="another version of this job.*docker compose down -v"):
        landing.write_landing(out, "cell", "eu", 20261221)
    assert open(os.path.join(out, "_seed.json"), "rb").read() == before
    # The other way round: a marker with another list, read by this version.
    content = landing._marker_content("cell", "eu", 20261221)
    with open(os.path.join(out, "_seed.json"), "w", encoding="ascii") as handle:
        json.dump(content, handle)
    result = run_job(CELL_ENV, out)
    assert result.returncode == EXIT_NOT_WRITTEN
    assert "another version of this job" in result.stderr


def test_21_a_missing_output_folder_is_refused(tmp_path):
    result = run_job(CELL_ENV, str(tmp_path / "not-there"))
    assert result.returncode == EXIT_NOT_WRITTEN
    assert "No volume is mounted at" in result.stderr


def test_22_a_marker_that_cannot_be_read_is_refused_and_kept(out):
    path = os.path.join(out, "_seed.json")
    with open(path, "w", encoding="ascii") as handle:
        handle.write("{half a file")
    result = run_job(CELL_ENV, out)
    assert result.returncode == EXIT_NOT_WRITTEN
    assert "cannot be read" in result.stderr
    assert open(path, encoding="ascii").read() == "{half a file"


def test_23_a_marker_that_is_not_complete_is_refused(out):
    content = landing._marker_content("cell", "eu", 20261221)
    content["complete"] = False
    with open(os.path.join(out, "_seed.json"), "w", encoding="ascii") as handle:
        json.dump(content, handle)
    result = run_job(CELL_ENV, out)
    assert result.returncode == EXIT_NOT_WRITTEN


def test_24_a_link_in_the_place_of_the_marker_is_refused_and_not_followed(out, tmp_path):
    outside = tmp_path / "outside.json"
    os.symlink(outside, os.path.join(out, "_seed.json"))
    result = run_job(CELL_ENV, out)
    assert result.returncode == EXIT_NOT_WRITTEN
    assert "is not a plain file" in result.stderr
    assert not outside.exists()


def test_25_a_folder_that_is_not_writable_gives_a_plain_message(out):
    os.chmod(out, 0o555)
    try:
        result = run_job(CELL_ENV, out)
    finally:
        os.chmod(out, 0o755)
    assert result.returncode == EXIT_NOT_WRITTEN
    assert "Not allowed to write into" in result.stderr and "volumes-init" in result.stderr


@pytest.mark.parametrize(
    "change, word",
    [
        ({"SEED_SCOPE": ""}, "SEED_SCOPE"),
        ({"SEED_SCOPE": "everything"}, "SEED_SCOPE"),
        ({"SEED_VALUE": ""}, "SEED_VALUE"),
        ({"SEED_VALUE": "soon"}, "SEED_VALUE"),
        ({"SEED_VALUE": "-1"}, "SEED_VALUE"),
        ({"SEED_OUT_DIR": ""}, "SEED_OUT_DIR"),
        ({"SEED_OUT_DIR": "landing"}, "SEED_OUT_DIR"),
        ({"SEED_OUT_DIR": "/"}, "SEED_OUT_DIR"),
        ({"IFP_SERVICE": "welcome"}, "IFP_SERVICE"),
        ({"SEED_SCOPE": "global"}, "IFP_CELL"),
        ({"IFP_CELL": "global", "IFP_REGION": "GLOBAL"}, "IFP_CELL"),
    ],
)
def test_26_wrong_settings_stop_the_job_before_it_writes(out, change, word):
    environment = dict(CELL_ENV)
    environment.update(change)
    out_dir = environment.pop("SEED_OUT_DIR", out)
    result = run_job(environment, out_dir)
    assert result.returncode == 1
    assert word in result.stderr and "cannot start" in result.stderr
    assert os.listdir(out) == []


def test_27_a_generator_that_raises_gives_exit_1_and_no_manifest_in_its_folder(out, tmp_path):
    products = tmp_path / "data-products"
    shutil.copytree("/app/data-products", products)
    (products / "internal" / "clients" / "generator.py").write_text(
        "def generate(cell, region, seed, out_dir):\n"
        "    (out_dir / 'clients.jsonl').write_text('{}\\n')\n"
        "    raise RuntimeError('broken on purpose')\n",
        encoding="utf-8",
    )
    result = run_job(dict(CELL_ENV, SEED_PRODUCTS_DIR=str(products)), out)
    assert result.returncode == 1
    assert "generator failed" in result.stderr and "broken on purpose" in result.stderr
    assert last_log(result)["event"] == "seed_data.failed"
    assert not os.path.exists(os.path.join(out, "internal.clients", "_manifest.json"))
    assert product_folders(out) == [name for name in CELL_PRODUCTS if name != "internal.clients"]
    assert not os.path.exists(os.path.join(out, "_seed.json"))
