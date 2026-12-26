"""Cases of keys-init. The numbers in the test names are the case numbers of TESTPLAN.md.

The case ids of docs/test-plans/job-keys-init.md that these tests hold (the plan numbers its
cases on its own, so a number here is not the plan's number):

    JKI-01  test_01 (every file of the contract), test_02 (private files owner-only)
    JKI-02  test_10 (a second run replaces nothing)
    JKI-03  test_03 (each private half signs what its public half verifies), test_04 (every
            key differs, so no other service's public half belongs to it), test_34 (a
            signature does not verify with another service's public half; branch 55)
    JKI-04  test_33 (a run killed half-way leaves no half key under a final name; the next
            run makes the missing ones; branch 55)
    JKI-05  test_32 (no key material in messages or logs)
    JKI-06  in its L1 form: test_15 (two cells share no key)
"""

import base64
import hashlib
import json
import os
import stat
import subprocess
import sys

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key as generate_rsa

from app import make, plan
from app.__main__ import EXIT_INCONSISTENT, EXIT_VOLUME

ENV = {"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "keys-init"}
IDENTITIES = plan.load_identities()  # the generated list baked into the image
SYSTEMS = plan.listed_systems(IDENTITIES)


def prepare_volume(root, extra_private=()):
    """What volumes-init does before this job: the folders, owned by this user."""
    os.makedirs(os.path.join(root, "private"), mode=0o700, exist_ok=True)
    for identity in (*IDENTITIES, *extra_private):
        os.makedirs(os.path.join(root, "private", identity), mode=0o700, exist_ok=True)
    for use in plan.USES:
        os.makedirs(os.path.join(root, "public", use), mode=0o755, exist_ok=True)


def files(root):
    """relative path -> (mode, sha256) of every file under root."""
    found = {}
    for folder, _, names in os.walk(root):
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
            found[os.path.relpath(path, root)] = (stat.S_IMODE(os.lstat(path).st_mode), digest)
    return found


def read(root, relative):
    with open(os.path.join(root, relative), "rb") as handle:
        return handle.read()


def remove(root, relative):
    os.unlink(os.path.join(root, relative))


def put(root, relative, data, mode=0o400):
    path = os.path.join(root, relative)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


@pytest.fixture
def keys(tmp_path):
    root = tmp_path / "keys"
    root.mkdir()
    prepare_volume(str(root))
    return str(root)


@pytest.fixture
def made(keys):
    make.ensure_all("eu", keys)
    return keys


def run_job(env):
    environment = {"PATH": os.environ["PATH"], "HOME": "/tmp"}
    environment.update(env)
    return subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=environment, capture_output=True, text=True)


# ---- what it must do

def test_01_every_file_of_the_contract_is_made_and_nothing_else(made):
    identities = plan.assertion_identities(IDENTITIES, SYSTEMS)
    assert len(identities) == 27 and set(identities) == set(IDENTITIES)
    wanted = {f"private/{identity}/assertion.key" for identity in identities}
    wanted |= {f"public/assertion/{identity}.pub" for identity in identities}
    wanted |= {"private/session-service/session.key", "public/session/session-service.pub"}
    for identity in ("query-api", "steward-query", "systems-query", "xregion-query"):
        wanted |= {f"private/{identity}/envelope.key", f"public/envelope/{identity}.pub"}
    wanted |= {
        "private/audit-service/chain.key",
        "private/audit-service/content-hash.key",
        "private/audit-service/payload-master.key",
        "private/ask-service/question-hash.key",
        "private/llm-gateway/question-hash.key",
        "private/portal/django-secret.key",
        "private/portal/token-enc.key",
        "public/keys.json",
    }
    assert set(files(made)) == wanted
    assert len(wanted) == 72


def test_02_private_files_are_0400_and_public_files_0444(made):
    for relative, (mode, _) in files(made).items():
        assert mode == (0o400 if relative.startswith("private/") else 0o444), relative
    assert stat.S_IMODE(os.lstat(os.path.join(made, "private")).st_mode) == 0o700
    assert stat.S_IMODE(os.lstat(os.path.join(made, "private/portal")).st_mode) == 0o700


