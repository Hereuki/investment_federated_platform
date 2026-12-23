"""The forward proxy (docs/contracts/api/llm-egress.md, sections 4 to 6 and 8). See TESTPLAN.md:
cases P1 to P12 are the contract's tests 1 to 10; P13 to P20 the rest of the contract.
The stack cases (contract tests 11 and 12) run in services/llm-gateway/checks/hosted_stack_check.sh."""

import asyncio
import json
import socket
import time

import httpx
import pytest

from conftest import body_of, read_until_closed, status_of

MESSAGE = b'{"model": "claude-opus-5-5", "marker": "BODY-MARKER-7Q"}'


def forward(port: int, *, host: str = "127.0.0.1", extra: bytes = b"", body: bytes = MESSAGE,
            path: str = "/v1/messages?beta=true") -> bytes:
    return (f"POST http://{host}:{port}{path} HTTP/1.1\r\nHost: {host}:{port}\r\n".encode()
            + b"x-api-key: fake-key\r\nContent-Type: application/json\r\n" + extra
            + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)


# ------------------------------------------------------------------ P1 CONNECT to the allowed pair


def test_p1_connect_to_the_allowed_pair_opens_a_tunnel_and_bytes_pass_unchanged(proxy, upstream):
    running = proxy()
    with running.connect() as conn:
        conn.sendall(f"CONNECT 127.0.0.1:{upstream.port} HTTP/1.1\r\nHost: 127.0.0.1:{upstream.port}\r\n\r\n".encode())
        assert conn.recv(4096) == b"HTTP/1.1 200 Connection established\r\n\r\n"
        inner = (b"POST /v1/messages HTTP/1.1\r\nHost: x\r\nContent-Length: " + str(len(MESSAGE)).encode()
                 + b"\r\nConnection: close\r\n\r\n" + MESSAGE)
        conn.sendall(inner)
        answer = read_until_closed(conn)
    assert status_of(answer) == 200 and body_of(answer) == {"got": len(MESSAGE)}
    assert upstream.requests[-1]["body"] == MESSAGE and upstream.requests[-1]["line"] == "POST /v1/messages HTTP/1.1"


# ------------------------------------------------------------------ P2 absolute-URI forwarding


def test_p2_an_absolute_uri_request_is_forwarded_with_method_path_body_and_key_unchanged(proxy, upstream):
    running = proxy()
    hop = b"Proxy-Authorization: Basic eDp5\r\nProxy-Connection: keep-alive\r\nKeep-Alive: 5\r\nTE: trailers\r\n" \
          b"Trailer: x\r\nUpgrade: h2c\r\nX-IFP-Assertion: not-checked\r\nX-Custom: kept\r\n"
    answer = running.exchange(forward(upstream.port, extra=hop))
    assert status_of(answer) == 200 and body_of(answer) == {"got": len(MESSAGE)}
    got = upstream.requests[-1]
    assert got["line"] == "POST /v1/messages?beta=true HTTP/1.1" and got["body"] == MESSAGE
    assert got["headers"]["x-api-key"] == "fake-key" and got["headers"]["x-custom"] == "kept"
    assert got["headers"]["x-ifp-assertion"] == "not-checked"
    assert got["headers"]["host"] == f"127.0.0.1:{upstream.port}"
    for gone in ("proxy-authorization", "proxy-connection", "connection", "keep-alive", "te", "trailer",
                 "transfer-encoding", "upgrade"):
        assert gone not in got["headers"], gone


def test_p2_a_chunked_request_body_is_sent_on_whole(proxy, upstream):
    running = proxy()
    request = (f"POST http://127.0.0.1:{upstream.port}/v1/messages HTTP/1.1\r\nHost: x\r\n"
               "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n").encode() + b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n"
    answer = running.exchange(request)
    assert status_of(answer) == 200 and upstream.requests[-1]["body"] == b"hello world"
    assert upstream.requests[-1]["headers"]["content-length"] == "11"


