"""Service assertions: test plan cases LIB-05 to LIB-08, and the ways a check could be
bypassed (tokens.md, section 1)."""

import base64
import json
import threading

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519

from conftest import NOW, T0, at
from ifp_common import _jws, assertion, clock
from ifp_common.assertion import AssertionSigner, Caller, ReplayCache, make_assertion, verify_assertion
from ifp_common.errors import IfpError

PATH = "/v1/risk/fund_holding_weight"


def refused(token, keyset, method="POST", path=PATH, **kw) -> tuple[int, str]:
    with pytest.raises(IfpError) as error:
        verify_assertion(token, method, path, keyset, audience="query-api", cell="eu", **kw)
    return error.value.status, error.value.code


def accepted(token, keyset, method="POST", path=PATH, **kw) -> Caller:
    return verify_assertion(token, method, path, keyset, audience="query-api", cell="eu", **kw)


def signer(volume, identity="agent-risk-m001") -> AssertionSigner:
    return AssertionSigner(identity, "eu", volume.keys[(identity, "assertion")])


def hand_made(volume, identity="agent-risk-m001", *, header=None, key=None, **claims) -> str:
    """An assertion built by hand, with any header and claims, signed with any key."""
    full = {
        "iss": identity, "aud": "query-api", "cell": "eu", "iat": T0, "exp": T0 + 60,
        "jti": "5f0c2a9e7b1d4c3a8e6f0a1b2c3d4e5f", "mth": "POST", "pth": PATH,
    }
    full.update(claims)
    full = {name: value for name, value in full.items() if value is not ...}
    head = {"typ": "ifp-sa+jwt", "kid": f"eu.{identity}.assertion"}
    head.update(header or {})
    return _jws.encode(head["typ"], head["kid"], full, key or volume.keys[(identity, "assertion")])


def raw_token(header: dict, claims: dict, signature: bytes = b"") -> str:
    def part(value) -> str:
        data = value if isinstance(value, bytes) else json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    return ".".join([part(header), part(claims), part(signature)])


# ---------------------------------------------------------------- the format


def test_an_assertion_has_the_header_and_claims_of_the_contract(volume, be, frozen_now):
    be(volume, "agent-risk-m001")
    token = make_assertion("query-api", "post", PATH)
    header = jwt.get_unverified_header(token)
    assert header == {"alg": "EdDSA", "typ": "ifp-sa+jwt", "kid": "eu.agent-risk-m001.assertion"}
    # A standard JWT: PyJWT verifies it with the public key file.
    claims = jwt.decode(token, volume.keys[("agent-risk-m001", "assertion")].public_key(),
                        algorithms=["EdDSA"], options={"verify_exp": False, "verify_aud": False,
                                                       "verify_iat": False})
    assert set(claims) == {"iss", "aud", "cell", "iat", "exp", "jti", "mth", "pth"}
    assert claims["iss"] == "agent-risk-m001" and claims["aud"] == "query-api" and claims["cell"] == "eu"
    assert claims["iat"] == T0 and claims["exp"] == T0 + 60
    assert len(claims["jti"]) == 32 and int(claims["jti"], 16) >= 0 and claims["jti"] == claims["jti"].lower()
    assert claims["mth"] == "POST" and claims["pth"] == PATH


def test_every_assertion_has_a_new_one_time_id(volume):
    made = {jwt.decode(signer(volume).make("query-api", "GET", "/v1/x"), options={"verify_signature": False})["jti"]
            for _ in range(200)}
    assert len(made) == 200


def test_an_assertion_made_with_pyjwt_is_accepted(volume, frozen_now):
    """The other direction: a caller written with another library produces what we accept."""
    token = jwt.encode(
        {"iss": "agent-risk-m001", "aud": "query-api", "cell": "eu", "iat": T0, "exp": T0 + 60,
         "jti": "0123456789abcdef0123456789abcdef", "mth": "POST", "pth": PATH},
        volume.keys[("agent-risk-m001", "assertion")], algorithm="EdDSA",
        headers={"typ": "ifp-sa+jwt", "kid": "eu.agent-risk-m001.assertion"},
    )
    assert accepted(token, volume.keyset()) == Caller("agent-risk-m001", "0123456789abcdef0123456789abcdef",
                                                      cell="eu")


def test_an_assertion_no_verifier_would_take_is_not_made(volume, frozen_now):
    """A verifier refuses an assertion of more than 2048 characters. The maker says so at
    once, instead of producing a call that fails at the other end."""
    keyset = volume.keyset()
    assert assertion.MAX_ASSERTION_CHARS == 2048
    longest = max(length for length in range(1000, 1400)
                  if len(hand_made(volume, pth="/" + "a" * length)) <= assertion.MAX_ASSERTION_CHARS)
    path = "/" + "a" * longest
    token = signer(volume).make("query-api", "GET", path)
    assert len(token) <= 2048 and accepted(token, keyset, method="GET", path=path).identity == "agent-risk-m001"
    for too_long in ("/" + "a" * (longest + 2), "/" + "a" * 1903, "/" + "a" * 100000):
        with pytest.raises(ValueError) as error:
            signer(volume).make("query-api", "GET", too_long)
        assert "2048" in str(error.value) and "aaaa" not in str(error.value)
    # by hand, one that long is what the verifier refuses
    assert refused(hand_made(volume, pth="/" + "a" * 1903), keyset, path="/" + "a" * 1903) == (
        401, "assertion_invalid")


