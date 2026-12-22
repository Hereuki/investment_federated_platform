"""The barrier checks of section 4 on a verified session token (TESTPLAN row 4): holder,
agent, wall scope and run. Signature and times are the library's (verify_session_token)."""

from types import SimpleNamespace

import pytest

from ifp_common.errors import IfpError

RUN = "run_" + "3c" * 16


def claims(**over):
    base = {"holder": "agent-risk-m001", "kind": "agent", "agent": "risk", "wall_scope": "eu-m001", "run": RUN}
    return SimpleNamespace(**(base | over))


@pytest.fixture
def check(client, monkeypatch):
    import app.main as main

    def run(token_claims, run_id=RUN):
        monkeypatch.setattr(main, "bearer_token", lambda request: ("t", True))
        monkeypatch.setattr(main, "keyset_of", lambda app: None)
        monkeypatch.setattr(main, "verify_session_token", lambda *a, **k: token_claims)
        return main._check_token(SimpleNamespace(app=None), run_id)

    return run


def test_the_own_token_passes(check):
    assert check(claims())[1].wall_scope == "eu-m001"


@pytest.mark.parametrize("over,code", [
    ({"holder": "agent-risk-m002"}, "session_holder_mismatch"),
    ({"wall_scope": "eu-m002"}, "wrong_agent_container"),
    ({"agent": "client"}, "wrong_agent_container"),
    ({"kind": "person"}, "wrong_agent_container"),
])
def test_a_token_of_another_container_agent_or_wall_scope_is_refused(check, over, code):
    with pytest.raises(IfpError) as refused:
        check(claims(**over))
    assert (refused.value.status, refused.value.code) == (403, code)


def test_a_run_id_that_is_not_the_tokens_is_refused(check):
    with pytest.raises(IfpError) as refused:
        check(claims(), run_id="run_" + "0" * 32)
    assert (refused.value.status, refused.value.code) == (422, "validation_failed")
