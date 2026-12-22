import asyncio
import re

import fastapi
import pydantic
import pytest
from fastapi.testclient import TestClient

from ifp_common import settings
from ifp_common.app import create_app
from ifp_common.errors import IfpError, error_body, install_error_handlers
from ifp_common.health import health_router
from ifp_common.settings import BaseSettings
from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE, create_stub_app, run_stub_job

HEADER = "X-IFP-Request-Id"


def make_app(**kwargs) -> fastapi.FastAPI:
    return create_app(settings.load(BaseSettings), **kwargs)


# ---------------------------------------------------------------- errors


def test_error_body_shape():
    assert error_body("session_closed", "This session has been closed.") == {
        "error": {"code": "session_closed", "message": "This session has been closed.", "audit_ref": None}
    }
    assert error_body("x", "y", "evt_" + "0" * 32)["error"]["audit_ref"] == "evt_" + "0" * 32


def test_ifp_error_checks_its_arguments():
    with pytest.raises(ValueError):
        IfpError(200, "not_an_error", "A success is not an error.")
    with pytest.raises(ValueError):
        IfpError(403, "Not-Snake", "The code must be snake_case.")


def test_ifp_error_becomes_its_status_and_body():
    app = make_app()

    @app.get("/v1/refuse")
    async def refuse():
        raise IfpError(403, "policy_denied", "The policy does not allow this.", "evt_" + "1" * 32)

    response = TestClient(app).get("/v1/refuse")
    assert response.status_code == 403
    assert response.json() == {
        "error": {
            "code": "policy_denied",
            "message": "The policy does not allow this.",
            "audit_ref": "evt_" + "1" * 32,
        }
    }


def test_validation_error_is_422_and_does_not_echo_the_request():
    app = make_app()

    class Body(pydantic.BaseModel):
        limit: int

    @app.post("/v1/things")
    async def things(body: Body):
        return {"ok": True}

    response = TestClient(app).post("/v1/things", json={"limit": "the secret question text"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"
    assert response.json()["error"]["audit_ref"] is None
    assert set(response.json()) == {"error"}
    assert "secret question" not in response.text


def test_unknown_path_is_404_not_found_and_wrong_method_is_405():
    app = make_app()

    @app.get("/v1/only-get")
    async def only_get():
        return {"ok": True}

    client = TestClient(app)
    missing = client.get("/v1/nothing-here")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    wrong = client.post("/v1/only-get")
    assert wrong.status_code == 405
    assert wrong.json()["error"]["code"] == "method_not_allowed"


def test_anything_else_is_500_internal_error_without_details(capsys):
    app = make_app()

    @app.get("/v1/broken")
    async def broken():
        raise RuntimeError("the secret fact value 4.2")

    response = TestClient(app).get("/v1/broken")
    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": "An internal error occurred.", "audit_ref": None}
    }
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers[HEADER])
    out = capsys.readouterr().out
    assert "secret fact value" not in out
    assert '"event": "internal_error"' in out
    assert "RuntimeError" in out


def test_handlers_alone_also_give_500_without_the_middleware():
    # A plain FastAPI application that only calls install_error_handlers().
    app = fastapi.FastAPI()
    install_error_handlers(app)

    @app.get("/v1/broken")
    async def broken():
        raise RuntimeError("the secret fact value 4.2")

    response = TestClient(app, raise_server_exceptions=False).get("/v1/broken")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret fact value" not in response.text


# ---------------------------------------------------------------- health


def test_healthz_body_is_exact():
    response = TestClient(make_app()).get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "unit-test", "cell": "eu"}


def test_readyz_without_checks_is_ready():
    response = TestClient(make_app()).get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {}}


def test_readyz_reports_each_check():
    async def yes() -> bool:
        return True

    async def no() -> bool:
        return False

    ready = TestClient(make_app(ready_checks={"database": yes})).get("/readyz")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "checks": {"database": True}}

    not_ready = TestClient(make_app(ready_checks={"database": yes, "audit": no})).get("/readyz")
    assert not_ready.status_code == 503
    assert not_ready.json() == {"status": "not_ready", "checks": {"database": True, "audit": False}}


def test_a_check_that_raises_or_hangs_counts_as_not_ready(monkeypatch, capsys):
    import ifp_common.health as health

    monkeypatch.setattr(health, "CHECK_TIMEOUT_SECONDS", 0.05)

    async def raises() -> bool:
        raise ConnectionError("cannot reach it")

    async def hangs() -> bool:
        await asyncio.sleep(5)
        return True

    app = fastapi.FastAPI()
    app.include_router(health_router({"raises": raises, "hangs": hangs}))
    response = TestClient(app).get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"raises": False, "hangs": False}}