def test_p2_a_chunked_answer_is_streamed_back_unchanged(proxy, upstream):
    running = proxy()
    answer = running.exchange(f"GET http://127.0.0.1:{upstream.port}/chunked HTTP/1.1\r\nHost: x\r\n"
                              "Connection: close\r\n\r\n".encode())
    assert answer.endswith(b"5\r\nhello\r\n1\r\n \r\n5\r\nworld\r\n0\r\n\r\n")
    assert b"Transfer-Encoding: chunked" in answer


def test_p2_an_answer_until_close_is_streamed_back(proxy, upstream):
    running = proxy()
    answer = running.exchange(f"GET http://127.0.0.1:{upstream.port}/close HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    assert answer.endswith(b"until-close")


def test_p2_two_requests_on_one_connection(proxy, upstream):
    running = proxy()
    one = (f"POST http://127.0.0.1:{upstream.port}/v1/messages HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\nab").encode()
    with running.connect() as conn:
        conn.sendall(one)
        first = conn.recv(65536)
        conn.sendall(one.replace(b"\r\n\r\nab", b"\r\nConnection: close\r\n\r\nab"))
        second = read_until_closed(conn)
    assert status_of(first) == 200 and status_of(second) == 200 and len(upstream.requests) == 2


def test_p2_httpx_through_the_proxy_reaches_the_allowed_destination(proxy, upstream):
    running = proxy()
    with httpx.Client(proxy=running.url, trust_env=False, timeout=10) as client:
        response = client.post(f"http://127.0.0.1:{upstream.port}/v1/messages", content=MESSAGE,
                               headers={"x-api-key": "fake-key"})
    assert response.status_code == 200 and upstream.requests[-1]["body"] == MESSAGE


# ------------------------------------------------------------------ P3-P6 the barrier


def _refused(answer: bytes) -> bool:
    return status_of(answer) == 403 and body_of(answer) == {"error": {
        "code": "egress_host_not_allowed", "message": "This destination is not on the allow-list of this cell.",
        "audit_ref": None}}


def test_p3_connect_to_another_host_is_403_and_opens_no_outward_connection(proxy, upstream):
    running = proxy()
    opened = []

    async def never(host, port, **kw):
        opened.append((host, port))
        raise OSError("must not be called")

    running.proxy.opener = never
    answer = running.exchange(b"CONNECT example.org:443 HTTP/1.1\r\nHost: example.org:443\r\n\r\n")
    assert _refused(answer) and opened == []
    assert b"Connection: close" in answer


def test_p3_httpx_connect_to_another_host_is_refused(proxy, upstream):
    running = proxy()
    with httpx.Client(proxy=running.url, trust_env=False, timeout=10) as client:
        with pytest.raises(httpx.ProxyError):
            client.get("https://example.org/")


def test_p3_forward_to_another_host_is_403(proxy, upstream):
    running = proxy()
    assert _refused(running.exchange(forward(80, host="example.org")))
    assert upstream.requests == []


def test_p4_the_allowed_host_with_another_port_is_403(proxy, upstream):
    running = proxy()
    assert _refused(running.exchange(f"CONNECT 127.0.0.1:{upstream.port + 1} HTTP/1.1\r\n\r\n".encode()))
    assert _refused(running.exchange(forward(upstream.port + 1)))


def test_p5_the_address_of_the_allowed_name_is_403(proxy, upstream):
    running = proxy(f"localhost:{upstream.port}")
    assert _refused(running.exchange(f"CONNECT 127.0.0.1:{upstream.port} HTTP/1.1\r\n\r\n".encode()))
    assert _refused(running.exchange(forward(upstream.port, host="127.0.0.1")))
    assert upstream.requests == []


@pytest.mark.parametrize("host", ["sub.localhost", "localhost.", "LOCALHOST.example", "localhost.example.org",
                                  "xlocalhost"])
def test_p6_a_subdomain_a_trailing_dot_and_other_names_are_403(proxy, upstream, host):
    running = proxy(f"localhost:{upstream.port}")
    assert _refused(running.exchange(f"CONNECT {host}:{upstream.port} HTTP/1.1\r\n\r\n".encode()))
    assert _refused(running.exchange(forward(upstream.port, host=host)))


def test_p6_a_host_header_naming_the_allowed_host_does_not_help(proxy, upstream):
    running = proxy()
    request = (f"POST http://example.org:{upstream.port}/v1/messages HTTP/1.1\r\n"
               f"Host: 127.0.0.1:{upstream.port}\r\nContent-Length: 0\r\n\r\n").encode()
    assert _refused(running.exchange(request))
    assert _refused(running.exchange(f"CONNECT example.org:443 HTTP/1.1\r\nHost: 127.0.0.1:{upstream.port}\r\n\r\n"
                                     .encode()))


def test_p6_upper_case_letters_of_the_allowed_host_itself_are_accepted(proxy, upstream):
    running = proxy(f"localhost:{upstream.port}")
    answer = running.exchange(forward(upstream.port, host="LocalHost"))
    assert status_of(answer) == 200
    assert upstream.requests[-1]["headers"]["host"] == f"localhost:{upstream.port}"


# ------------------------------------------------------------------ P7 scheme, P8 settings (test_start.py)


@pytest.mark.parametrize("line", [b"GET https://127.0.0.1:443/ HTTP/1.1", b"GET ftp://127.0.0.1/x HTTP/1.1"])
def test_p7_an_absolute_uri_with_another_scheme_is_400(proxy, line):
    answer = proxy().exchange(line + b"\r\nHost: x\r\n\r\n")
    assert status_of(answer) == 400 and body_of(answer)["error"]["code"] == "bad_request"


@pytest.mark.parametrize("raw", [b"NONSENSE\r\n\r\n", b"get http://x/ HTTP/1.1\r\n\r\n", b"GET x HTTP/1.1\r\n\r\n",
                                 b"CONNECT nohostport HTTP/1.1\r\n\r\n", b"GET / SPDY/3\r\n\r\n",
                                 b"CONNECT 127.0.0.1:99999 HTTP/1.1\r\n\r\n"])
def test_p7_a_malformed_request_line_is_400(proxy, raw):
    answer = proxy().exchange(raw)
    assert status_of(answer) == 400 and body_of(answer)["error"]["code"] == "bad_request"


# ------------------------------------------------------------------ P9 the destination is down


def test_p9_the_allowed_destination_down_is_502(proxy, upstream):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free = probe.getsockname()[1]
    running = proxy(f"127.0.0.1:{free}")
    for request in (f"CONNECT 127.0.0.1:{free} HTTP/1.1\r\n\r\n".encode(), forward(free)):
        answer = running.exchange(request)
        assert status_of(answer) == 502 and body_of(answer)["error"]["code"] == "egress_upstream_unreachable"


def test_p9_no_connection_in_time_is_504(proxy, upstream):
    running = proxy(connect_timeout=0.3)

    async def slow(host, port, **kw):
        await asyncio.sleep(5)

    running.proxy.opener = slow
    answer = running.exchange(f"CONNECT 127.0.0.1:{upstream.port} HTTP/1.1\r\n\r\n".encode())
    assert status_of(answer) == 504 and body_of(answer)["error"]["code"] == "egress_upstream_timeout"


def test_p9_an_answer_dropped_upstream_is_dropped_for_the_client_too(proxy, upstream):
    running = proxy()
    answer = running.exchange(f"GET http://127.0.0.1:{upstream.port}/drop HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    assert answer.startswith(b"HTTP/1.1 200") and answer.endswith(b"5\r\nhello\r\n")  # no last chunk
    with httpx.Client(proxy=running.url, trust_env=False, timeout=10) as client:
        with pytest.raises(httpx.HTTPError):
            client.get(f"http://127.0.0.1:{upstream.port}/drop").read()


# ------------------------------------------------------------------ P10 the log lines


def test_p10_one_log_line_per_connection_with_host_port_counts_and_duration_only(proxy, upstream, capsys):
    running = proxy()
    capsys.readouterr()
    running.exchange(forward(upstream.port))
    running.exchange(b"CONNECT example.org:443 HTTP/1.1\r\nHost: example.org:443\r\nX-Secret: s3cr3t\r\n\r\n")
    time.sleep(0.2)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if '"egress.connection"' in line]
    assert len(lines) == 2
    first, second = (line["detail"] for line in lines)
    assert first["kind"] == "forward" and first["host"] == "127.0.0.1" and first["port"] == upstream.port
    assert first["allowed"] is True and first["outcome"] == "closed" and first["bytes_up"] > 0 and first["bytes_down"] > 0
    assert second == dict(second, kind="connect", host="example.org", port=443, allowed=False, outcome="refused")
    assert set(first) == {"kind", "host", "port", "allowed", "outcome", "bytes_up", "bytes_down", "duration_ms"}
    text = json.dumps(lines)
    for leaked in ("/v1/messages", "beta=true", "fake-key", "BODY-MARKER-7Q", "s3cr3t", "x-api-key"):
        assert leaked not in text, leaked


# ------------------------------------------------------------------ P13-P20 the rest of the contract


def test_p13_healthz_and_readyz(proxy):
    running = proxy()
    health = running.exchange(b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
    assert status_of(health) == 200 and body_of(health) == {"status": "ok", "service": "llm-egress", "cell": "eu"}
    ready = running.exchange(b"GET /readyz HTTP/1.1\r\nHost: localhost\r\n\r\n")
    assert status_of(ready) == 200 and body_of(ready) == {"status": "ready", "checks": {"config": True}}


def test_p13_the_platform_health_probe_reads_a_200_line(proxy):
    running = proxy()
    with running.connect() as conn:
        conn.sendall(b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
        line = conn.makefile("rb").readline()
    assert b" 200 " in line


@pytest.mark.parametrize("path", [b"/", b"/v1/messages", b"/healthz/x"])
def test_p14_an_unknown_own_path_is_404(proxy, path):
    answer = proxy().exchange(b"GET " + path + b" HTTP/1.1\r\nHost: x\r\n\r\n")
    assert status_of(answer) == 404 and body_of(answer)["error"] == {
        "code": "not_found", "message": "Nothing was found at this address.", "audit_ref": None}


def test_p15_one_connection_more_than_the_limit_is_503_egress_busy(proxy, upstream):
    running = proxy(max_connections=2)
    held = [running.connect(), running.connect()]
    try:
        time.sleep(0.2)
        answer = running.exchange(b"GET /healthz HTTP/1.1\r\n\r\n")
        assert status_of(answer) == 503 and body_of(answer)["error"]["code"] == "egress_busy"
    finally:
        for conn in held:
            conn.close()
    time.sleep(0.2)
    assert status_of(running.exchange(b"GET /healthz HTTP/1.1\r\n\r\n")) == 200


def test_p16_a_silent_tunnel_is_closed_after_the_idle_time(proxy, upstream, capsys):
    running = proxy(idle_timeout=0.5)
    with running.connect() as conn:
        conn.sendall(f"CONNECT 127.0.0.1:{upstream.port} HTTP/1.1\r\n\r\n".encode())
        assert conn.recv(4096).startswith(b"HTTP/1.1 200")
        started = time.monotonic()
        assert read_until_closed(conn) == b""
        assert time.monotonic() - started < 3
    time.sleep(0.2)
    assert '"outcome": "idle"' in capsys.readouterr().out


def test_p17_a_silent_client_without_a_request_is_closed_after_the_idle_time(proxy):
    running = proxy(idle_timeout=0.5)
    with running.connect() as conn:
        started = time.monotonic()
        assert read_until_closed(conn) == b""
        assert time.monotonic() - started < 3


def test_p18_a_head_that_is_too_long_is_400(proxy):
    answer = proxy().exchange(b"GET /healthz HTTP/1.1\r\nX-Long: " + b"a" * 70000 + b"\r\n\r\n")
    assert status_of(answer) == 400
