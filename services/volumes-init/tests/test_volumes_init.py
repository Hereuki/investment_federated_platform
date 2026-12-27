"""Cases of volumes-init. The numbers in the test names are the case numbers of TESTPLAN.md.

The tests run as root inside the build (see the Dockerfile), so that folders are really given
to uid/gid 10001. A temporary folder stands in for /vol; "is_mount" is replaced, because a
temporary folder is not a volume.

The case ids of docs/test-plans/job-volumes-init.md that these tests hold, in their L1 form
(temporary folders in the place of Docker volumes; the plan numbers its cases on its own, so a
number here is not the plan's number):

    JVI-01  test_03 (every folder of the layout, owner 10001:10001, private-key folders 0700)
    JVI-02  test_07 (files already in a volume are left alone)
    JVI-04  test_30_the_neo4j_slot_folders_are_made_for_the_neo4j_pool (neo4j-slot-<nn>/ owned
            by 10001, mode 0750)
    JVI-08  test_10 (another user cannot read the private-key folders); the Compose half (no
            service mounts another's private folder) is
            tests/compose/test_matches_topology.py::test_private_keys_are_mounted_by_their_owner_only
    JVI-09  test_06 (a second run changes nothing)
"""

import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile

import pytest

from app import layout
from app.__main__ import EXIT_BAD_SETTINGS, EXIT_NOT_PREPARED, Settings, run
from app.prepare import MountError, PrepareError, check_mounts, prepare

IDENTITIES = layout.load_identities()  # the generated list baked into the image

UID = GID = 10001
ALWAYS = lambda path: True  # noqa: E731


def settings(scope, slots=10, cell=None):
    cell = cell or ("global" if scope == "global" else "eu")
    return Settings(
        ifp_cell=cell,
        ifp_region=cell.upper(),
        ifp_service="volumes-init",
        volumes_init_scope=scope,
        volumes_init_graph_slots=slots,
    )


def cell_folders(slots):
    return layout.folders("cell", IDENTITIES, slots)


def make_mounts(root, scope):
    for name in layout.mounts(scope):
        os.mkdir(root / name)  # made by root, mode 0755: as Docker makes a new volume


def tree(root):
    """path -> (kind, mode, uid, gid) of everything under root."""
    found = {}
    for folder, names, files in os.walk(root):
        for name in names + files:
            path = os.path.join(folder, name)
            info = os.lstat(path)
            kind = "dir" if stat.S_ISDIR(info.st_mode) else "link" if stat.S_ISLNK(info.st_mode) else "file"
            found[os.path.relpath(path, root)] = (kind, stat.S_IMODE(info.st_mode), info.st_uid, info.st_gid)
    return found


def run_job(env, user=None):
    environment = {"PATH": os.environ["PATH"], "HOME": "/tmp"}
    environment.update(env)
    extra = {"user": user, "group": user} if user is not None else {}
    return subprocess.run(
        [sys.executable, "-m", "app"], cwd="/app", env=environment, capture_output=True, text=True, **extra
    )


CELL_ENV = {
    "IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "volumes-init",
    "VOLUMES_INIT_SCOPE": "cell", "VOLUMES_INIT_GRAPH_SLOTS": "10",
}
GLOBAL_ENV = {
    "IFP_CELL": "global", "IFP_REGION": "GLOBAL", "IFP_SERVICE": "volumes-init",
    "VOLUMES_INIT_SCOPE": "global",
}


# ---- what it must do

def test_01_the_tests_run_as_root():
    assert os.geteuid() == 0


def test_02_global_scope_makes_the_model_and_reference_folders(tmp_path):
    make_mounts(tmp_path, "global")
    assert run(settings("global"), str(tmp_path), ALWAYS) == 0
    assert tree(tmp_path) == {
        "models": ("dir", 0o755, UID, GID),
        "models/llm": ("dir", 0o755, UID, GID),
        "models/embedding": ("dir", 0o755, UID, GID),
        "global-ref": ("dir", 0o755, UID, GID),
    }


def test_03_cell_scope_makes_every_folder_of_the_layout(tmp_path):
    make_mounts(tmp_path, "cell")
    assert run(settings("cell", 10), str(tmp_path), ALWAYS) == 0
    found = tree(tmp_path)
    assert set(found) == {folder.path for folder in cell_folders(10)}
    assert all(entry[0] == "dir" and entry[2:] == (UID, GID) for entry in found.values())
    for name in ("keys", "keys/public", "keys/public/assertion", "keys/public/session",
                 "keys/public/envelope", "landing", "status"):
        assert found[name][1] == 0o755, name
    # Modes of docs/contracts/api/jobs.md, section 2.
    for name in ("keys/private", "keys/private/portal", "audit-anchor"):
        assert found[name][1] == 0o700, name
    for name in ("slots", "slots/neo4j-slot-01", "slots/neo4j-slot-10", "build-creds"):
        assert found[name][1] == 0o750, name
    assert "slots/neo4j-slot-11" not in found
    assert not [n for n in found if n.startswith("slots/slot-")]  # the Ontop folders went in branch 54


