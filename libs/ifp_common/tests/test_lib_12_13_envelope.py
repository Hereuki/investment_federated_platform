"""Signed envelopes: test plan cases LIB-12 and LIB-13, the canonical form, and the ways a
check could be bypassed (tokens.md, section 4)."""

import base64
import copy
import hashlib
import json

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519

from conftest import KeyVolume
from ifp_common import _b64
from ifp_common.envelope import NOT_CHECKED, canonical_json, sha256_ref, sign_envelope, verify_envelope
from ifp_common.errors import IfpError

ENVELOPE_ID = "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e"
SESSION_ID = "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b"
RUN_ID = "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b"


def body(**over) -> dict:
    """The complete example of tokens.md, 4.5."""
    value = {
        "envelope_id": ENVELOPE_ID,
        "kind": "graph",
        "cell": "eu",
        "region": "EU",
        "signer": "query-api",
        "issued_at": "2026-12-21T09:15:02Z",
        "session_id": SESSION_ID,
        "run_id": RUN_ID,
        "audit_ref": "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b",
        "operation": {"contract": "risk", "name": "fund_holding_weight", "template_version": "1.0.0",
                      "surface": "rest"},
        "build": {
            "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
            "manifest_ref": "sha256:1f0e9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e",
            "projection": "risk", "wall_scope": "eu-m001", "synthetic": True, "resident": True,
            "built_at": "2026-12-21T08:40:11Z",
        },
        "time_pair": {"mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z"},
        "versions": {
            "contract": "1.0.0", "ontology": "1.0.0",
            "mapping": "sha256:aa11bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff00112233",
            "policy": "sha256:bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aa",
            "release": "sha256:cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aabb22",
        },
        "facts": [
            {
                "fact_id": ENVELOPE_ID + ":1",
                "statement": "Aurora Global Equity Fund holds Cobalt Semiconductors Inc ordinary shares "
                             "at a weight of 4.5%.",
                "subject": {"class": "ifp:Holding", "id": "HLD-PRT-FND-GL-0001-INS-GL-0003",
                            "label": "Aurora Global Equity Fund / Cobalt Semiconductors Inc"},
                "values": {"fund": "FND-GL-0001", "instrument": "INS-GL-0003", "weight_pct": "4.5"},
                "provenance": {
                    "data_product": "reference.fund_holdings", "owner": "reference-data",
                    "valid_from": "2026-09-30", "valid_to": None, "known_at": "2026-09-30T18:00:00Z",
                    "quality_score": "1.000", "freshness_ok": True, "synthetic": True,
                },
                "live": False,
            }
        ],
        "withheld": {"items_outside_view": 117, "standing_restriction_notice": False},
        "truncated": False,
        "origin": None,
    }
    value.update(over)
    return {name: item for name, item in value.items() if item is not ...}


@pytest.fixture
def signed(session_volume, be):
    """An envelope signed by query-api of the EU cell, and the key set to check it with."""
    be(session_volume, "query-api")
    return sign_envelope(body()), session_volume.keyset()


def refused(envelope, keyset, **kw) -> tuple[int, str]:
    with pytest.raises(IfpError) as error:
        verify_envelope(envelope, keyset, **kw)
    return error.value.status, error.value.code


# ---------------------------------------------------------------- canonical JSON (4.1)


def test_canonical_json_is_exactly_the_form_of_the_contract():
    value = {"b": [1, True, None, "x"], "a": {"z": "\u00e9", "y": -5}, "A": ""}
    expected = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    assert canonical_json(value) == expected
    assert canonical_json(value) == b'{"A":"","a":{"y":-5,"z":"\xc3\xa9"},"b":[1,true,null,"x"]}'
    assert not canonical_json(value).startswith(b"\xef\xbb\xbf")  # no byte-order mark


def test_canonical_json_sorts_keys_by_code_point_and_ignores_insertion_order():
    assert canonical_json({"b": 1, "a": 2}) == canonical_json({"a": 2, "b": 1}) == b'{"a":2,"b":1}'
    # code point order: "Z" (90) < "a" (97) < "\u00e9" (233) < "\u4e2d" < "\U0001f600"
    keys = ["\U0001f600", "a", "\u4e2d", "Z", "\u00e9"]
    out = canonical_json({key: 0 for key in keys}).decode("utf-8")
    assert [out.index('"' + key + '"') for key in sorted(keys)] == sorted(out.index('"' + key + '"') for key in keys)
    assert out.startswith('{"Z":0,"a":0,')