def test_no_documentation_pages():
    client = TestClient(make_app())
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


# ---------------------------------------------------------------- request id


def test_a_request_without_an_id_gets_one():
    response = TestClient(make_app()).get("/healthz")
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers[HEADER])


def test_an_incoming_id_is_returned_unchanged():
    incoming = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    response = TestClient(make_app()).get("/healthz", headers={HEADER: incoming})
    assert response.headers[HEADER] == incoming


@pytest.mark.parametrize("bad", ["short", "0F3B6C1D2E4A49B5A7C8D9E0F1A2B3C4", "g" * 32, "0" * 33])
def test_a_malformed_incoming_id_is_replaced(bad):
    response = TestClient(make_app()).get("/healthz", headers={HEADER: bad})
    assert response.headers[HEADER] != bad
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers[HEADER])


def test_every_log_line_of_a_request_has_the_request_id(log_lines):
    app = make_app()
    incoming = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    TestClient(app).get("/v1/nothing-here", headers={HEADER: incoming})
    lines = [line for line in log_lines() if line["event"] == "http.request"]
    assert len(lines) == 1
    assert lines[0]["ids"] == {"request_id": incoming}
    assert lines[0]["detail"]["status"] == 404
    assert lines[0]["detail"]["method"] == "GET"
    assert "path" not in lines[0]["detail"]  # a path can carry business identifiers


def test_health_requests_are_not_logged_at_info(log_lines):
    TestClient(make_app()).get("/healthz")
    assert [line for line in log_lines() if line["event"] == "http.request"] == []


# ---------------------------------------------------------------- stubs


def stub_client() -> TestClient:
    return TestClient(create_stub_app(settings.load(BaseSettings)))


def test_stub_health_paths_answer_200():
    client = stub_client()
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200


@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
def test_head_on_a_health_path_answers_like_get_without_a_body(path):
    for client in (stub_client(), TestClient(make_app())):
        response = client.head(path)
        assert response.status_code == 200
        assert response.content == b""
        assert client.post(path).status_code in (405, 501)    # only GET and HEAD are health


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("path", ["/", "/v1/sessions", "/v1/a/b/c", "/docs", "/openapi.json", "/mcp"])
def test_stub_answers_501_with_the_standard_body_everywhere_else(method, path):
    response = stub_client().request(method, path)
    assert response.status_code == 501
    assert response.json() == {
        "error": {"code": "not_implemented", "message": NOT_IMPLEMENTED_MESSAGE, "audit_ref": None}
    }
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers[HEADER])


def test_stub_logs_started_at_start(log_lines):
    with stub_client():
        pass
    events = [line for line in log_lines() if line["event"] == "service.started"]
    assert len(events) == 1
    assert events[0]["detail"] == {"stub": True}


def test_stub_job_logs_one_line_and_returns_0(log_lines):
    assert run_stub_job(settings.load(BaseSettings)) == 0
    lines = log_lines()
    assert len(lines) == 1
    assert lines[0]["event"] == "skeleton"
    assert lines[0]["detail"] == {"message": "skeleton: nothing to do yet"}


def test_a_stub_job_does_not_load_fastapi():
    # Jobs start faster and use less memory when the web framework stays out.
    import subprocess
    import sys

    code = (
        "import sys; from ifp_common import settings; from ifp_common.settings import BaseSettings; "
        "from ifp_common.stub import run_stub_job; run_stub_job(settings.load(BaseSettings)); "
        "sys.exit(1 if 'fastapi' in sys.modules or 'starlette' in sys.modules else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], capture_output=True).returncode == 0


def test_body_for_status():
    from ifp_common.errors import body_for_status

    assert body_for_status(404)["error"]["code"] == "not_found"
    assert body_for_status(405)["error"]["code"] == "method_not_allowed"
    assert body_for_status(422)["error"]["code"] == "validation_failed"
    assert body_for_status(500)["error"]["code"] == "internal_error"
    assert body_for_status(503)["error"]["code"] == "internal_error"
    assert body_for_status(400)["error"]["code"] == "request_refused"
    assert body_for_status(403)["error"]["audit_ref"] is None


def test_ifp_error_and_error_body_do_not_load_fastapi():
    # The Django portal and the jobs use them without the web framework of the services.
    import subprocess
    import sys

    code = (
        "import sys; from ifp_common.errors import IfpError, error_body, body_for_status; "
        "IfpError(403, 'policy_denied', 'No.').body(); body_for_status(404); "
        "sys.exit(1 if 'fastapi' in sys.modules or 'starlette' in sys.modules else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], capture_output=True).returncode == 0