def test_04_one_private_key_folder_for_each_identity_of_the_generated_list():
    # deploy/compose/identities.json = docs/contracts/tokens.md, section 1.3:
    # 8 agents, 17 platform services, 1 system, 1 test identity.
    assert len(IDENTITIES) == len(set(IDENTITIES)) == 27
    assert len([name for name in IDENTITIES if name.startswith("agent-")]) == 8
    assert {"portal", "xregion-broker", "sys-sample-dashboard", "wall-tests", "first-builds"} <= set(IDENTITIES)
    private = {f.path for f in cell_folders(1) if f.path.startswith("keys/private/")}
    assert private == {f"keys/private/{identity}" for identity in IDENTITIES}
    # Services that only verify have no private folder.
    for name in ("neo4j-slot-01", "neo4j-steward-a", "neo4j-steward-allwalls-a", "audit-anchor"):
        assert name not in IDENTITIES


def test_04b_an_unusable_identity_list_is_a_settings_error(tmp_path):
    make_mounts(tmp_path, "cell")
    bad = tmp_path / "identities.json"
    for text in ("", "{}", '{"identities": []}', '{"identities": ["a", "a"]}', '{"identities": ["../x"]}'):
        bad.write_text(text, encoding="utf-8")
        assert run(settings("cell", 1), str(tmp_path), ALWAYS, str(bad)) == EXIT_BAD_SETTINGS
    assert os.listdir(tmp_path / "keys") == []


def test_05_the_slot_count_is_taken_from_the_setting(tmp_path):
    make_mounts(tmp_path, "cell")
    assert run(settings("cell", 3), str(tmp_path), ALWAYS) == 0
    assert sorted(os.listdir(tmp_path / "slots")) == ["neo4j-slot-01", "neo4j-slot-02", "neo4j-slot-03"]


def test_06_a_second_run_changes_nothing(tmp_path, capsys):
    make_mounts(tmp_path, "cell")
    assert run(settings("cell", 10), str(tmp_path), ALWAYS) == 0
    before = tree(tmp_path)
    times = {path: os.lstat(tmp_path / path).st_mtime_ns for path in before}
    capsys.readouterr()
    assert run(settings("cell", 10), str(tmp_path), ALWAYS) == 0
    assert tree(tmp_path) == before
    assert {path: os.lstat(tmp_path / path).st_mtime_ns for path in before} == times
    log = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert log["event"] == "volumes_init.done"
    assert log["detail"]["created"] == 0 and log["detail"]["changed"] == 0
    assert log["detail"]["kept"] == len(cell_folders(10))


def test_07_files_already_in_a_volume_are_left_alone(tmp_path):
    make_mounts(tmp_path, "cell")
    assert run(settings("cell", 2), str(tmp_path), ALWAYS) == 0
    key = tmp_path / "keys/private/portal/assertion.key"
    key.write_text("stand-in for a key\n", encoding="ascii")
    os.chown(key, UID, GID)
    os.chmod(key, 0o400)
    extra = tmp_path / "landing/some-product"
    extra.mkdir()
    assert run(settings("cell", 2), str(tmp_path), ALWAYS) == 0
    assert key.read_text(encoding="ascii") == "stand-in for a key\n"
    assert stat.S_IMODE(os.lstat(key).st_mode) == 0o400
    assert os.lstat(extra).st_uid == 0  # not part of the layout: not touched


def test_08_a_wrong_owner_or_mode_of_a_layout_folder_is_put_right(tmp_path):
    make_mounts(tmp_path, "cell")
    assert run(settings("cell", 2), str(tmp_path), ALWAYS) == 0
    os.chown(tmp_path / "keys/private/portal", 0, 0)
    os.chmod(tmp_path / "keys/private", 0o777)
    assert run(settings("cell", 2), str(tmp_path), ALWAYS) == 0
    found = tree(tmp_path)
    assert found["keys/private/portal"] == ("dir", 0o700, UID, GID)
    assert found["keys/private"] == ("dir", 0o700, UID, GID)