def test_03_a_private_key_is_ed25519_pkcs8_pem_and_its_public_file_matches(made):
    for pair in plan.key_pairs(IDENTITIES, SYSTEMS):
        private_pem = read(made, pair.private_path)
        assert private_pem.startswith(b"-----BEGIN PRIVATE KEY-----\n")
        private = serialization.load_pem_private_key(private_pem, password=None)
        assert isinstance(private, Ed25519PrivateKey)
        public_pem = read(made, pair.public_path)
        assert public_pem.startswith(b"-----BEGIN PUBLIC KEY-----\n")
        public = serialization.load_pem_public_key(public_pem)
        assert isinstance(public, Ed25519PublicKey)
        public.verify(private.sign(b"check"), b"check")  # raises if they do not belong together


def test_04_every_key_is_different(made):
    private = [read(made, pair.private_path) for pair in plan.key_pairs(IDENTITIES, SYSTEMS)]
    assert len(set(private)) == len(private) == 32


def test_05_symmetric_secrets_are_32_bytes_as_base64url_on_one_line(made):
    for name in ("audit-service/chain.key", "audit-service/content-hash.key", "audit-service/payload-master.key",
                 "ask-service/question-hash.key", "llm-gateway/question-hash.key", "portal/token-enc.key"):
        data = read(made, f"private/{name}")
        assert data.endswith(b"\n") and data.count(b"\n") == 1
        text = data.strip()
        assert len(text) == 43 and b"=" not in text  # base64url without padding (tokens.md)
        assert len(base64.urlsafe_b64decode(text + b"=")) == 32
    values = {read(made, f"private/audit-service/{name}.key") for name in ("chain", "content-hash", "payload-master")}
    assert len(values) == 3


def test_06_the_question_hash_key_is_the_same_in_ask_service_and_llm_gateway(made):
    assert read(made, "private/ask-service/question-hash.key") == read(made, "private/llm-gateway/question-hash.key")


def test_07_the_django_secret_is_64_characters(made):
    text = read(made, "private/portal/django-secret.key").decode("ascii")
    assert text.endswith("\n") and len(text.strip()) == 64
    assert len(set(text.strip())) > 20


def test_08_the_index_lists_every_public_key_with_the_fixed_kid_form(made):
    index = json.loads(read(made, "public/keys.json"))
    assert index["cell"] == "eu"
    assert len(index["keys"]) == 32
    for entry in index["keys"]:
        assert set(entry) == {"kid", "use", "identity", "file"}
        assert entry["kid"] == f"eu.{entry['identity']}.{entry['use']}"
        assert entry["file"] == f"{entry['use']}/{entry['identity']}.pub"
        assert os.path.isfile(os.path.join(made, "public", entry["file"]))
    kids = [entry["kid"] for entry in index["keys"]]
    assert len(set(kids)) == 32
    assert kids == sorted(kids)  # sorted by kid (api/jobs.md, section 3)
    for kid in ("eu.ask-service.assertion", "eu.session-service.session", "eu.query-api.envelope",
                "eu.sys-sample-dashboard.assertion", "eu.wall-tests.assertion", "eu.xregion-broker.assertion"):
        assert kid in kids
    by_use = {use: sum(1 for entry in index["keys"] if entry["use"] == use) for use in plan.USES}
    assert by_use == {"assertion": 27, "session": 1, "envelope": 4}


def test_09_the_cell_name_is_part_of_every_kid(keys):
    make.ensure_all("us", keys)
    index = json.loads(read(keys, "public/keys.json"))
    assert index["cell"] == "us"
    assert all(entry["kid"].startswith("us.") for entry in index["keys"])


def test_10_a_second_run_replaces_nothing(made):
    before = files(made)
    times = {relative: os.lstat(os.path.join(made, relative)).st_mtime_ns for relative in before}
    outcome = make.ensure_all("eu", made)
    assert outcome.created == [] and outcome.index_written is False
    assert files(made) == before
    assert {relative: os.lstat(os.path.join(made, relative)).st_mtime_ns for relative in before} == times


def test_11_only_what_is_missing_is_made(made):
    before = files(made)
    remove(made, "private/portal/token-enc.key")
    remove(made, "private/wall-tests/assertion.key")
    remove(made, "public/assertion/wall-tests.pub")
    outcome = make.ensure_all("eu", made)
    assert sorted(outcome.created) == [
        "private/portal/token-enc.key", "private/wall-tests/assertion.key", "public/assertion/wall-tests.pub",
    ]
    after = files(made)
    assert set(after) == set(before)
    changed = {relative for relative in before if before[relative] != after[relative]}
    assert changed == set(outcome.created)  # keys.json has the same content: it was not written again


