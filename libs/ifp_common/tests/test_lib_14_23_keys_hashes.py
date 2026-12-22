"""Key files and keyed hashes: test plan cases LIB-14 and LIB-23, and the refusals of
ifp_common.keys (file modes, base64url without padding, a wrong file)."""

import base64
import hashlib
import json
import os

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa

from conftest import KeyVolume, private_pem, public_pem, write_file
from ifp_common import _b64, hashes, keys
from ifp_common.errors import IfpError
from ifp_common.keys import KeyFileError, KeySet

KEY_A = bytes(range(32))
KEY_B = bytes(range(1, 33))


def b64(data: bytes) -> bytes:
    return base64.urlsafe_b64encode(data).rstrip(b"=")


# ---------------------------------------------------------------- LIB-14 keyed hashes


def test_lib_14_two_keys_and_the_plain_hash_give_three_different_values():
    text = "yes".encode("utf-8")
    with_a = hashes.keyed_hash(KEY_A, text)
    with_b = hashes.keyed_hash(KEY_B, text)
    plain_b64 = _b64.encode(hashlib.sha256(text).digest())
    plain_hex = hashlib.sha256(text).hexdigest()
    assert len({with_a, with_b, plain_b64}) == 3
    assert plain_hex not in (with_a, with_b)
    assert len(with_a) == 43 and "=" not in with_a  # base64url without padding


def test_lib_14_the_helper_never_returns_the_plain_hash_and_refuses_a_weak_key():
    text = b"short"
    plain = hashlib.sha256(text).digest()
    for key in (b"", b"k", bytes(31)):
        with pytest.raises(ValueError):
            hashes.keyed_hash(key, text)
    with pytest.raises(TypeError):
        hashes.keyed_hash("a text is not a key" * 3, text)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        hashes.keyed_hash(KEY_A, "text, not bytes")  # type: ignore[arg-type]
    # Even an all-zero key of full length does not give the plain hash.
    assert _b64.decode(hashes.keyed_hash(bytes(32), text)) != plain
    assert keys.keyed_hash is hashes.keyed_hash  # the name tokens.md, 8.4, gives


def test_lib_14_keyed_hash_is_hmac_sha256_known_answer():
    # RFC 4231, test case 2, with the key padded to the 32 bytes this helper demands.
    import hmac

    key = b"Jefe" + bytes(28)
    data = b"what do ya want for nothing?"
    assert _b64.decode(hashes.keyed_hash(key, data)) == hmac.new(key, data, hashlib.sha256).digest()


def test_question_hash_normalises_and_trims():
    composed = "Caf\u00e9 holdings?"
    decomposed = "Cafe\u0301 holdings?"
    first = hashes.question_hash(KEY_A, composed)
    assert hashes.question_hash(KEY_A, decomposed) == first  # Unicode NFC
    assert hashes.question_hash(KEY_A, "  \t" + composed + "\n ") == first  # trimmed
    assert hashes.question_hash(KEY_A, composed.upper()) != first
    assert hashes.question_hash(KEY_B, composed) != first
    assert first == hashes.keyed_hash(KEY_A, composed.encode("utf-8"))
    from ifp_common import session

    assert session.question_hash is hashes.question_hash  # the name tokens.md, 8.8, gives


def test_text_that_is_not_valid_unicode_has_no_hash():
    """Half of a surrogate pair can arrive in JSON. It has no UTF-8 form: a plain ValueError,
    whose message does not repeat the text."""
    for call in (lambda: hashes.question_hash(KEY_A, "holdings\ud800?"), lambda: hashes.person_ref(KEY_A, "7d0c\udfff")):
        with pytest.raises(ValueError) as error:
            call()
        assert type(error.value) is ValueError and "valid Unicode" in str(error.value)
        assert "7d0c" not in str(error.value) and "holdings" not in str(error.value)