def test_canonical_json_writes_non_ascii_as_itself_and_escapes_only_what_json_must():
    assert canonical_json("\u00e9\u4e2d") == '"\u00e9\u4e2d"'.encode("utf-8")
    assert canonical_json('a"b\\c\n') == b'"a\\"b\\\\c\\n"'


@pytest.mark.parametrize("value", [4.2, 0.0, float("nan"), float("inf"), {"weight": 4.5}, [1, [2, [3.0]]],
                                   {"a": {"b": [{"c": 1e3}]}}])
def test_canonical_json_refuses_floating_point_numbers(value):
    with pytest.raises(TypeError):
        canonical_json(value)


@pytest.mark.parametrize("value", [b"bytes", (1, 2), {1, 2}, {1: "a"}, {None: "a"}, object(),
                                   {"when": __import__("datetime").date(2026, 12, 21)},
                                   __import__("decimal").Decimal("4.2")])
def test_canonical_json_refuses_everything_that_is_not_plain_json(value):
    with pytest.raises(TypeError):
        canonical_json(value)


def test_canonical_json_keeps_whole_numbers_exact():
    assert canonical_json({"n": 2**70, "m": -1, "t": True}) == b'{"m":-1,"n":1180591620717411303424,"t":true}'


def test_sha256_ref():
    assert sha256_ref(b"") == "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert sha256_ref(b"abc") == "sha256:" + hashlib.sha256(b"abc").hexdigest()
    with pytest.raises(TypeError):
        sha256_ref("text")  # type: ignore[arg-type]


# ---------------------------------------------------------------- LIB-12


def test_lib_12_a_signed_envelope_verifies(signed, session_volume):
    envelope, keyset = signed
    assert set(envelope) == {"body", "sig"}
    assert envelope["sig"]["alg"] == "EdDSA" and envelope["sig"]["kid"] == "eu.query-api.envelope"
    assert set(envelope["sig"]) == {"alg", "kid", "value"}
    assert verify_envelope(envelope, keyset) == body()
    # sig.value is base64url( Ed25519-sign( envelope key, canonical_json(body) ) ), nothing else.
    signature = _b64.decode(envelope["sig"]["value"])
    session_volume.keys[("query-api", "envelope")].public_key().verify(signature, canonical_json(body()))
    assert "=" not in envelope["sig"]["value"]
    # It survives the wire: JSON out, JSON in, other key order, other white space.
    over_the_wire = json.loads(json.dumps(envelope, indent=3, sort_keys=False, ensure_ascii=True))
    assert verify_envelope(over_the_wire, keyset) == body()


def test_lib_12_one_changed_byte_of_a_fact_fails(signed):
    envelope, keyset = signed
    for change in (
        lambda b: b["facts"][0]["values"].__setitem__("weight_pct", "4.6"),
        lambda b: b["facts"][0]["values"].__setitem__("weight_pct", "4.50"),
        lambda b: b["facts"][0]["values"].__setitem__("fund", "FND-GL-0002"),
        lambda b: b["facts"][0].__setitem__("statement", b["facts"][0]["statement"].replace("4.5%", "4.6%")),
        lambda b: b["facts"][0].__setitem__("statement", b["facts"][0]["statement"] + " "),
        lambda b: b["facts"][0]["subject"].__setitem__("id", "HLD-PRT-FND-GL-0001-INS-GL-0004"),
        lambda b: b["facts"][0].__setitem__("live", True),
        lambda b: b["facts"][0]["values"].__setitem__("extra", "1"),
        lambda b: b["facts"][0]["values"].pop("instrument"),
    ):
        tampered = copy.deepcopy(envelope)
        change(tampered["body"])
        assert refused(tampered, keyset) == (422, "envelope_invalid")
    assert verify_envelope(envelope, keyset)  # the untouched one still verifies