def test_12_a_missing_public_file_is_made_again_from_its_private_key(made):
    before = read(made, "public/envelope/query-api.pub")
    remove(made, "public/envelope/query-api.pub")
    outcome = make.ensure_all("eu", made)
    assert outcome.created == ["public/envelope/query-api.pub"]
    assert read(made, "public/envelope/query-api.pub") == before


def test_13_a_missing_copy_of_the_question_hash_key_gets_the_value_of_the_other(made):
    value = read(made, "private/ask-service/question-hash.key")
    remove(made, "private/llm-gateway/question-hash.key")
    make.ensure_all("eu", made)
    assert read(made, "private/llm-gateway/question-hash.key") == value
    remove(made, "private/ask-service/question-hash.key")
    make.ensure_all("eu", made)
    assert read(made, "private/ask-service/question-hash.key") == value


def test_14_a_missing_index_is_written_again(made):
    before = read(made, "public/keys.json")
    remove(made, "public/keys.json")
    outcome = make.ensure_all("eu", made)
    assert outcome.index_written and outcome.created == []
    assert read(made, "public/keys.json") == before


def test_15_two_cells_share_no_key(tmp_path):
    eu, us = tmp_path / "eu", tmp_path / "us"
    eu.mkdir(), us.mkdir()
    prepare_volume(str(eu)), prepare_volume(str(us))
    make.ensure_all("eu", str(eu))
    make.ensure_all("us", str(us))
    eu_files, us_files = files(eu), files(us)
    assert set(eu_files) == set(us_files)
    assert not any(eu_files[relative][1] == us_files[relative][1] for relative in eu_files)


def test_16_folders_made_by_volumes_init_are_enough_and_this_job_makes_none(tmp_path):
    import volumes_init_layout as layout  # copied into the test stage by the Dockerfile

    assert layout.load_identities() == IDENTITIES  # both images hold the same generated list
    assert set(layout.PUBLIC_KEY_FOLDERS) == set(plan.USES)
    root = str(tmp_path / "volume")
    os.mkdir(root)
    for folder in layout.folders("cell", IDENTITIES):
        if folder.path.startswith("keys/"):
            os.makedirs(os.path.join(root, folder.path[len("keys/"):]), mode=folder.mode, exist_ok=True)
    make.ensure_all("eu", root)
    assert set(os.listdir(os.path.join(root, "private"))) == set(IDENTITIES)


def test_16b_a_folder_volumes_init_should_have_made_is_not_made_here(tmp_path):
    root = str(tmp_path / "bare")
    os.mkdir(root)
    with pytest.raises(make.VolumeError, match="volumes-init"):
        make.ensure_all("eu", root)
    assert os.listdir(root) == []
    prepare_volume(root)
    os.rmdir(os.path.join(root, "private/portal"))
    with pytest.raises(make.VolumeError, match="private/portal is missing"):
        make.ensure_all("eu", root)
    assert not os.path.exists(os.path.join(root, "public/keys.json"))


def test_17_an_outside_system_with_its_own_public_key_gets_no_private_key(keys, tmp_path):
    own = Ed25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    systems = tmp_path / "systems"
    (systems / "acme-desk").mkdir(parents=True)
    (systems / "acme-desk" / "public_key.pem").write_bytes(own)
    (systems / "sample-dashboard").mkdir()  # no public_key.pem: the pair is made here
    (systems / "ABOUT.txt").write_text("not a system\n", encoding="ascii")
    make.ensure_all("eu", keys, str(systems))
    assert read(keys, "public/assertion/sys-acme-desk.pub") == own
    assert not os.path.exists(os.path.join(keys, "private/sys-acme-desk"))
    assert os.path.isfile(os.path.join(keys, "private/sys-sample-dashboard/assertion.key"))
    kids = [entry["kid"] for entry in json.loads(read(keys, "public/keys.json"))["keys"]]
    assert "eu.sys-acme-desk.assertion" in kids and "eu.sys-sample-dashboard.assertion" in kids
    assert make.ensure_all("eu", keys, str(systems)).created == []