def test_same_compares_hashes_and_refuses_everything_else():
    first = hashes.keyed_hash(KEY_A, b"x")
    assert hashes.same(first, hashes.keyed_hash(KEY_A, b"x")) is True
    assert hashes.same(first, hashes.keyed_hash(KEY_A, b"y")) is False
    assert hashes.same(first, first[:-1]) is False and hashes.same(first, first + "A") is False
    assert hashes.same(b"\x00" * 32, bytes(32)) is True and hashes.same(bytes(32), bytes(31)) is False
    assert hashes.same(bytearray(b"ab"), b"ab") is True
    assert hashes.same("caf\u00e9", "caf\u00e9") is True  # text that is not ASCII is compared too
    # two kinds, or nothing at all, are never "the same"
    for a, b in ((first, first.encode()), (None, None), (first, None), (None, first), ("", None), (5, 5),
                 ("a\ud800", "a\ud800"), ([first], [first])):
        assert hashes.same(a, b) is False
    chain = hashes.chain_hash(KEY_A, hashes.ZERO_HASH, {key: None for key in hashes.CHAIN_EVENT_KEYS})
    assert hashes.same(chain, chain.lower()) and not hashes.same(chain, chain.upper())


def test_person_ref_is_keyed_and_stable():
    sub = "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10"
    ref = hashes.person_ref(KEY_A, sub)
    assert ref == hashes.person_ref(KEY_A, sub)
    assert ref != hashes.person_ref(KEY_B, sub)
    assert sub not in ref
    assert ref == hashes.keyed_hash(KEY_A, ("person:" + sub).encode())
    for bad in ("", " x", "person:" + sub):
        with pytest.raises(ValueError):
            hashes.person_ref(KEY_A, bad)


def chain_event(seq: int) -> dict:
    event = {name: None for name in hashes.CHAIN_EVENT_KEYS}
    event.update(seq=seq, event_id="evt_" + f"{seq:032x}", event_time="2026-12-21T09:15:01Z",
                 event_type="query.opened", service="query-api", outcome="ok", fields={"surface": "rest"},
                 payload_refs=[])
    return event


def test_chain_hash_links_each_event_to_the_one_before():
    import hmac

    from ifp_common.envelope import canonical_json

    first = hashes.chain_hash(KEY_A, hashes.ZERO_HASH, chain_event(1))
    second = hashes.chain_hash(KEY_A, first, chain_event(2))  # the previous hash as 64 hex
    assert len(first) == 64 and first == first.lower()
    assert first == hmac.new(KEY_A, bytes(32) + canonical_json(chain_event(1)), hashlib.sha256).hexdigest()
    assert second == hashes.chain_hash(KEY_A, bytes.fromhex(first), chain_event(2))
    # Another previous hash, another key or a changed event give another hash.
    assert hashes.chain_hash(KEY_A, hashes.ZERO_HASH, chain_event(2)) != second
    assert hashes.chain_hash(KEY_B, first, chain_event(2)) != second
    changed = chain_event(2)
    changed["fields"] = {"surface": "mcp"}
    assert hashes.chain_hash(KEY_A, first, changed) != second


def test_chain_hash_refuses_a_wrong_event_or_previous_hash():
    event = chain_event(1)
    with pytest.raises(ValueError):
        hashes.chain_hash(KEY_A, hashes.ZERO_HASH, {**event, "extra": 1})
    with pytest.raises(ValueError):
        hashes.chain_hash(KEY_A, hashes.ZERO_HASH, {k: v for k, v in event.items() if k != "seq"})
    with pytest.raises(ValueError):
        hashes.chain_hash(KEY_A, b"short", event)
    with pytest.raises(ValueError):
        hashes.chain_hash(KEY_A, "zz" * 32, event)
    with pytest.raises(TypeError):
        hashes.chain_hash(KEY_A, hashes.ZERO_HASH, {**event, "fields": {"ratio": 0.5}})


# ---------------------------------------------------------------- base64url


def test_base64url_is_unpadded_and_strict():
    assert _b64.encode(b"\xfb\xff") == "-_8"
    assert _b64.decode("-_8") == b"\xfb\xff"
    for bad in ("-_8=", "+/8", "-_9", "a", "", "ab cd", "ab\n"):
        with pytest.raises(ValueError):
            _b64.decode(bad)


# ---------------------------------------------------------------- LIB-23 the public key set


def test_lib_23_public_keys_are_read_from_the_keys_folder(volume: KeyVolume):
    keyset = volume.keyset()
    assert keyset.cell == "eu"
    assert keyset.identities("assertion") == sorted(
        ["ask-service", "query-api", "agent-risk-m001", "sys-sample-dashboard", "wall-tests"]
    )
    assert keyset.identities("envelope") == []
    key = keyset.public_key("eu.ask-service.assertion")
    assert isinstance(key, ed25519.Ed25519PublicKey)
    signature = volume.keys[("ask-service", "assertion")].sign(b"hello")
    key.verify(signature, b"hello")
    entry, _ = keyset.find("eu.ask-service.assertion")
    assert (entry.identity, entry.use, entry.file) == ("ask-service", "assertion", "assertion/ask-service.pub")