def test_lib_12_a_changed_provenance_fails(signed):
    envelope, keyset = signed
    for change in (
        lambda b: b["facts"][0]["provenance"].__setitem__("data_product", "internal.holdings"),
        lambda b: b["facts"][0]["provenance"].__setitem__("known_at", "2026-09-30T18:00:01Z"),
        lambda b: b["facts"][0]["provenance"].__setitem__("valid_to", "2026-12-31"),
        lambda b: b["facts"][0]["provenance"].__setitem__("quality_score", "0.999"),
        lambda b: b["facts"][0]["provenance"].__setitem__("freshness_ok", False),
        lambda b: b["facts"][0]["provenance"].__setitem__("synthetic", False),
        lambda b: b["build"].__setitem__("synthetic", False),
        lambda b: b["build"].__setitem__("resident", False),
        lambda b: b["build"].__setitem__("wall_scope", "eu-m002"),
        lambda b: b["build"].__setitem__("build_id", "b_" + "0" * 32),
        lambda b: b.__setitem__("build", None),
        lambda b: b["time_pair"].__setitem__("as_of", "2026-12-20"),
        lambda b: b["versions"].__setitem__("policy", "sha256:" + "0" * 64),
        lambda b: b["withheld"].__setitem__("items_outside_view", 0),
        lambda b: b["withheld"].__setitem__("standing_restriction_notice", True),
        lambda b: b.__setitem__("truncated", True),
        lambda b: b.__setitem__("audit_ref", "evt_" + "0" * 32),
        lambda b: b.__setitem__("issued_at", "2026-12-21T09:15:03Z"),
        lambda b: b.__setitem__("kind", "search"),
        lambda b: b.__setitem__("region", "US"),
        lambda b: b.__setitem__("origin", {"cell": "us"}),
        lambda b: b["operation"].__setitem__("name", "holding_totals"),
    ):
        tampered = copy.deepcopy(envelope)
        change(tampered["body"])
        assert refused(tampered, keyset) == (422, "envelope_invalid")


def test_lib_12_every_single_changed_byte_of_the_signed_bytes_fails(signed, session_volume):
    """Flip one byte at a time in the canonical bytes: the signature never fits again."""
    envelope, keyset = signed
    key = session_volume.keys[("query-api", "envelope")].public_key()
    signature = _b64.decode(envelope["sig"]["value"])
    data = canonical_json(envelope["body"])
    key.verify(signature, data)
    for index in range(len(data)):
        changed = data[:index] + bytes([data[index] ^ 0x01]) + data[index + 1:]
        with pytest.raises(Exception):
            key.verify(signature, changed)


def test_lib_12_a_changed_signature_fails(signed):
    envelope, keyset = signed
    value = envelope["sig"]["value"]
    for bad in (
        value[:10] + ("A" if value[10] != "A" else "B") + value[11:],
        value[:-2], value + "AA", "", value + "=",
        # a character of the standard alphabet, which base64url does not have
        value[:10] + "+" + value[11:], value[:10] + "/" + value[11:],
        _b64.encode(bytes(64)), "Zm9yLWlsbHVzdHJhdGlvbi1vbmx5LW5vdC1hLXJlYWwtc2lnbmF0dXJlLXZhbHVlLXBhZGRlZC10by02NC1ieXRlcw",
        None, 5,
    ):
        tampered = copy.deepcopy(envelope)
        tampered["sig"]["value"] = bad
        assert refused(tampered, keyset) == (422, "envelope_invalid")


# ---------------------------------------------------------------- LIB-13


def test_lib_13_an_envelope_checked_against_another_session_is_refused(signed):
    envelope, keyset = signed
    assert verify_envelope(envelope, keyset, session_id=SESSION_ID, run_id=RUN_ID) == body()
    assert refused(envelope, keyset, session_id="ses_" + "f" * 32, run_id=RUN_ID) == (403, "envelope_foreign_session")
    assert refused(envelope, keyset, session_id="ses_" + "f" * 32) == (403, "envelope_foreign_session")


def test_lib_13_an_envelope_checked_against_another_run_is_refused(signed):
    envelope, keyset = signed
    assert refused(envelope, keyset, session_id=SESSION_ID, run_id="run_" + "f" * 32) == (403, "envelope_foreign_session")
    assert refused(envelope, keyset, run_id="run_" + "f" * 32) == (403, "envelope_foreign_session")
    # A session without a run (run = None) does not accept an envelope that names a run.
    assert refused(envelope, keyset, session_id=SESSION_ID, run_id=None) == (403, "envelope_foreign_session")