def test_18_the_job_runs_as_a_process_and_logs_counts_only(tmp_path):
    result = run_job(ENV)
    # /keys does not exist in the build: the real entry point must refuse, with exit 2.
    assert result.returncode == EXIT_VOLUME == 2
    assert "No volume is mounted at /keys" in result.stderr
    log = json.loads(result.stdout.strip().splitlines()[-1])
    assert log["event"] == "keys_volume_not_usable" and log["detail"] == {}
    # With a prepared volume: exit 0 and one log line with counts only.
    root = str(tmp_path / "keys")
    os.mkdir(root)
    prepare_volume(root)
    result = run_job({**ENV, "KEYS_DIR": root})
    assert result.returncode == 0, result.stderr
    log = json.loads(result.stdout.strip().splitlines()[-1])
    assert log["event"] == "keys_ready" and log["detail"] == {"present": 0, "created": 71}
    result = run_job({**ENV, "KEYS_DIR": root})
    log = json.loads(result.stdout.strip().splitlines()[-1])
    assert log["detail"] == {"present": 71, "created": 0}


def test_19_the_image_holds_no_key_and_only_the_placeholder_systems_folder():
    assert not os.path.exists("/keys")
    for folder, _, names in os.walk("/app"):
        for name in names:
            assert not name.endswith((".key", ".pem", ".pub")), os.path.join(folder, name)


def test_19b_exit_code_1_means_inconsistent_and_nothing_changed(made):
    from app.__main__ import Settings, run

    remove(made, "private/query-api/envelope.key")
    before = files(made)
    settings = Settings(ifp_cell="eu", ifp_region="EU", ifp_service="keys-init", keys_dir=made)
    assert run(settings, None) == EXIT_INCONSISTENT == 1
    assert files(made) == before


# ---- what it must refuse

def test_20_an_existing_private_key_is_never_replaced_even_if_it_is_not_a_key(made):
    os.chmod(os.path.join(made, "private/portal/assertion.key"), 0o600)
    put(made, "private/portal/assertion.key", b"this is not a key\n")
    with pytest.raises(make.KeysError, match="is not an Ed25519 private key"):
        make.ensure_all("eu", made)
    assert read(made, "private/portal/assertion.key") == b"this is not a key\n"