def test_09_more_slots_later_adds_folders_and_never_removes_one(tmp_path):
    make_mounts(tmp_path, "cell")
    assert run(settings("cell", 3), str(tmp_path), ALWAYS) == 0
    assert run(settings("cell", 2), str(tmp_path), ALWAYS) == 0
    assert len(os.listdir(tmp_path / "slots")) == 3
    assert run(settings("cell", 4), str(tmp_path), ALWAYS) == 0
    assert len(os.listdir(tmp_path / "slots")) == 4


def test_10_the_service_user_can_write_where_it_must_and_others_cannot_read_keys():
    # pytest keeps its temporary folders closed to other users; this test needs an open one.
    tmp_path = pathlib.Path(tempfile.mkdtemp(dir="/tmp"))
    os.chmod(tmp_path, 0o755)
    make_mounts(tmp_path, "cell")
    assert run(settings("cell", 1), str(tmp_path), ALWAYS) == 0
    write = "import sys; open(sys.argv[1], 'w').close()"
    target = str(tmp_path / "keys/private/portal/probe")
    assert subprocess.run([sys.executable, "-c", write, target], user=UID, group=GID).returncode == 0
    listing = "import os, sys; os.listdir(sys.argv[1])"
    private = str(tmp_path / "keys/private")
    assert subprocess.run([sys.executable, "-c", listing, private], user=UID, group=GID).returncode == 0
    refused = subprocess.run([sys.executable, "-c", listing, private], user=20002, group=20002, capture_output=True)
    assert refused.returncode != 0


def test_11_the_job_as_a_process_reports_a_missing_volume_with_exit_2():
    # In the build nothing is mounted at /vol, so the real entry point must refuse.
    result = run_job(GLOBAL_ENV)
    assert result.returncode == EXIT_BAD_SETTINGS == 2
    assert "No volume is mounted at /vol/models" in result.stderr


# ---- what it must refuse

def test_20_a_missing_mount_is_refused_and_nothing_is_made(tmp_path):
    os.mkdir(tmp_path / "models")  # global-ref is missing
    assert run(settings("global"), str(tmp_path), ALWAYS) == EXIT_BAD_SETTINGS
    assert os.listdir(tmp_path / "models") == []


def test_21_a_plain_folder_instead_of_a_volume_is_refused(tmp_path):
    make_mounts(tmp_path, "global")
    with pytest.raises(MountError, match="not a volume"):
        check_mounts(str(tmp_path), layout.mounts("global"))  # the real os.path.ismount


def test_22_a_link_in_the_place_of_a_folder_is_refused_and_not_followed(tmp_path):
    make_mounts(tmp_path, "cell")
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, tmp_path / "keys/private")
    with pytest.raises(PrepareError, match="is a link"):
        prepare(str(tmp_path), cell_folders(1))
    assert os.lstat(outside).st_uid == 0  # the target of the link was not given away
    assert os.listdir(outside) == []


def test_23_a_link_in_the_place_of_a_mount_point_is_refused(tmp_path):
    make_mounts(tmp_path, "global")
    os.rmdir(tmp_path / "models")
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, tmp_path / "models")
    with pytest.raises(MountError, match="No volume is mounted"):
        check_mounts(str(tmp_path), layout.mounts("global"), ALWAYS)


def test_24_a_file_in_the_place_of_a_folder_is_refused_and_kept(tmp_path):
    make_mounts(tmp_path, "cell")
    (tmp_path / "status").rmdir()
    (tmp_path / "status").mkdir()
    blocker = tmp_path / "keys/public"
    blocker.write_text("not a folder\n", encoding="ascii")
    assert run(settings("cell", 1), str(tmp_path), ALWAYS) == EXIT_NOT_PREPARED == 1
    assert blocker.read_text(encoding="ascii") == "not a folder\n"


def test_25_not_root_is_refused_with_a_plain_message():
    # An open folder stands in for /vol, so that the service user gets as far as the root check.
    tmp_path = pathlib.Path(tempfile.mkdtemp(dir="/tmp"))
    os.chmod(tmp_path, 0o755)
    make_mounts(tmp_path, "global")
    program = (
        "import sys; from app.__main__ import Settings, run; "
        "sys.exit(run(Settings(ifp_cell='global', ifp_region='GLOBAL', ifp_service='volumes-init', "
        "volumes_init_scope='global'), sys.argv[1], lambda path: True))"
    )
    result = subprocess.run([sys.executable, "-c", program, str(tmp_path)], cwd="/app", user=UID, group=UID,
                            env={"PATH": os.environ["PATH"], "HOME": "/tmp"}, capture_output=True, text=True)
    assert result.returncode == EXIT_NOT_PREPARED
    assert "must run as root" in result.stderr
    assert "CHOWN, DAC_OVERRIDE and FOWNER" in result.stderr