def test_lib_23_a_key_file_replaced_by_rename_is_picked_up(volume: KeyVolume):
    keyset = volume.keyset()
    old = volume.keys[("ask-service", "assertion")]
    keyset.public_key("eu.ask-service.assertion").verify(old.sign(b"m"), b"m")

    new = ed25519.Ed25519PrivateKey.generate()
    write_file(volume.public_path("ask-service"), public_pem(new), 0o444)  # temporary name, then rename

    picked_up = keyset.public_key("eu.ask-service.assertion")
    picked_up.verify(new.sign(b"m"), b"m")  # the new key is used at once
    with pytest.raises(Exception):
        picked_up.verify(old.sign(b"m"), b"m")  # and the old one is not trusted any more


def test_lib_23_a_half_written_file_is_never_read(volume: KeyVolume):
    keyset = volume.keyset()
    old = volume.keys[("ask-service", "assertion")]
    new = ed25519.Ed25519PrivateKey.generate()
    path = volume.public_path("ask-service")

    # The writer is half-way: the temporary file holds half a key. The reader never opens it.
    half = public_pem(new)[: len(public_pem(new)) // 2]
    with open(path + ".tmp", "wb") as handle:
        handle.write(half)
    keyset.public_key("eu.ask-service.assertion").verify(old.sign(b"m"), b"m")  # still the old key

    # The writer finishes and renames: now the new key is read.
    with open(path + ".tmp", "wb") as handle:
        handle.write(public_pem(new))
    os.chmod(path + ".tmp", 0o444)
    os.replace(path + ".tmp", path)
    keyset.public_key("eu.ask-service.assertion").verify(new.sign(b"m"), b"m")


def test_lib_23_a_file_that_holds_half_a_key_is_refused_not_guessed(volume: KeyVolume, log_lines):
    keyset = volume.keyset()
    keyset.public_key("eu.ask-service.assertion")
    path = volume.public_path("ask-service")
    whole = public_pem(volume.keys[("ask-service", "assertion")])
    for broken in (whole[: len(whole) // 2], whole[:-10], b"", b"-----BEGIN PUBLIC KEY-----\n", whole + whole):
        write_file(path, broken, 0o444)
        assert keyset.find("eu.ask-service.assertion") is None
        with pytest.raises(IfpError) as refused:
            keyset.public_key("eu.ask-service.assertion")
        assert (refused.value.status, refused.value.code) == (401, "key_unknown")
    assert {line["event"] for line in log_lines()} == {"key_file_unreadable"}
    # The other keys are not affected, and a whole file is accepted again.
    keyset.public_key("eu.query-api.assertion")
    write_file(path, whole, 0o444)
    keyset.public_key("eu.ask-service.assertion")


def test_lib_23_an_unknown_key_id_makes_the_index_be_read_again_at_most_every_5_seconds(volume, monkeypatch):
    moment = {"now": 1000.0}
    monkeypatch.setattr(keys, "_monotonic", lambda: moment["now"])
    keyset = volume.keyset()
    volume.add("llm-gateway", "assertion")  # keys-init adds a key and rewrites keys.json last

    assert keyset.find("eu.llm-gateway.assertion") is None  # read less than 5 seconds ago
    moment["now"] += 4.9
    assert keyset.find("eu.llm-gateway.assertion") is None
    moment["now"] += 0.2
    assert keyset.find("eu.llm-gateway.assertion") is not None  # now the index is read again
    assert "llm-gateway" in keyset.identities("assertion")

    # A key that never existed stays unknown, and does not make the file be read every time.
    reads = {"count": 0}
    real = keys._read_plain_file

    def counting(path, **kw):
        reads["count"] += path.endswith("keys.json")
        return real(path, **kw)

    monkeypatch.setattr(keys, "_read_plain_file", counting)
    for _ in range(50):
        assert keyset.find("eu.nobody.assertion") is None
    assert reads["count"] == 0
    moment["now"] += 5.1
    assert keyset.find("eu.nobody.assertion") is None
    assert reads["count"] == 1


def test_a_bad_index_at_reread_keeps_the_old_keys(volume, monkeypatch, log_lines):
    moment = {"now": 1000.0}
    monkeypatch.setattr(keys, "_monotonic", lambda: moment["now"])
    keyset = volume.keyset()
    write_file(volume.index_path(), b'{"cell": "eu", "keys": [', 0o444)
    moment["now"] += 6
    assert keyset.find("eu.nobody.assertion") is None
    assert keyset.find("eu.ask-service.assertion") is not None
    assert "key_index_unreadable" in {line["event"] for line in log_lines()}


@pytest.mark.parametrize("kid", [
    "eu.ask-service", "ask-service", "eu.ask-service.assertion.x", "xx.ask-service.assertion",
    "eu.Ask-Service.assertion", "eu.ask-service.signing", "eu..assertion", "eu.../x.assertion", "", None, 7,
])
def test_a_malformed_key_id_is_unknown_and_reads_nothing(volume, kid):
    keyset = volume.keyset()
    assert keyset.find(kid) is None
    assert keys.parse_kid(kid) is None


def test_parse_and_make_kid():
    assert keys.parse_kid("us.query-api.envelope") == ("us", "query-api", "envelope")
    assert keys.make_kid("eu", "session-service", "session") == "eu.session-service.session"
    with pytest.raises(ValueError):
        keys.make_kid("eu", "Session Service", "session")


# ---------------------------------------------------------------- the index: a wrong file is refused


def test_the_index_of_another_cell_is_refused(tmp_path):
    us = KeyVolume(tmp_path / "us-keys", "us")
    us.add("ask-service")
    with pytest.raises(KeyFileError) as stopped:  # IFP_CELL is eu in these tests
        us.keyset()
    assert "cell us" in str(stopped.value) and "cell eu" in str(stopped.value)
    # the cell can be named instead of taken from IFP_CELL
    assert KeySet.load(us.mount("verifier-only"), cell="us").cell == "us"
    with pytest.raises(ValueError):
        KeySet.load(us.mount("verifier-only"), cell="global")


def test_the_broker_loads_the_key_sets_of_both_cells(two_cells, be_broker):
    """xregion-broker mounts <keys_dir>/<cell>/own and <keys_dir>/<cell>/public for both
    cells (api/xregion-broker.md, 5.1)."""
    be_broker(two_cells)
    keysets = keys.load_keysets()
    assert sorted(keysets) == ["eu", "us"] and keysets["eu"].cell == "eu" and keysets["us"].cell == "us"
    assert "ask-service" in keysets["us"].identities("assertion")
    assert keys.load_keysets(two_cells.broker_keys_dir)["us"].cell == "us"
    assert keys.cell_keys_dir("us").endswith("/broker-keys/us")
    with pytest.raises(ValueError):
        keys.cell_keys_dir("global")
    # its own key of one cell
    key = keys.load_private_key("assertion", keys.cell_keys_dir("us"))
    keysets["us"].public_key("us.xregion-broker.assertion").verify(key.sign(b"x"), b"x")
    with pytest.raises(Exception):
        keysets["eu"].public_key("eu.xregion-broker.assertion").verify(key.sign(b"x"), b"x")


def test_the_broker_refuses_a_cell_folder_that_holds_the_other_cell_s_index(two_cells, be_broker, tmp_path):
    """The folder named eu must hold the EU index: swapped mounts stop the start."""
    swapped = tmp_path / "swapped"
    for cell, other in (("eu", "us"), ("us", "eu")):
        os.makedirs(swapped / cell)
        os.symlink(os.path.join(two_cells.broker_keys_dir, other, "public"), swapped / cell / "public")
    be_broker(two_cells)
    with pytest.raises(KeyFileError) as stopped:
        keys.load_keysets(str(swapped))
    assert "cell us" in str(stopped.value) and "cell eu" in str(stopped.value)


@pytest.mark.parametrize("entry", [
    {"kid": "us.ask-service.assertion", "use": "assertion", "identity": "ask-service", "file": "assertion/ask-service.pub"},
    {"kid": "eu.ask-service.assertion", "use": "session", "identity": "ask-service", "file": "session/ask-service.pub"},
    {"kid": "eu.ask-service.assertion", "use": "assertion", "identity": "query-api", "file": "assertion/query-api.pub"},
    {"kid": "eu.ask-service.assertion", "use": "assertion", "identity": "ask-service", "file": "assertion/query-api.pub"},
    {"kid": "eu.ask-service.assertion", "use": "assertion", "identity": "ask-service", "file": "../private/ask-service/assertion.key"},
    {"kid": "eu.ask-service.assertion", "use": "assertion", "identity": "ask-service", "file": "/etc/passwd"},
    {"kid": "eu.ask-service.assertion", "use": "assertion", "identity": "ask-service"},
    {"kid": "eu.ask-service.assertion", "use": "assertion", "identity": "ask-service", "file": "assertion/ask-service.pub", "x": 1},
    "eu.ask-service.assertion",
])
def test_an_index_entry_that_does_not_agree_with_itself_is_refused(volume, entry):
    volume.write_index([entry])
    with pytest.raises(KeyFileError):
        volume.keyset()


@pytest.mark.parametrize("content", [
    b"", b"not json", b"[]", b'{"cell": "eu"}', b'{"cell": "eu", "keys": {}}', b'{"cell": "xx", "keys": []}',
    b'{"cell": "eu", "keys": [], "more": 1}',
])
def test_a_broken_index_is_refused(volume, content):
    write_file(volume.index_path(), content, 0o444)
    with pytest.raises(KeyFileError) as stopped:
        volume.keyset()
    assert "keys.json" in str(stopped.value)


def test_a_key_listed_twice_is_refused(volume):
    entry = {"kid": "eu.ask-service.assertion", "use": "assertion", "identity": "ask-service",
             "file": "assertion/ask-service.pub"}
    volume.write_index([entry, entry])
    with pytest.raises(KeyFileError):
        volume.keyset()


def test_a_missing_index_stops_the_start_with_the_file_name(tmp_path):
    os.makedirs(tmp_path / "empty" / "public")
    with pytest.raises(KeyFileError) as stopped:
        KeySet.load(str(tmp_path / "empty"))
    assert "keys.json" in str(stopped.value) and "missing" in str(stopped.value)
    # Raised inside a request it would be a plain 500, with no path in the body.
    assert stopped.value.status == 500 and stopped.value.code == "internal_error"
    assert "keys.json" not in stopped.value.message


def test_a_public_key_file_that_is_a_link_or_writable_by_others_is_not_used(volume, tmp_path):
    keyset = volume.keyset()
    path = volume.public_path("ask-service")

    # tokens.md, 1.4: a public file has mode 0444. Anything that lets someone write or
    # execute it, and every special bit, is refused; fewer readers do no harm.
    for mode in (0o666, 0o464, 0o644, 0o664, 0o446, 0o755, 0o555, 0o544, 0o445, 0o4444, 0o2444, 0o1444):
        os.chmod(path, mode)
        assert keyset.find("eu.ask-service.assertion") is None, oct(mode)
    for mode in (0o444, 0o440, 0o400):
        os.chmod(path, mode)
        assert keyset.find("eu.ask-service.assertion") is not None, oct(mode)
    os.chmod(path, 0o444)

    elsewhere = tmp_path / "elsewhere.pub"
    elsewhere.write_bytes(public_pem(ed25519.Ed25519PrivateKey.generate()))
    os.chmod(elsewhere, 0o444)
    os.remove(path)
    os.symlink(elsewhere, path)
    assert keyset.find("eu.ask-service.assertion") is None


def test_a_public_key_of_another_kind_is_not_used(volume):
    keyset = volume.keyset()
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rsa_public = rsa_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    write_file(volume.public_path("ask-service"), rsa_public, 0o444)
    assert keyset.find("eu.ask-service.assertion") is None
    # A private key put where a public key belongs is not used either.
    write_file(volume.public_path("query-api"), private_pem(ed25519.Ed25519PrivateKey.generate()), 0o444)
    assert keyset.find("eu.query-api.assertion") is None


# ---------------------------------------------------------------- own private keys and secrets


def test_load_private_key_reads_own_folder(volume):
    folder = volume.mount("ask-service")
    key = keys.load_private_key("assertion", folder)
    assert isinstance(key, ed25519.Ed25519PrivateKey)
    volume.keyset().public_key("eu.ask-service.assertion").verify(key.sign(b"x"), b"x")
    with pytest.raises(ValueError):
        keys.load_private_key("chain", folder)  # a secret is not a signing key
    with pytest.raises(ValueError):
        keys.load_private_key("../other/assertion", folder)


def test_load_private_key_uses_ifp_keys_dir(volume, be):
    be(volume, "query-api")
    key = keys.load_private_key("assertion")
    volume.keyset().public_key("eu.query-api.assertion").verify(key.sign(b"x"), b"x")


@pytest.mark.parametrize("mode", [0o440, 0o404, 0o444, 0o640, 0o644, 0o460, 0o406, 0o401, 0o410,
                                  0o600, 0o700, 0o500, 0o4400, 0o2400, 0o1400, 0o6400, 0o7400])
def test_a_private_key_with_any_mode_but_0400_is_refused(volume, mode):
    """tokens.md, 1.4: private files have mode 0400. Readable by others, writable or
    executable by its owner, or with a special bit: not used."""
    path = volume.private_path("ask-service")
    os.chmod(path, mode)
    with pytest.raises(KeyFileError) as stopped:
        keys.load_private_key("assertion", volume.mount("ask-service"))
    assert "0400" in str(stopped.value) and path.split("/")[-1] in str(stopped.value)
    assert f"{mode:04o}" in str(stopped.value)


def test_a_private_key_only_its_owner_can_read_is_accepted(volume):
    assert os.stat(volume.private_path("ask-service")).st_mode & 0o7777 == 0o400  # as keys-init writes it
    keys.load_private_key("assertion", volume.mount("ask-service"))


def test_a_key_file_of_another_owner_is_refused(volume, monkeypatch):
    """tokens.md, 1.4: key files belong to uid 10001. A file of anyone else is not used,
    unless it belongs to the user the process itself runs as."""
    folder = volume.mount("ask-service")
    owner = os.stat(volume.private_path("ask-service")).st_uid
    assert keys.KEY_OWNER_UID == 10001

    # Neither uid 10001 nor the user of this process owns the files: all refused.
    monkeypatch.setattr(keys, "KEY_OWNER_UID", owner + 1)
    monkeypatch.setattr(os, "geteuid", lambda: owner + 2)
    with pytest.raises(KeyFileError) as stopped:
        keys.load_private_key("assertion", folder)
    assert f"user {owner}" in str(stopped.value) and "assertion.key" in str(stopped.value)
    with pytest.raises(KeyFileError):
        KeySet.load(folder)  # the index

    # The files belong to the key owner; the reader runs as someone else (a verifier-only image).
    monkeypatch.setattr(keys, "KEY_OWNER_UID", owner)
    loaded = KeySet.load(folder)
    assert loaded.find("eu.ask-service.assertion") is not None
    assert keys.load_private_key("assertion", folder)

    # A public key file of a foreign owner appears later: not used.
    monkeypatch.setattr(keys, "KEY_OWNER_UID", owner + 1)
    write_file(volume.public_path("query-api"), public_pem(volume.keys[("query-api", "assertion")]), 0o444)
    assert loaded.find("eu.query-api.assertion") is None

    # The files belong to the user of the process (tests, a job that made them itself).
    monkeypatch.setattr(os, "geteuid", lambda: owner)
    assert loaded.find("eu.query-api.assertion") is not None


def test_a_missing_or_wrong_private_key_is_refused_with_the_file_name_and_no_content(volume):
    folder = volume.mount("ask-service")
    path = volume.private_path("ask-service")
    whole = private_pem(volume.keys[("ask-service", "assertion")])

    wrong_files = {
        "half a key": whole[: len(whole) // 2],
        "empty": b"",
        "a public key": public_pem(volume.keys[("ask-service", "assertion")]),
        "an RSA key": rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        "an encrypted key": volume.keys[("ask-service", "assertion")].private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"pw")),
        "raw bytes": bytes(32),
    }
    for what, data in wrong_files.items():
        write_file(path, data, 0o400)
        with pytest.raises(KeyFileError) as stopped:
            keys.load_private_key("assertion", folder)
        assert "assertion.key" in str(stopped.value), what
        assert "MC4" not in str(stopped.value)  # no key material in the message

    os.chmod(path, 0o600)
    os.remove(path)
    with pytest.raises(KeyFileError) as stopped:
        keys.load_private_key("assertion", folder)
    assert "missing" in str(stopped.value)

    os.symlink(volume.private_path("query-api"), path)  # a link to another identity's key
    with pytest.raises(KeyFileError):
        keys.load_private_key("assertion", folder)


def test_own_private_key_is_cached_and_follows_a_replaced_file(volume):
    folder = volume.mount("ask-service")
    first = keys.own_private_key("assertion", folder)
    assert keys.own_private_key("assertion", folder) is first
    new = ed25519.Ed25519PrivateKey.generate()
    write_file(volume.private_path("ask-service"), private_pem(new), 0o400)
    second = keys.own_private_key("assertion", folder)
    assert second is not first
    new.public_key().verify(second.sign(b"x"), b"x")


def test_load_secret_32_bytes_as_unpadded_base64url(volume):
    secret = bytes(range(200, 232))
    volume.add_secret("audit-service", "chain", b64(secret) + b"\n")
    volume.add_secret("audit-service", "content-hash", b64(secret))  # no line end is fine too
    folder = volume.mount("audit-service")
    assert keys.load_secret("chain", folder) == secret
    assert keys.load_secret("content-hash", folder) == secret
    with pytest.raises(ValueError):
        keys.load_secret("assertion", folder)  # a signing key is not a secret
    with pytest.raises(KeyFileError) as stopped:
        keys.load_secret("payload-master", folder)
    assert "missing" in str(stopped.value)


@pytest.mark.parametrize("content", [
    b64(bytes(32)) + b"=\n",                       # padded
    base64.b64encode(b"\xfb" * 32) + b"\n",        # standard base64 (+ and /), padded
    base64.b64encode(b"\xfb" * 32).rstrip(b"=") + b"\n",  # standard base64 alphabet
    b64(bytes(31)) + b"\n",                        # 31 bytes
    b64(bytes(33)) + b"\n",                        # 33 bytes
    b64(bytes(32)) + b"\n\n",                      # two line ends
    b" " + b64(bytes(32)) + b"\n",                 # white space
    b64(bytes(32)) + b"\n" + b64(bytes(32)) + b"\n",  # two lines
    bytes(32),                                     # the raw bytes
    bytes(32).hex().encode() + b"\n",              # hex
    b"",
    b64(bytes(32))[:-1] + b"B\n",                  # not the canonical spelling of 32 bytes
])
def test_a_secret_that_is_not_32_bytes_of_unpadded_base64url_is_refused(volume, content):
    volume.add_secret("ask-service", "question-hash", content)
    with pytest.raises(KeyFileError) as stopped:
        keys.load_secret("question-hash", volume.mount("ask-service"))
    assert "question-hash.key" in str(stopped.value)
    assert content.decode("latin-1").strip() not in str(stopped.value) or content == b""


def test_a_secret_others_can_read_is_refused(volume):
    volume.add_secret("ask-service", "question-hash", b64(bytes(32)) + b"\n")
    for mode in (0o444, 0o440, 0o600, 0o4400):
        os.chmod(volume.private_path("ask-service", "question-hash"), mode)
        with pytest.raises(KeyFileError):
            keys.load_secret("question-hash", volume.mount("ask-service"))
    os.chmod(volume.private_path("ask-service", "question-hash"), 0o400)
    assert keys.load_secret("question-hash", volume.mount("ask-service")) == bytes(32)


def test_load_secret_django_secret_is_64_characters(volume):
    text = ("aB3-_" * 13)[:64].encode()
    volume.add_secret("portal", "django-secret", text + b"\n")
    assert keys.load_secret("django-secret", volume.mount("portal")) == text
    volume.add_secret("portal", "django-secret", text[:63] + b"\n")
    with pytest.raises(KeyFileError):
        keys.load_secret("django-secret", volume.mount("portal"))


def test_the_question_hash_key_of_ask_service_and_gateway_gives_the_same_hash(volume):
    secret = b64(os.urandom(32)) + b"\n"
    volume.add_secret("ask-service", "question-hash", secret)
    volume.add_secret("llm-gateway", "question-hash", secret)  # keys-init writes the SAME value
    asked = hashes.question_hash(keys.load_secret("question-hash", volume.mount("ask-service")), "Why?")
    seen = hashes.question_hash(keys.load_secret("question-hash", volume.mount("llm-gateway")), "Why?")
    assert asked == seen


def test_no_key_material_in_json_form_of_the_volume_index(volume):
    document = json.loads(open(volume.index_path(), encoding="utf-8").read())
    assert set(document) == {"cell", "keys"}
    assert all(set(entry) == {"kid", "use", "identity", "file"} for entry in document["keys"])