def test_21_a_key_of_another_kind_is_refused(keys):
    rsa = generate_rsa(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    put(keys, "private/portal/assertion.key", rsa)
    with pytest.raises(make.KeysError, match="is not an Ed25519 private key"):
        make.ensure_all("eu", keys)
    assert read(keys, "private/portal/assertion.key") == rsa


def test_22_a_public_key_that_does_not_belong_to_its_private_key_is_refused(made):
    other = read(made, "public/assertion/portal.pub")
    os.chmod(os.path.join(made, "public/assertion/ask-service.pub"), 0o644)
    put(made, "public/assertion/ask-service.pub", other, 0o444)
    before = files(made)
    with pytest.raises(make.KeysError, match="does not belong to"):
        make.ensure_all("eu", made)
    assert files(made) == before


def test_23_a_public_key_without_its_private_key_is_refused(made):
    remove(made, "private/query-api/envelope.key")
    before = files(made)
    with pytest.raises(make.KeysError, match="its private key .* is missing"):
        make.ensure_all("eu", made)
    assert files(made) == before


def _orphan_public_key(root):
    key = Ed25519PrivateKey.generate().public_key()
    pem = key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    put(root, "public/assertion/query-api.pub", pem, 0o444)


def _bad_last_secret(root):
    last = plan.secrets()[-1]
    put(root, last.path, b"short\n")


def _link_for_a_key(root):
    last = plan.key_pairs(IDENTITIES, SYSTEMS)[-1]
    os.symlink("/nowhere", os.path.join(root, last.private_path))


@pytest.mark.parametrize("spoil", [_orphan_public_key, _bad_last_secret, _link_for_a_key])
def test_23b_a_refused_volume_that_is_nearly_empty_gets_no_file(keys, spoil):
    """The checks come before the first write: one bad file among many missing ones means
    exit 1 and not one new file (docs/contracts/api/jobs.md, section 3)."""
    spoil(keys)
    before = None if spoil is _link_for_a_key else files(keys)   # a link to nowhere has no bytes
    listing = sorted(os.path.join(folder, name) for folder, _, names in os.walk(keys) for name in names)
    with pytest.raises(make.KeysError) as caught:
        make.ensure_all("eu", keys)
    assert not isinstance(caught.value, make.VolumeError)
    after = sorted(os.path.join(folder, name) for folder, _, names in os.walk(keys) for name in names)
    assert after == listing, "a file was made in a volume that was refused"
    if before is not None:
        assert files(keys) == before
    result = run_job({**ENV, "KEYS_DIR": keys})
    assert result.returncode == EXIT_INCONSISTENT
    assert sorted(os.path.join(folder, name) for folder, _, names in os.walk(keys) for name in names) == listing


def test_24_two_different_question_hash_keys_are_refused(made):
    other = base64.urlsafe_b64encode(os.urandom(32)) + b"\n"
    os.chmod(os.path.join(made, "private/llm-gateway/question-hash.key"), 0o600)
    put(made, "private/llm-gateway/question-hash.key", other)
    with pytest.raises(make.KeysError, match="must hold the same value"):
        make.ensure_all("eu", made)
    assert read(made, "private/llm-gateway/question-hash.key") == other


@pytest.mark.parametrize("data", [b"", b"short\n", base64.urlsafe_b64encode(os.urandom(16)) + b"\n", b"!" * 43 + b"\n"])
def test_25_a_secret_of_the_wrong_size_is_refused_and_kept(made, data):
    os.chmod(os.path.join(made, "private/audit-service/chain.key"), 0o600)
    put(made, "private/audit-service/chain.key", data)
    with pytest.raises(make.KeysError, match="does not hold 32 bytes"):
        make.ensure_all("eu", made)
    assert read(made, "private/audit-service/chain.key") == data


def test_26_a_link_in_the_place_of_a_key_is_refused_and_not_followed(keys, tmp_path):
    outside = tmp_path / "outside.key"
    os.symlink(outside, os.path.join(keys, "private/portal/assertion.key"))
    with pytest.raises(make.KeysError, match="is not a plain file"):
        make.ensure_all("eu", keys)
    assert not outside.exists()


def test_27_an_outside_system_key_that_is_not_ed25519_is_refused(keys, tmp_path):
    systems = tmp_path / "systems"
    (systems / "acme-desk").mkdir(parents=True)
    (systems / "acme-desk" / "public_key.pem").write_bytes(b"-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n")
    with pytest.raises(make.KeysError, match="is not an Ed25519 public key"):
        make.ensure_all("eu", keys, str(systems))
    assert not os.path.exists(os.path.join(keys, "public/keys.json"))


def test_28_an_outside_system_key_never_replaces_a_key_already_there(keys, tmp_path):
    def pem():
        return Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )

    systems = tmp_path / "systems"
    (systems / "acme-desk").mkdir(parents=True)
    first = pem()
    (systems / "acme-desk" / "public_key.pem").write_bytes(first)
    make.ensure_all("eu", keys, str(systems))
    (systems / "acme-desk" / "public_key.pem").write_bytes(pem())
    with pytest.raises(make.KeysError, match="A key is never replaced"):
        make.ensure_all("eu", keys, str(systems))
    assert read(keys, "public/assertion/sys-acme-desk.pub") == first


def test_29_a_wrong_system_folder_name_is_refused(keys, tmp_path):
    systems = tmp_path / "systems"
    (systems / "Bad Name").mkdir(parents=True)
    with pytest.raises(make.KeysError, match="a system name is"):
        make.ensure_all("eu", keys, str(systems))


def test_30_a_volume_that_is_not_writable_gives_a_plain_message(keys):
    target = os.path.join(keys, "private/portal")
    os.chmod(target, 0o555)
    try:
        with pytest.raises(make.VolumeError, match="Not allowed to write"):
            make.ensure_all("eu", keys)
    finally:
        os.chmod(target, 0o700)


@pytest.mark.parametrize(
    "change, word",
    [
        ({"IFP_CELL": "global", "IFP_REGION": "GLOBAL"}, "IFP_CELL"),
        ({"IFP_CELL": ""}, "IFP_CELL"),
        ({"IFP_CELL": "mars", "IFP_REGION": "MARS"}, "IFP_CELL"),
        ({"IFP_SERVICE": "volumes-init"}, "IFP_SERVICE"),
        ({"IFP_REGION": "US"}, "IFP_REGION"),
    ],
)
def test_31_wrong_settings_stop_the_job(change, word):
    environment = dict(ENV)
    environment.update(change)
    result = run_job(environment)
    assert result.returncode == 1
    assert word in result.stderr and "cannot start" in result.stderr