def test_lib_13_a_null_run_matches_only_a_null_run(session_volume, be):
    be(session_volume, "steward-query")
    envelope = sign_envelope(body(signer="steward-query", run_id=None))
    keyset = session_volume.keyset()
    assert verify_envelope(envelope, keyset, session_id=SESSION_ID, run_id=None)["run_id"] is None
    assert refused(envelope, keyset, session_id=SESSION_ID, run_id=RUN_ID) == (403, "envelope_foreign_session")
    assert verify_envelope(envelope, keyset, session_id=SESSION_ID, run_id=NOT_CHECKED)


def test_lib_13_a_session_id_of_none_matches_no_envelope(signed):
    """ "Do not compare" is NOT_CHECKED (the default), never None. A caller that passes the
    session id of a session it does not have is refused; nothing is skipped by accident."""
    envelope, keyset = signed
    assert refused(envelope, keyset, session_id=None) == (403, "envelope_foreign_session")
    assert refused(envelope, keyset, session_id=None, run_id=RUN_ID) == (403, "envelope_foreign_session")
    assert verify_envelope(envelope, keyset, session_id=NOT_CHECKED, run_id=NOT_CHECKED) == body()


def test_lib_13_changing_the_session_or_run_inside_the_envelope_breaks_the_signature(signed):
    """An agent cannot re-label another session's envelope as its own."""
    envelope, keyset = signed
    other_session, other_run = "ses_" + "f" * 32, "run_" + "f" * 32
    tampered = copy.deepcopy(envelope)
    tampered["body"]["session_id"] = other_session
    tampered["body"]["run_id"] = other_run
    assert refused(tampered, keyset, session_id=other_session, run_id=other_run) == (422, "envelope_invalid")


# ---------------------------------------------------------------- bypass attempts


def test_the_signer_must_be_the_expected_instance(signed, session_volume, be):
    envelope, keyset = signed
    assert verify_envelope(envelope, keyset, signer="query-api")
    assert refused(envelope, keyset, signer="steward-query") == (422, "envelope_invalid")
    # steward-query signs honestly: fine for oversight-service, refused by the gateway.
    be(session_volume, "steward-query")
    steward = sign_envelope(body(signer="steward-query"))
    assert verify_envelope(steward, keyset, signer="steward-query")
    assert refused(steward, keyset, signer="query-api") == (422, "envelope_invalid")


def test_an_instance_cannot_sign_in_the_name_of_another(signed, session_volume, be):
    _, keyset = signed
    be(session_volume, "systems-query")
    with pytest.raises(ValueError):
        sign_envelope(body(signer="query-api"))  # the maker refuses
    # By hand: the body says query-api, the key is systems-query's.
    key = session_volume.keys[("systems-query", "envelope")]
    value = _b64.encode(key.sign(canonical_json(body())))
    for kid in ("eu.systems-query.envelope", "eu.query-api.envelope"):
        forged = {"body": body(), "sig": {"alg": "EdDSA", "kid": kid, "value": value}}
        assert refused(forged, keyset) == (422, "envelope_invalid")
        assert refused(forged, keyset, signer="query-api") == (422, "envelope_invalid")


def test_an_assertion_or_session_key_cannot_sign_an_envelope(signed, session_volume):
    _, keyset = signed
    for identity, use in (("query-api", "assertion"), ("session-service", "session"), ("ask-service", "assertion")):
        key = session_volume.keys[(identity, use)]
        value = _b64.encode(key.sign(canonical_json(body())))
        for kid in (f"eu.{identity}.{use}", "eu.query-api.envelope"):
            forged = {"body": body(), "sig": {"alg": "EdDSA", "kid": kid, "value": value}}
            assert refused(forged, keyset) == (422, "envelope_invalid")
    stranger = ed25519.Ed25519PrivateKey.generate()
    forged = {"body": body(), "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope",
                                      "value": _b64.encode(stranger.sign(canonical_json(body())))}}
    assert refused(forged, keyset) == (422, "envelope_invalid")


@pytest.mark.parametrize("alg", ["none", "None", "HS256", "RS256", "ES256", "eddsa", "", None])
def test_another_signature_algorithm_is_refused(signed, alg):
    envelope, keyset = signed
    tampered = copy.deepcopy(envelope)
    tampered["sig"]["alg"] = alg
    assert refused(tampered, keyset) == (422, "envelope_invalid")
    if alg in ("none", "None"):
        tampered["sig"]["value"] = ""
        assert refused(tampered, keyset) == (422, "envelope_invalid")