def test_the_path_of_an_assertion_has_no_query_string(volume):
    for bad in ("/v1/x?limit=5", "v1/x", "", "/v1/x#top"):
        with pytest.raises(ValueError):
            signer(volume).make("query-api", "GET", bad)
    with pytest.raises(ValueError):
        signer(volume).make("query-api", "GET /v1/x", "/v1/x")


# ---------------------------------------------------------------- LIB-05 lifetime


def test_lib_05_an_assertion_is_accepted_at_once_and_refused_when_its_60_seconds_are_over(volume, be):
    """Valid for 60 seconds. tokens.md grants 5 seconds of clock difference on every time
    check, so the last accepted second is 65 and the first refused one is 66. The "61
    seconds" of the test plan lies inside that leeway: see README, "choices"."""
    be(volume, "agent-risk-m001")
    keyset = volume.keyset()

    clock.freeze(NOW)
    assert accepted(make_assertion("query-api", "POST", PATH), keyset).identity == "agent-risk-m001"

    old = make_assertion("query-api", "POST", PATH)  # made at NOW, exp = NOW + 60
    clock.freeze(at(66))
    assert refused(old, keyset) == (401, "assertion_expired")
    clock.freeze(at(3600))
    assert refused(old, keyset) == (401, "assertion_expired")


def test_lib_05_the_bounds_of_the_leeway_are_exact(volume):
    keyset = volume.keyset()
    made_at_now = lambda: hand_made(volume, jti=__import__("secrets").token_hex(16))  # noqa: E731

    clock.freeze(at(60))
    accepted(made_at_now(), keyset)  # the last second of its life
    clock.freeze(at(65))
    accepted(made_at_now(), keyset)  # exp + 5: still inside the leeway
    clock.freeze(at(66))
    assert refused(made_at_now(), keyset) == (401, "assertion_expired")  # exp + 6: one second too late

    # Clock skew the other way: issued up to 5 seconds "in the future" is tolerated, 6 is not.
    clock.freeze(at(-5))
    accepted(made_at_now(), keyset)
    clock.freeze(at(-6))
    assert refused(made_at_now(), keyset) == (401, "assertion_expired")


@pytest.mark.parametrize("lifetime", [61, 62, 120, 3600, 10**9])
def test_lib_05_an_assertion_valid_for_longer_than_60_seconds_is_refused(volume, frozen_now, lifetime):
    token = hand_made(volume, exp=T0 + lifetime)
    assert refused(token, volume.keyset()) == (401, "assertion_expired")


@pytest.mark.parametrize("iat,exp", [(T0, T0), (T0, T0 - 1), (T0 + 30, T0), (T0 - 10**6, T0 + 30)])
def test_lib_05_an_assertion_with_an_impossible_lifetime_is_refused(volume, frozen_now, iat, exp):
    assert refused(hand_made(volume, iat=iat, exp=exp), volume.keyset()) == (401, "assertion_expired")


@pytest.mark.parametrize("name,value", [("iat", str(T0)), ("exp", str(T0 + 60)), ("iat", T0 + 0.5),
                                        ("exp", None), ("iat", True), ("exp", [T0 + 60])])
def test_times_that_are_not_whole_numbers_are_refused(volume, frozen_now, name, value):
    assert refused(hand_made(volume, **{name: value}), volume.keyset()) == (401, "assertion_invalid")


# ---------------------------------------------------------------- LIB-06 audience, unknown key


def test_lib_06_an_assertion_addressed_to_another_service_is_refused(volume, frozen_now):
    token = signer(volume).make("llm-gateway", "POST", PATH)
    assert refused(token, volume.keyset()) == (401, "assertion_wrong_audience")
    # The service it was made for accepts it.
    assert verify_assertion(token, "POST", PATH, volume.keyset(), audience="llm-gateway", cell="eu")


def test_lib_06_an_assertion_signed_by_an_unknown_key_is_refused(volume, frozen_now):
    keyset = volume.keyset()
    stranger = ed25519.Ed25519PrivateKey.generate()
    # a) the caller is not in keys.json at all
    token = _jws.encode("ifp-sa+jwt", "eu.intruder.assertion",
                        {"iss": "intruder", "aud": "query-api", "cell": "eu", "iat": T0, "exp": T0 + 60,
                         "jti": "a" * 32, "mth": "POST", "pth": PATH}, stranger)
    assert refused(token, keyset) == (401, "assertion_invalid")
    # b) a known caller's name, but another key signed it
    assert refused(hand_made(volume, key=stranger), keyset) == (401, "assertion_invalid")
    # c) nothing was recorded as "seen": the real caller can still use that one-time id
    accepted(hand_made(volume), keyset)


def test_lib_06_the_default_audience_and_cell_are_the_service_s_own(volume, be, frozen_now):
    be(volume, "agent-risk-m001")
    token_for_query_api = make_assertion("query-api", "POST", PATH)
    token_for_gateway = make_assertion("llm-gateway", "POST", PATH)
    be(volume, "query-api")
    assert verify_assertion(token_for_query_api, "POST", PATH, volume.keyset()).identity == "agent-risk-m001"
    with pytest.raises(IfpError) as error:
        verify_assertion(token_for_gateway, "POST", PATH, volume.keyset())
    assert error.value.code == "assertion_wrong_audience"