def test_32_no_key_material_in_messages_or_logs(made, capsys):
    from app.__main__ import Settings, run

    os.chmod(os.path.join(made, "private/audit-service/chain.key"), 0o600)
    secret = base64.urlsafe_b64encode(os.urandom(16)) + b"\n"
    put(made, "private/audit-service/chain.key", secret)
    settings = Settings(ifp_cell="eu", ifp_region="EU", ifp_service="keys-init", keys_dir=made)
    assert run(settings, None) == EXIT_INCONSISTENT
    captured = capsys.readouterr()
    text = captured.out + captured.err
    assert secret.decode().strip() not in text
    for relative in ("private/portal/django-secret.key", "private/portal/token-enc.key"):
        assert read(made, relative).decode().strip() not in text


# ---- from branch 55: a run killed half-way (JKI-04) and the other half of JKI-03

class Killed(BaseException):
    """What SIGKILL does to the job: it stops between two system calls, and no `finally` runs."""


@pytest.mark.parametrize("kill_at", [20, 21])  # before a private key is linked; between a private and its public
def test_33_a_run_killed_half_way_leaves_no_half_key_under_a_final_name_and_the_next_run_completes_it(
        keys, tmp_path, monkeypatch, kill_at):
    real_link, real_unlink = os.link, os.unlink
    linked, killed = [], []

    def link_then_die(source, target):
        if len(linked) == kill_at:
            # the kill falls in the middle of a write: half the bytes under a temporary name
            folder, name = os.path.split(target)
            with open(source, "rb") as handle:
                half = handle.read()[:20]
            put(folder, f".{name}.0000000000000000.tmp", half, mode=0o400)
            killed.append(target)
            raise Killed()
        real_link(source, target)
        linked.append(os.path.relpath(target, keys).replace(os.sep, "/"))

    monkeypatch.setattr(make.os, "link", link_then_die)
    # a killed process cleans nothing up: its last temporary file stays
    monkeypatch.setattr(make.os, "unlink", lambda path: None if killed else real_unlink(path))
    with pytest.raises(Killed):
        make.ensure_all("eu", keys)
    monkeypatch.undo()

    def final_names():
        return {name for name in files(keys) if not os.path.basename(name).startswith(".")}

    # Under a final name there are only the files that were linked, each one whole.
    after_kill = files(keys)
    assert final_names() == set(linked) and len(linked) == kill_at
    for relative in final_names():
        data = read(keys, relative)
        if relative.endswith(".key"):
            assert isinstance(serialization.load_pem_private_key(data, password=None), Ed25519PrivateKey)
        else:
            assert isinstance(serialization.load_pem_public_key(data), Ed25519PublicKey)
    leftovers = set(after_kill) - final_names()
    assert len(leftovers) == 2  # the whole key whose link was cut off and the half one
    assert all(os.path.basename(n).startswith(".") and n.endswith(".tmp") for n in leftovers)

    # The next run keeps what is there, makes what is missing, and the volume is complete.
    make.ensure_all("eu", keys)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    prepare_volume(str(fresh))
    make.ensure_all("eu", str(fresh))
    assert final_names() == set(files(str(fresh)))
    for relative in linked:
        assert files(keys)[relative] == after_kill[relative]
    for pair in plan.key_pairs(IDENTITIES, SYSTEMS):
        private = serialization.load_pem_private_key(read(keys, pair.private_path), password=None)
        serialization.load_pem_public_key(read(keys, pair.public_path)).verify(private.sign(b"check"), b"check")


def test_34_a_signature_does_not_verify_with_another_services_public_key(made):
    pairs = plan.key_pairs(IDENTITIES, SYSTEMS)
    assert len(pairs) == 32
    for pair, other in zip(pairs, pairs[1:] + pairs[:1]):
        private = serialization.load_pem_private_key(read(made, pair.private_path), password=None)
        signature = private.sign(b"check")
        serialization.load_pem_public_key(read(made, pair.public_path)).verify(signature, b"check")
        with pytest.raises(InvalidSignature):
            serialization.load_pem_public_key(read(made, other.public_path)).verify(signature, b"check")