def test_hs256_with_the_public_key_file_as_secret_is_refused(signed, session_volume):
    import hmac

    _, keyset = signed
    public_file = open(session_volume.public_path("query-api", "envelope"), "rb").read()
    mac = hmac.new(public_file, canonical_json(body()), hashlib.sha256).digest()
    for alg in ("HS256", "EdDSA"):
        forged = {"body": body(), "sig": {"alg": alg, "kid": "eu.query-api.envelope",
                                          "value": base64.urlsafe_b64encode(mac).rstrip(b"=").decode()}}
        assert refused(forged, keyset) == (422, "envelope_invalid")


def test_an_envelope_of_the_other_cell_is_refused(signed, tmp_path, monkeypatch):
    _, keyset = signed
    us = KeyVolume(tmp_path / "us-keys", "us")
    us.add("query-api", "envelope")
    us_body = body(cell="us", region="US")
    value = _b64.encode(us.keys[("query-api", "envelope")].sign(canonical_json(us_body)))
    foreign = {"body": us_body, "sig": {"alg": "EdDSA", "kid": "us.query-api.envelope", "value": value}}
    assert refused(foreign, keyset) == (422, "envelope_invalid")
    # The US key under the EU key id.
    assert refused({"body": body(), "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope", "value": value}},
                   keyset) == (422, "envelope_invalid")


def test_an_envelope_signed_here_that_says_it_was_made_in_the_other_cell_is_refused(signed, session_volume):
    """The signature is good and the key is this cell's own envelope key: only the
    comparison of the body's cell with the cell of the key set can refuse it."""
    _, keyset = signed
    key = session_volume.keys[("query-api", "envelope")]
    for us_body in (body(cell="us", region="US"), body(cell="us")):
        value = _b64.encode(key.sign(canonical_json(us_body)))
        key.public_key().verify(_b64.decode(value), canonical_json(us_body))  # the signature itself fits
        forged = {"body": us_body, "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope", "value": value}}
        assert refused(forged, keyset) == (422, "envelope_invalid")
        assert refused(forged, keyset, signer="query-api") == (422, "envelope_invalid")
    # the same key over the same body with this cell's name: accepted
    eu_body = body()
    good = {"body": eu_body, "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope",
                                     "value": _b64.encode(key.sign(canonical_json(eu_body)))}}
    assert verify_envelope(good, keyset) == eu_body


LONE_SURROGATE = "\ud800"


@pytest.mark.parametrize("place", ["statement", "value", "key", "region", "kid", "sig"])
def test_text_that_is_not_valid_unicode_is_refused_as_an_invalid_envelope(signed, place):
    """JSON may carry half of a surrogate pair ("\\ud800"). Such a text has no UTF-8 form,
    so it has no canonical form: the envelope is invalid (422), not a server error."""
    envelope, keyset = signed
    tampered = json.loads(json.dumps(envelope))
    if place == "statement":
        tampered["body"]["facts"][0]["statement"] += LONE_SURROGATE
    elif place == "value":
        tampered["body"]["facts"][0]["values"]["fund"] = LONE_SURROGATE
    elif place == "key":
        tampered["body"]["facts"][0]["values"][LONE_SURROGATE] = "x"
    elif place == "region":
        tampered["body"]["region"] = LONE_SURROGATE
    elif place == "kid":
        tampered["sig"]["kid"] = "eu.query-api.envelope" + LONE_SURROGATE
    else:
        tampered["sig"]["value"] = tampered["sig"]["value"][:-1] + LONE_SURROGATE
    assert json.loads(json.dumps(tampered)) == tampered  # it does travel as JSON
    assert refused(tampered, keyset) == (422, "envelope_invalid")
    assert refused(tampered, keyset, signer="query-api", session_id=SESSION_ID, run_id=RUN_ID) == (
        422, "envelope_invalid")


def test_a_body_with_text_that_is_not_valid_unicode_cannot_be_signed(session_volume, be):
    be(session_volume, "query-api")
    bad = body()
    bad["facts"][0]["statement"] += LONE_SURROGATE
    with pytest.raises(ValueError):
        sign_envelope(bad)
    with pytest.raises(ValueError):
        canonical_json({"a": LONE_SURROGATE})