def test_26_missing_capabilities_give_the_same_plain_message(tmp_path, monkeypatch):
    make_mounts(tmp_path, "global")

    def no_chown(*args, **kwargs):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(os, "chown", no_chown)
    with pytest.raises(PrepareError, match="CHOWN, DAC_OVERRIDE and FOWNER"):
        prepare(str(tmp_path), layout.folders("global"))


@pytest.mark.parametrize(
    "change, word",
    [
        ({"VOLUMES_INIT_SCOPE": ""}, "VOLUMES_INIT_SCOPE"),
        ({"VOLUMES_INIT_SCOPE": "everything"}, "VOLUMES_INIT_SCOPE"),
        ({"VOLUMES_INIT_GRAPH_SLOTS": "-1"}, "VOLUMES_INIT_GRAPH_SLOTS"),
        ({"VOLUMES_INIT_GRAPH_SLOTS": "100"}, "VOLUMES_INIT_GRAPH_SLOTS"),
        ({"VOLUMES_INIT_GRAPH_SLOTS": "ten"}, "VOLUMES_INIT_GRAPH_SLOTS"),
        ({"VOLUMES_INIT_GRAPH_SLOTS": "../3"}, "VOLUMES_INIT_GRAPH_SLOTS"),
        ({"IFP_SERVICE": "keys-init"}, "IFP_SERVICE"),
        ({"IFP_CELL": "global", "IFP_REGION": "GLOBAL"}, "IFP_CELL"),
    ],
)
def test_27_wrong_settings_stop_the_job_before_it_touches_anything(change, word):
    environment = dict(CELL_ENV)
    environment.update(change)
    result = run_job(environment)
    assert result.returncode == EXIT_BAD_SETTINGS
    assert word in result.stderr
    assert "cannot start" in result.stderr


def test_27b_the_slot_count_defaults_to_ten_and_the_owner_to_10001():
    made = Settings(ifp_cell="eu", ifp_region="EU", ifp_service="volumes-init", volumes_init_scope="cell")
    assert (made.volumes_init_graph_slots, made.volumes_init_uid, made.volumes_init_gid) == (10, 10001, 10001)
    assert not hasattr(made, "volumes_init_slots")  # the Ontop slot folders went in branch 54


def test_28_scope_global_in_a_cell_is_refused():
    environment = dict(GLOBAL_ENV)
    environment.update({"IFP_CELL": "eu", "IFP_REGION": "EU"})
    result = run_job(environment)
    assert result.returncode == EXIT_BAD_SETTINGS
    assert "IFP_CELL" in result.stderr


# ------------------------------------------------------------------ drawing 07 (branch 44)


def test_30_the_neo4j_slot_folders_are_made_for_the_neo4j_pool(tmp_path):
    """topology.md 9.4: volumes-init makes neo4j-slot-<nn>/ in <cell>-slots and gives them to
    10001, mode 0750; a Neo4j slot mounts its sub-path read-only. <cell>-slots holds nothing else."""
    make_mounts(tmp_path, "cell")
    chosen = Settings(ifp_cell="eu", ifp_region="EU", ifp_service="volumes-init", volumes_init_scope="cell",
                      volumes_init_graph_slots=2)
    assert run(chosen, str(tmp_path), ALWAYS) == 0
    assert sorted(os.listdir(tmp_path / "slots")) == ["neo4j-slot-01", "neo4j-slot-02"]
    found = tree(tmp_path)
    assert found["slots/neo4j-slot-02"] == ("dir", 0o750, UID, GID)


@pytest.mark.parametrize("value", [-1, 100])
def test_30_a_neo4j_pool_size_out_of_range_is_refused(value):
    with pytest.raises(Exception):
        Settings(ifp_cell="eu", ifp_region="EU", ifp_service="volumes-init", volumes_init_scope="cell",
                 volumes_init_graph_slots=value)


def test_the_steward_copies_get_their_two_instance_folders(tmp_path):
    """api/jobs.md 2 (branch 53, default start): /vol/steward-ro-copy and /vol/steward-allwalls-copy
    with a/ and b/, mode 0750, so the loaders and the four steward instances find their sub-paths."""
    paths = {folder.path: folder.mode for folder in cell_folders(2)}
    for copy in ("steward-ro-copy", "steward-allwalls-copy"):
        for path in (copy, f"{copy}/a", f"{copy}/b"):
            assert paths[path] == 0o750, path
    assert {"steward-ro-copy", "steward-allwalls-copy"} <= set(layout.mounts("cell"))