# ---------------------------------------------------------------- LIB-07 replay


def test_lib_07_the_same_assertion_is_refused_the_second_time(volume, frozen_now):
    keyset = volume.keyset()
    token = signer(volume).make("query-api", "POST", PATH)
    assert accepted(token, keyset).identity == "agent-risk-m001"
    assert refused(token, keyset) == (401, "assertion_replayed")
    assert refused(token, keyset) == (401, "assertion_replayed")
    # Later, while it would still be inside its lifetime and leeway: still refused.
    clock.freeze(at(65))
    assert refused(token, keyset) == (401, "assertion_replayed")
    # After that it is refused as expired. There is no moment at which it works twice.
    for later in (66, 69, 70, 71, 200):
        clock.freeze(at(later))
        assert refused(token, keyset) == (401, "assertion_expired")


def test_lib_07_a_one_time_id_is_one_time_across_callers_tokens_and_threads(volume, frozen_now):
    keyset = volume.keyset()
    cache = ReplayCache()
    # Two different tokens with the same one-time id: the second is a replay.
    accepted(hand_made(volume, jti="c" * 32), keyset, replay=cache)
    assert refused(hand_made(volume, jti="c" * 32, iat=T0 - 1, exp=T0 + 59), keyset, replay=cache) == (
        401, "assertion_replayed")

    # 16 threads offer one assertion at the same moment: exactly one is accepted.
    token = signer(volume).make("query-api", "POST", PATH)
    results: list[str] = []
    start = threading.Barrier(16)

    def offer():
        start.wait()
        try:
            accepted(token, keyset, replay=cache)
            results.append("accepted")
        except IfpError as error:
            results.append(error.code)

    threads = [threading.Thread(target=offer) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["accepted"] + ["assertion_replayed"] * 15


def test_lib_07_a_refused_assertion_does_not_use_up_its_one_time_id(volume, frozen_now):
    keyset = volume.keyset()
    cache = ReplayCache()
    token = signer(volume).make("query-api", "POST", PATH)
    assert refused(token, keyset, method="GET", replay=cache) == (401, "assertion_invalid")  # wrong method
    assert refused(token, keyset, path="/v1/other", replay=cache) == (401, "assertion_invalid")
    assert len(cache) == 0
    accepted(token, keyset, replay=cache)  # the right request still goes through, once
    assert len(cache) == 1


def test_the_replay_cache_forgets_ids_after_they_can_no_longer_be_accepted(volume):
    cache = ReplayCache()
    keyset = volume.keyset()
    clock.freeze(NOW)
    for _ in range(50):
        accepted(signer(volume).make("query-api", "POST", PATH), keyset, replay=cache)
    assert len(cache) == 50
    clock.freeze(at(200))
    accepted(signer(volume).make("query-api", "POST", PATH), keyset, replay=cache)
    assert len(cache) == 1  # the 50 old ids were swept; they are refused as expired anyway


def test_replay_cache_keeps_an_id_for_70_seconds():
    cache = ReplayCache()
    assert cache.first_use("a" * 32, 1000, 1070) is True
    assert cache.first_use("a" * 32, 1069, 1139) is False
    assert cache.first_use("a" * 32, 1070, 1140) is False
    assert cache.first_use("a" * 32, 1071, 1141) is True
    assert assertion.REPLAY_KEEP_SECONDS == 70


# ---------------------------------------------------------------- LIB-08 allow-list


def test_lib_08_a_caller_not_on_the_allowed_list_is_refused_with_a_valid_assertion(volume, frozen_now):
    keyset = volume.keyset()
    # wall-tests has a real key and a valid assertion, and is on no allow-list.
    caller = accepted(signer(volume, "wall-tests").make("query-api", "POST", PATH), keyset)
    assert caller.identity == "wall-tests"
    with pytest.raises(IfpError) as error:
        assertion.check_allowed(caller, ("ask-service", "agent-*"))
    assert (error.value.status, error.value.code) == (403, "caller_not_allowed")

    assertion.check_allowed(Caller("ask-service", "a" * 32), ("ask-service", "agent-*"))
    assertion.check_allowed(Caller("agent-risk-m001", "a" * 32), ("ask-service", "agent-*"))


@pytest.mark.parametrize("identity,allowed,expected", [
    ("agent-risk-m001", ("agent-*",), True),
    ("agent-risk-m001", ("agent-risk-*",), True),
    ("agent-risk-m001", ("agent-client-*",), False),
    ("agent", ("agent-*",), False),
    ("agentx-risk", ("agent-*",), False),
    ("ask-service", ("ask-service",), True),
    ("ask-service-2", ("ask-service",), False),
    ("ask", ("ask-service",), False),
    ("ask-service", (), False),
    ("ask-service", ("*",), False),          # a lone star allows nobody
    ("ask-service", ("ASK-SERVICE",), False),
])
def test_lib_08_allow_list_matching(identity, allowed, expected):
    assert assertion.is_allowed(identity, allowed) is expected


# ---------------------------------------------------------------- bypass attempts: the header


def test_no_assertion_is_assertion_missing(volume):
    keyset = volume.keyset()
    assert refused(None, keyset) == (401, "assertion_missing")
    assert refused("", keyset) == (401, "assertion_missing")


def claims_now(**over) -> dict:
    claims = {"iss": "agent-risk-m001", "aud": "query-api", "cell": "eu", "iat": T0, "exp": T0 + 60,
              "jti": "d" * 32, "mth": "POST", "pth": PATH}
    claims.update(over)
    return claims


def test_algorithm_none_is_refused(volume, frozen_now):
    keyset = volume.keyset()
    for alg in ("none", "None", "NONE", "nOnE", ""):
        header = {"alg": alg, "typ": "ifp-sa+jwt", "kid": "eu.agent-risk-m001.assertion"}
        assert refused(raw_token(header, claims_now()), keyset) == (401, "assertion_invalid")
        # also with the signature part left out completely
        unsigned = raw_token(header, claims_now()).rsplit(".", 1)[0] + "."
        assert refused(unsigned, keyset) == (401, "assertion_invalid")


def test_a_wrong_algorithm_is_refused_even_with_a_signature_that_would_fit(volume, frozen_now):
    keyset = volume.keyset()
    public_file = open(volume.public_path("agent-risk-m001"), "rb").read()
    header = {"typ": "ifp-sa+jwt", "kid": "eu.agent-risk-m001.assertion"}
    # The classic confusion: HS256 with the PUBLIC key file as the shared secret.
    for secret in (public_file, public_file.strip()):
        import hashlib
        import hmac

        head = dict(header, alg="HS256")
        unsigned = raw_token(head, claims_now()).rsplit(".", 1)[0]
        mac = hmac.new(secret, unsigned.encode(), hashlib.sha256).digest()
        token = unsigned + "." + base64.urlsafe_b64encode(mac).rstrip(b"=").decode()
        assert refused(token, keyset) == (401, "assertion_invalid")
    # A correct Ed25519 signature by the real key over exactly this header and these claims,
    # but the header names another algorithm: only the check of "alg" can refuse it.
    key = volume.keys[("agent-risk-m001", "assertion")]
    for alg in ("ES256", "RS256", "EdDSA ", "eddsa", "EDDSA", "Ed25519", "HS256", "none", "", None, 5, ["EdDSA"]):
        unsigned = raw_token(dict(header, alg=alg), claims_now()).rsplit(".", 1)[0]
        signature = key.sign(unsigned.encode())
        key.public_key().verify(signature, unsigned.encode())  # the signature itself fits
        token = unsigned + "." + base64.urlsafe_b64encode(signature).rstrip(b"=").decode()
        assert refused(token, keyset) == (401, "assertion_invalid"), alg
    # the same construction with the one right name is accepted: the loop tests "alg" alone
    unsigned = raw_token(dict(header, alg="EdDSA"), claims_now()).rsplit(".", 1)[0]
    token = unsigned + "." + base64.urlsafe_b64encode(key.sign(unsigned.encode())).rstrip(b"=").decode()
    assert accepted(token, keyset).identity == "agent-risk-m001"


def signed_raw(key, header_json: str, claims_json: str) -> str:
    """A token over the exact JSON texts given, signed with a real key."""
    def part(text: str) -> str:
        return base64.urlsafe_b64encode(text.encode()).rstrip(b"=").decode()

    unsigned = part(header_json) + "." + part(claims_json)
    return unsigned + "." + base64.urlsafe_b64encode(key.sign(unsigned.encode())).rstrip(b"=").decode()


def test_a_json_object_that_repeats_a_key_is_refused(volume, frozen_now):
    """Two readers of {"aud": "a", "aud": "b"} may each believe another value. Signed with
    the real key, so only the strict JSON reading can refuse it."""
    keyset = volume.keyset()
    key = volume.keys[("agent-risk-m001", "assertion")]
    header = json.dumps({"alg": "EdDSA", "typ": "ifp-sa+jwt", "kid": "eu.agent-risk-m001.assertion"},
                        separators=(",", ":"))
    claims = json.dumps(claims_now(), separators=(",", ":"))
    assert accepted(signed_raw(key, header, claims), keyset).identity == "agent-risk-m001"  # the base case

    def twice(text: str, name: str, first, second) -> str:
        """`text` with the member `name` written twice: first value, then second."""
        value = json.loads(text)
        rest = {key: item for key, item in value.items() if key != name}
        tail = json.dumps(rest, separators=(",", ":"))[1:]
        return "{" + json.dumps(name) + ":" + json.dumps(first) + "," + json.dumps(name) + ":" + json.dumps(
            second) + "," + tail

    repeated_claims = [
        twice(claims, "aud", "llm-gateway", "query-api"),   # last one would win in Python
        twice(claims, "aud", "query-api", "llm-gateway"),   # first one would win elsewhere
        twice(claims, "aud", "query-api", "query-api"),     # even the same value twice
        twice(claims, "iss", "ask-service", "agent-risk-m001"),
        twice(claims, "exp", T0 + 10**6, T0 + 60),
        twice(claims, "pth", "/v1/other", PATH),
    ]
    for text in repeated_claims:
        assert len(json.loads(text)) == 8  # an ordinary reader sees nothing wrong
        assert refused(signed_raw(key, header, text), keyset) == (401, "assertion_invalid"), text
    for text in (twice(header, "alg", "none", "EdDSA"), twice(header, "kid", "eu.ask-service.assertion",
                                                             "eu.agent-risk-m001.assertion"),
                 twice(header, "typ", "JWT", "ifp-sa+jwt")):
        assert refused(signed_raw(key, text, claims), keyset) == (401, "assertion_invalid"), text
    with pytest.raises(_jws.TokenFormatError):
        _jws.json_object(b'{"a":1,"a":1}')
    with pytest.raises(_jws.TokenFormatError):
        _jws.json_object(b'{"a":{"b":1,"b":2}}')  # at any depth


@pytest.mark.parametrize("typ", ["JWT", "ifp-session+jwt", "ifp-approval+jwt", "IFP-SA+JWT", "ifp-sa+jwt ", ""])
def test_a_wrong_token_type_is_refused(volume, frozen_now, typ):
    assert refused(hand_made(volume, header={"typ": typ}), volume.keyset()) == (401, "assertion_invalid")


def test_a_header_with_extra_or_missing_fields_is_refused(volume, frozen_now):
    keyset = volume.keyset()
    key = volume.keys[("agent-risk-m001", "assertion")]
    good_header = {"alg": "EdDSA", "typ": "ifp-sa+jwt", "kid": "eu.agent-risk-m001.assertion"}
    public_jwk = {"kty": "OKP", "crv": "Ed25519",
                  "x": base64.urlsafe_b64encode(key.public_key().public_bytes_raw()).rstrip(b"=").decode()}
    for change in ({"jwk": public_jwk}, {"jku": "http://intruder/keys.json"}, {"x5u": "http://intruder/x"},
                   {"crit": ["exp"]}, {"cty": "JWT"}, {"b64": False}):
        header = dict(good_header, **change)
        unsigned = raw_token(header, claims_now()).rsplit(".", 1)[0]
        token = unsigned + "." + base64.urlsafe_b64encode(key.sign(unsigned.encode())).rstrip(b"=").decode()
        assert refused(token, keyset) == (401, "assertion_invalid"), change
    for missing in ("typ", "kid"):
        header = {name: value for name, value in good_header.items() if name != missing}
        unsigned = raw_token(header, claims_now()).rsplit(".", 1)[0]
        token = unsigned + "." + base64.urlsafe_b64encode(key.sign(unsigned.encode())).rstrip(b"=").decode()
        assert refused(token, keyset) == (401, "assertion_invalid"), missing


@pytest.mark.parametrize("token", [
    "a.b", "a.b.c.d", "...", "..", "not a token", "e30.e30.", "e30.e30.e30", "eyJhbGciOiJFZERTQSJ9.e30.AA",
    "x" * 5000, "\u00e9.\u00e9.\u00e9", "e30=.e30=.AA==",
])
def test_garbage_is_refused_as_invalid_not_as_an_error(volume, token):
    assert refused(token, volume.keyset()) == (401, "assertion_invalid")


def test_a_changed_byte_anywhere_is_refused(volume, frozen_now):
    keyset = volume.keyset()
    token = hand_made(volume)
    head, body, signature = token.split(".")

    def flip(text: str, index: int) -> str:
        return text[:index] + ("A" if text[index] != "A" else "B") + text[index + 1:]

    changed = [".".join([flip(head, 5), body, signature])]
    changed += [".".join([head, flip(body, index), signature]) for index in range(0, len(body), 7)]
    changed += [".".join([head, body, flip(signature, index)]) for index in range(0, len(signature) - 1, 5)]
    for candidate in changed:
        assert refused(candidate, keyset)[1] in ("assertion_invalid", "wrong_cell"), candidate
    assert all(refused(candidate, keyset)[0] in (401, 403) for candidate in changed)
    accepted(token, keyset)  # none of the refusals used up the real one


def test_claims_swapped_under_a_valid_signature_are_refused(volume, frozen_now):
    keyset = volume.keyset()
    mine = hand_made(volume, "wall-tests").split(".")
    theirs = hand_made(volume, "ask-service").split(".")
    assert refused(".".join([mine[0], theirs[1], mine[2]]), keyset) == (401, "assertion_invalid")
    assert refused(".".join([theirs[0], theirs[1], mine[2]]), keyset) == (401, "assertion_invalid")


# ---------------------------------------------------------------- bypass attempts: the key


def test_the_key_of_another_identity_cannot_speak_in_someone_s_name(volume, frozen_now):
    """wall-tests has a valid key. It signs an assertion that says it comes from ask-service."""
    keyset = volume.keyset()
    own_key = volume.keys[("wall-tests", "assertion")]
    # a) its own key id, another name in "iss"
    token = _jws.encode("ifp-sa+jwt", "eu.wall-tests.assertion", claims_now(iss="ask-service"), own_key)
    assert refused(token, keyset) == (401, "assertion_invalid")
    # b) the other identity's key id, signed with its own key
    token = _jws.encode("ifp-sa+jwt", "eu.ask-service.assertion", claims_now(iss="ask-service"), own_key)
    assert refused(token, keyset) == (401, "assertion_invalid")
    # c) honest about itself: accepted as wall-tests, which is on no allow-list
    token = _jws.encode("ifp-sa+jwt", "eu.wall-tests.assertion", claims_now(iss="wall-tests"), own_key)
    assert accepted(token, keyset).identity == "wall-tests"


def test_a_session_or_envelope_key_cannot_sign_an_assertion(volume, frozen_now):
    volume.add("session-service", "session")
    volume.add("session-service", "assertion")
    volume.add("query-api", "envelope")
    keyset = volume.keyset()
    session_key = volume.keys[("session-service", "session")]
    token = _jws.encode("ifp-sa+jwt", "eu.session-service.session", claims_now(iss="session-service"), session_key)
    assert refused(token, keyset) == (401, "assertion_invalid")
    envelope_key = volume.keys[("query-api", "envelope")]
    token = _jws.encode("ifp-sa+jwt", "eu.query-api.envelope", claims_now(iss="query-api"), envelope_key)
    assert refused(token, keyset) == (401, "assertion_invalid")
    # The assertion key id with the session key behind it: the signature does not fit.
    token = _jws.encode("ifp-sa+jwt", "eu.session-service.assertion", claims_now(iss="session-service"), session_key)
    assert refused(token, keyset) == (401, "assertion_invalid")


@pytest.mark.parametrize("kid", [
    "eu.agent-risk-m001", "agent-risk-m001", "eu.agent-risk-m001.assertion.pub", "../../private/x",
    "eu.agent-risk-m001.session", "EU.agent-risk-m001.assertion", "eu.agent-risk-m001.assertion\n", "",
])
def test_a_malformed_key_id_is_refused(volume, frozen_now, kid):
    assert refused(hand_made(volume, header={"kid": kid}), volume.keyset()) == (401, "assertion_invalid")


# ---------------------------------------------------------------- bypass attempts: cell, method, path


def test_a_credential_of_the_other_cell_is_wrong_cell(volume, frozen_now, tmp_path):
    from conftest import KeyVolume

    us = KeyVolume(tmp_path / "us-keys", "us")
    us.add("agent-risk-m001")
    # A real assertion of the US cell, offered in the EU cell.
    us_token = AssertionSigner("agent-risk-m001", "us", us.keys[("agent-risk-m001", "assertion")]).make(
        "query-api", "POST", PATH)
    assert refused(us_token, volume.keyset()) == (403, "wrong_cell")
    # Signed with an EU key but made out for the US cell (xregion-broker picks the cell).
    assert refused(hand_made(volume, cell="us"), volume.keyset()) == (403, "wrong_cell")
    # A verifier that holds the wrong cell's keys refuses everything.
    with pytest.raises(IfpError) as error:
        verify_assertion(hand_made(volume), "POST", PATH, volume.keyset(), audience="query-api", cell="us")
    assert (error.value.status, error.value.code) == (403, "wrong_cell")


def test_an_assertion_is_bound_to_method_and_path(volume, frozen_now):
    keyset = volume.keyset()
    make = lambda: signer(volume).make("query-api", "POST", PATH)  # noqa: E731
    assert refused(make(), keyset, method="GET") == (401, "assertion_invalid")
    assert refused(make(), keyset, method="DELETE") == (401, "assertion_invalid")
    assert refused(make(), keyset, path=PATH + "/") == (401, "assertion_invalid")
    assert refused(make(), keyset, path="/v1/risk/other") == (401, "assertion_invalid")
    assert refused(make(), keyset, path=PATH.upper()) == (401, "assertion_invalid")
    accepted(make(), keyset, method="post")  # the method is compared in upper case


@pytest.mark.parametrize("name", ["iss", "aud", "cell", "iat", "exp", "jti", "mth", "pth"])
def test_every_claim_is_required(volume, frozen_now, name):
    assert refused(hand_made(volume, **{name: ...}), volume.keyset()) == (401, "assertion_invalid")


@pytest.mark.parametrize("over", [
    {"extra": 1}, {"sub": "person:x"}, {"aud": ["query-api", "llm-gateway"]}, {"aud": None},
    {"jti": "short"}, {"jti": "G" * 32}, {"jti": "A" * 32}, {"jti": "a" * 32 + "\n"}, {"jti": 5},
    {"iss": None}, {"iss": ["agent-risk-m001"]}, {"mth": None}, {"pth": 7}, {"cell": ["eu"]},
])
def test_claims_of_the_wrong_shape_are_refused(volume, frozen_now, over):
    assert refused(hand_made(volume, **over), volume.keyset()) == (401, "assertion_invalid")


def test_the_checks_come_in_the_order_of_the_contract(volume, tmp_path):
    """One token that fails several checks is refused with the code of the first."""
    keyset = volume.keyset()
    clock.freeze(at(1000))
    # expired AND wrong audience AND wrong cell AND wrong path -> expired (check 3)
    token = hand_made(volume, aud="llm-gateway", cell="us", pth="/v1/x")
    assert refused(token, keyset) == (401, "assertion_expired")
    clock.freeze(NOW)
    # wrong audience AND wrong cell AND wrong path -> wrong audience (check 4)
    assert refused(token, keyset) == (401, "assertion_wrong_audience")
    # wrong cell AND wrong path -> wrong cell (check 5)
    assert refused(hand_made(volume, cell="us", pth="/v1/x"), keyset) == (403, "wrong_cell")
    # wrong path, already seen -> invalid (check 6) comes before replayed (check 7)
    cache = ReplayCache()
    accepted(hand_made(volume, jti="e" * 32), keyset, replay=cache)
    assert refused(hand_made(volume, jti="e" * 32, pth="/v1/x"), keyset, replay=cache) == (401, "assertion_invalid")
    assert refused(hand_made(volume, jti="e" * 32), keyset, replay=cache) == (401, "assertion_replayed")


def test_a_refusal_message_holds_no_token_content(volume, frozen_now):
    with pytest.raises(IfpError) as error:
        accepted(hand_made(volume, aud="llm-gateway"), volume.keyset())
    assert "llm-gateway" not in error.value.message and "agent-risk" not in error.value.message
    assert error.value.audit_ref is None


# ---------------------------------------------------------------- xregion-broker: two cells in one assertion
#
# api/xregion-broker.md, 5.1, and its test case X10. The key id names the cell of the key
# (the caller's cell); the claim "cell" names the cell of the called service.

LEGS = "/v1/legs"


def broker_accepts(token, keysets, method="POST", path=LEGS, **kw) -> Caller:
    return verify_assertion(token, method, path, keysets, audience="xregion-broker", cell="global", **kw)


def broker_refuses(token, keysets, method="POST", path=LEGS, **kw) -> tuple[int, str]:
    with pytest.raises(IfpError) as error:
        broker_accepts(token, keysets, method, path, **kw)
    return error.value.status, error.value.code


def to_broker(cells, key_cell="eu", identity="ask-service", *, key=None, kid=None, **claims) -> str:
    """An assertion to the broker built by hand, as the contract defines it: signed with the
    key of `key_cell` (the caller's cell), the claim "cell" is "global" unless given."""
    full = {"iss": identity, "aud": "xregion-broker", "cell": "global", "iat": T0, "exp": T0 + 60,
            "jti": __import__("secrets").token_hex(16), "mth": "POST", "pth": LEGS}
    full.update(claims)
    return _jws.encode("ifp-sa+jwt", kid or f"{key_cell}.{identity}.assertion", full,
                       key or cells.key(key_cell, identity))


def test_a_cell_service_makes_the_assertion_the_broker_wants(two_cells, be, be_broker, frozen_now):
    from ifp_common import keys

    for cell in ("eu", "us"):
        be(two_cells.volumes[cell], "ask-service")
        token = make_assertion("xregion-broker", "POST", LEGS, cell="global")
        assert jwt.get_unverified_header(token)["kid"] == f"{cell}.ask-service.assertion"  # the caller's cell
        claims = jwt.decode(token, options={"verify_signature": False})
        assert claims["cell"] == "global" and claims["aud"] == "xregion-broker" and claims["iss"] == "ask-service"

        be_broker(two_cells)
        caller = verify_assertion(token, "POST", LEGS, keys.load_keysets())  # audience and cell from the environment
        assert caller == Caller("ask-service", claims["jti"], cell=cell)  # the broker learns the caller's cell

    # A hand-built one, exactly as the contract writes it, is accepted too.
    assert broker_accepts(to_broker(two_cells, "us", "query-api"), keys.load_keysets()).cell == "us"


def test_x10_what_the_broker_refuses(two_cells, be_broker, frozen_now):
    from ifp_common import keys

    be_broker(two_cells)
    keysets = keys.load_keysets()
    stranger = ed25519.Ed25519PrivateKey.generate()

    # signed with a key of neither cell
    assert broker_refuses(to_broker(two_cells, key=stranger), keysets) == (401, "assertion_invalid")
    assert broker_refuses(to_broker(two_cells, identity="intruder", key=stranger), keysets) == (
        401, "assertion_invalid")
    # the US key of a service under its EU key id, and the other way round
    assert broker_refuses(to_broker(two_cells, "eu", key=two_cells.key("us", "ask-service")), keysets) == (
        401, "assertion_invalid")
    assert broker_refuses(to_broker(two_cells, "us", key=two_cells.key("eu", "ask-service")), keysets) == (
        401, "assertion_invalid")
    # a key id that names no cell with keys
    for kid in ("global.ask-service.assertion", "xx.ask-service.assertion", "ask-service.assertion"):
        assert broker_refuses(to_broker(two_cells, kid=kid), keysets) == (401, "assertion_invalid")

    # "cell" is not "global": an assertion made out for a cell is not for the broker
    for claimed in ("eu", "us", "GLOBAL", ""):
        assert broker_refuses(to_broker(two_cells, cell=claimed), keysets) == (403, "wrong_cell"), claimed
    be_ordinary = AssertionSigner("ask-service", "eu", two_cells.key("eu", "ask-service"))
    assert broker_refuses(be_ordinary.make("xregion-broker", "POST", LEGS), keysets) == (403, "wrong_cell")

    # addressed to another service
    assert broker_refuses(to_broker(two_cells, aud="session-service"), keysets) == (401, "assertion_wrong_audience")

    # used twice; and there is ONE store of one-time ids for both cells
    once = to_broker(two_cells)
    assert broker_accepts(once, keysets).identity == "ask-service"
    assert broker_refuses(once, keysets) == (401, "assertion_replayed")
    assert broker_accepts(to_broker(two_cells, "eu", jti="b" * 32), keysets).cell == "eu"
    assert broker_refuses(to_broker(two_cells, "us", jti="b" * 32), keysets) == (401, "assertion_replayed")

    # the other checks are the ordinary ones
    assert broker_refuses(to_broker(two_cells), keysets, method="GET") == (401, "assertion_invalid")
    assert broker_refuses(to_broker(two_cells, exp=T0 + 61), keysets) == (401, "assertion_expired")
    assert broker_refuses(None, keysets) == (401, "assertion_missing")
    # key sets that do not hold the named cell, or hold it under the wrong name
    assert broker_refuses(to_broker(two_cells, "us"), {"eu": keysets["eu"]}) == (401, "assertion_invalid")
    assert broker_refuses(to_broker(two_cells, "us"), {"us": keysets["eu"], "eu": keysets["us"]}) == (
        401, "assertion_invalid")


def test_a_service_of_a_cell_does_not_take_what_is_made_out_for_the_broker(two_cells, frozen_now):
    """The rule for everyone but the broker is unchanged: the claim names this cell and the
    key is a key of this cell, even when the service is handed the keys of both cells."""
    from ifp_common import keys

    eu_keys = keys.KeySet.load(two_cells.volumes["eu"].mount("verifier-only"), cell="eu")
    us_keys = keys.KeySet.load(two_cells.volumes["us"].mount("verifier-only"), cell="us")
    both = {"eu": eu_keys, "us": us_keys}

    def refused_in_eu(token, held) -> tuple[int, str]:
        with pytest.raises(IfpError) as error:
            verify_assertion(token, "POST", LEGS, held, audience="xregion-broker", cell="eu")
        return error.value.status, error.value.code

    for_broker = to_broker(two_cells, "eu")
    assert refused_in_eu(for_broker, eu_keys) == (403, "wrong_cell")
    assert refused_in_eu(for_broker, both) == (403, "wrong_cell")
    # a US key with the claim "eu": a good signature, but not a key of this cell
    us_made = to_broker(two_cells, "us", cell="eu")
    assert refused_in_eu(us_made, eu_keys) == (403, "wrong_cell")
    assert refused_in_eu(us_made, both) == (403, "wrong_cell")
    # the ordinary case still works with both key sets in hand
    assert verify_assertion(to_broker(two_cells, "eu", cell="eu"), "POST", LEGS, both,
                            audience="xregion-broker", cell="eu").cell == "eu"
    with pytest.raises(ValueError):
        verify_assertion(for_broker, "POST", LEGS, eu_keys, audience="xregion-broker", cell="mars")


def test_the_broker_signs_with_the_key_of_the_cell_it_calls(two_cells, be_broker, frozen_now):
    from ifp_common import keys

    be_broker(two_cells)
    path = "/v1/xregion-sessions"
    for cell, other in (("eu", "us"), ("us", "eu")):
        token = make_assertion("session-service", "POST", path, cell=cell)
        assert jwt.get_unverified_header(token)["kid"] == f"{cell}.xregion-broker.assertion"
        claims = jwt.decode(token, two_cells.key(cell, "xregion-broker").public_key(), algorithms=["EdDSA"],
                            options={"verify_exp": False, "verify_aud": False, "verify_iat": False})
        assert claims["iss"] == "xregion-broker" and claims["cell"] == cell and claims["aud"] == "session-service"

        # session-service of that cell accepts it as an ordinary assertion ...
        held = keys.KeySet.load(two_cells.volumes[cell].mount("verifier-only"), cell=cell)
        caller = verify_assertion(token, "POST", path, held, audience="session-service", cell=cell)
        assert caller == Caller("xregion-broker", claims["jti"], cell=cell)
        # ... and the other cell does not
        elsewhere = keys.KeySet.load(two_cells.volumes[other].mount("verifier-only"), cell=other)
        again = make_assertion("session-service", "POST", path, cell=cell)
        with pytest.raises(IfpError) as error:
            verify_assertion(again, "POST", path, elsewhere, audience="session-service", cell=other)
        assert (error.value.status, error.value.code) == (403, "wrong_cell")

    # The broker has no key of its own cell: it must say which cell it calls.
    for cell in (None, "global", "mars"):
        with pytest.raises(ValueError):
            make_assertion("session-service", "POST", path, cell=cell)
    with pytest.raises(ValueError):
        AssertionSigner.from_env()
    assert AssertionSigner.from_env(cell="us").kid == "us.xregion-broker.assertion"
    assert AssertionSigner.from_env(two_cells.broker_keys_dir, cell="eu").kid == "eu.xregion-broker.assertion"


def test_a_service_of_one_cell_cannot_address_the_other_cell(two_cells, be, frozen_now):
    be(two_cells.volumes["eu"], "ask-service")
    for cell in ("us", "mars", "GLOBAL", ""):
        with pytest.raises(ValueError):
            make_assertion("session-service", "POST", "/v1/sessions", cell=cell)
    with pytest.raises(ValueError):
        AssertionSigner.from_env(cell="us")
    one = AssertionSigner.from_env()
    with pytest.raises(ValueError):
        one.make("session-service", "POST", "/v1/sessions", cell="us")
    # its own cell, named or not, is the ordinary assertion
    for token in (make_assertion("session-service", "POST", "/v1/sessions", cell="eu"),
                  make_assertion("session-service", "POST", "/v1/sessions"),
                  one.make("session-service", "POST", "/v1/sessions", cell="eu")):
        assert jwt.decode(token, options={"verify_signature": False})["cell"] == "eu"
        assert jwt.get_unverified_header(token)["kid"] == "eu.ask-service.assertion"