@pytest.mark.parametrize("envelope", [
    None, [], "text", {}, {"body": {}}, {"sig": {}}, {"body": {}, "sig": {}, "extra": 1},
    {"body": "x", "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope", "value": "AA"}},
    {"body": {}, "sig": "x"}, {"body": {}, "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope"}},
])
def test_something_that_is_not_an_envelope_is_refused(signed, envelope):
    _, keyset = signed
    assert refused(envelope, keyset) == (422, "envelope_invalid")


@pytest.mark.parametrize("over", [
    {"envelope_id": "env_1"}, {"envelope_id": ...}, {"kind": "table"}, {"cell": "global"}, {"signer": "ask-service"},
    {"issued_at": "2026-12-21 09:15:02"}, {"session_id": "ses_1"}, {"session_id": None}, {"run_id": "run_1"},
    {"audit_ref": None}, {"operation": "fund_holding_weight"}, {"build": "b_1"}, {"facts": {}},
    {"facts": [{"fact_id": ENVELOPE_ID + ":1"}]}, {"truncated": "false"}, {"origin": ...}, {"more": 1},
    {"withheld": None}, {"time_pair": ...},
])
def test_a_body_of_the_wrong_shape_cannot_be_signed(session_volume, be, over):
    be(session_volume, "query-api")
    with pytest.raises(ValueError):
        sign_envelope(body(**over))


def test_fact_ids_count_from_one_inside_their_envelope(session_volume, be):
    be(session_volume, "query-api")
    fact = body()["facts"][0]
    two = [fact, dict(fact, fact_id=ENVELOPE_ID + ":2")]
    assert sign_envelope(body(facts=two))
    assert sign_envelope(body(facts=[]))  # an empty result is still an envelope
    for wrong in ([dict(fact, fact_id=ENVELOPE_ID + ":2")], [fact, dict(fact, fact_id=ENVELOPE_ID + ":3")],
                  [dict(fact, fact_id="env_" + "0" * 32 + ":1")], [fact, fact]):
        with pytest.raises(ValueError):
            sign_envelope(body(facts=wrong))


def test_a_float_in_a_fact_cannot_be_signed_and_is_refused_when_offered(signed, session_volume, be):
    envelope, keyset = signed
    with_float = body()
    with_float["facts"][0]["values"]["weight_pct"] = 4.5
    with pytest.raises(TypeError):
        sign_envelope(with_float)
    # By hand, signed over Python's own JSON of the float: refused as a shape error.
    key = session_volume.keys[("query-api", "envelope")]
    data = json.dumps(with_float, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    forged = {"body": with_float, "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope",
                                          "value": _b64.encode(key.sign(data))}}
    assert refused(forged, keyset) == (422, "envelope_invalid")


def test_a_catalog_envelope_has_no_build_and_a_total_from_the_other_cell_has_an_origin(session_volume, be):
    be(session_volume, "query-api")
    keyset = session_volume.keyset()
    catalog = sign_envelope(body(kind="catalog", build=None, facts=[]))
    assert verify_envelope(catalog, keyset, signer="query-api", session_id=SESSION_ID, run_id=RUN_ID)["build"] is None
    origin = {"cell": "us", "region": "US", "envelope_id": "env_" + "1" * 32, "signer": "xregion-query",
              "kid": "us.xregion-query.envelope", "audit_ref": "evt_" + "2" * 32}
    total = sign_envelope(body(kind="aggregate", origin=origin, facts=[]))
    assert verify_envelope(total, keyset, signer="query-api", session_id=SESSION_ID, run_id=RUN_ID)["origin"] == origin


def test_the_same_body_always_gives_the_same_signature_bytes_to_check(session_volume, be):
    """Two instances that build the same body in another key order sign the same bytes."""
    be(session_volume, "query-api")
    forwards = body()
    backwards = {name: forwards[name] for name in reversed(list(forwards))}
    assert canonical_json(forwards) == canonical_json(backwards)
    keyset = session_volume.keyset()
    first = sign_envelope(forwards)
    assert verify_envelope({"body": backwards, "sig": first["sig"]}, keyset) == forwards
