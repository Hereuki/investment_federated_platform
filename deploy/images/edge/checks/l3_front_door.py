"""The tester of the front door's L3 project (checks/compose.l3.yaml), run by checks/l3.sh.

It shares the network namespace of `edge`, so http://localhost:8080, :8081 and :8082 are the
door, as for a person's browser; behind the door, Docker's names portal-eu, portal-us and
keycloak lead to the stand-ins of checks/l3_stub.py, which answer with what they received.

    EDG-11, E13  one event per second upstream: each arrives within 200 ms of being sent; then
                 120 seconds of silence and one more event: the connection stays open
    E7, E8, E9   platform headers and the other cell's cookies never reach a portal; no portal
                 cookie reaches Keycloak (through Docker's networks and names, not 127.0.0.1)
    EDG-10       port 8080 reaches portal-eu whatever the Host header says
    E2, E11      method, path, query and Host go on unchanged; X-Forwarded-* are the door's

One line "ok" or "FAIL" per check; exit code 0 only when every check is ok.
"""

import http.client
import json
import sys
import time

failures = 0


def check(what, holds, detail=""):
    global failures
    if not holds:
        failures += 1
    print(f"{'ok   ' if holds else 'FAIL '} {what}{(' - ' + str(detail)) if detail else ''}")
    sys.stdout.flush()


def ask(port, method, path, headers=None, host=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    sent = {"Host": host or f"localhost:{port}"}
    sent.update(headers or {})
    connection.request(method, path, headers=sent)
    response = connection.getresponse()
    body = response.read()
    connection.close()
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    return response.status, dict(response.getheaders()), data


def got(data, name):
    return [v for k, v in (data or {}).get("headers", []) if k.lower() == name.lower()]


# ---- E2, E11: unchanged method, path, query and Host; the door's own X-Forwarded-*
status, _, data = ask(8080, "PATCH", "/api/v1/things/7?a=1&b=two")
check("E2: PATCH :8080/api/v1/things/7?a=1&b=two reaches portal-eu unchanged",
      status == 200 and data["stub"] == "portal-eu" and data["method"] == "PATCH" and data["path"] == "/api/v1/things/7?a=1&b=two", data)
check("E2: Host goes on unchanged (localhost:8080)", got(data, "Host") == ["localhost:8080"], got(data, "Host"))
check("E2: X-Forwarded-Proto http and X-Forwarded-Host localhost:8080 are written by the door",
      got(data, "X-Forwarded-Proto") == ["http"] and got(data, "X-Forwarded-Host") == ["localhost:8080"])
status, _, data = ask(8082, "POST", "/realms/ifp/login-actions/authenticate?session_code=x")
check("E11: POST :8082/realms/ifp/login-actions/authenticate reaches keycloak with Host localhost:8082",
      data and data["stub"] == "keycloak" and got(data, "Host") == ["localhost:8082"] and got(data, "X-Forwarded-Proto") == ["http"], data)

# ---- E7: platform credentials never reach a portal
forged = {"Authorization": "Bearer forged", "X-IFP-Assertion": "forged", "X-IFP-Approval": "forged",
          "X-IFP-Request-Id": "forged", "X-IFP-Remote-Authorization": "forged", "X-Forwarded-For": "1.2.3.4",
          "X-Forwarded-Host": "evil.example", "X-Forwarded-Proto": "https", "X-Forwarded-Port": "443",
          "Origin": "http://localhost:8080", "X-CSRFToken": "csrf-1", "Last-Event-ID": "7"}
for port, stub in ((8080, "portal-eu"), (8081, "portal-us")):
    status, _, data = ask(port, "POST", "/api/v1/turns", forged)
    names = {k.lower() for k, _ in (data or {}).get("headers", [])}
    check(f"E7: through {port} the request reaches {stub}", data and data["stub"] == stub, data and data["stub"])
    for name in ("authorization", "x-ifp-assertion", "x-ifp-approval", "x-ifp-request-id", "x-ifp-remote-authorization",
                 "x-forwarded-port"):
        check(f"E7: {port}: {name} does not reach {stub}", name not in names)
    check(f"E7: {port}: X-Forwarded-For is the door's (not 1.2.3.4), Host and Proto too",
          got(data, "X-Forwarded-For") not in ([], ["1.2.3.4"]) and "1.2.3.4" not in got(data, "X-Forwarded-For")[0]
          and got(data, "X-Forwarded-Host") == [f"localhost:{port}"] and got(data, "X-Forwarded-Proto") == ["http"],
          got(data, "X-Forwarded-For"))
    check(f"E7: {port}: Origin, X-CSRFToken and Last-Event-ID are kept",
          got(data, "Origin") == ["http://localhost:8080"] and got(data, "X-CSRFToken") == ["csrf-1"] and got(data, "Last-Event-ID") == ["7"])

# ---- E8, E9: cookies
jar = {"Cookie": "ifp_eu_session=a; ifp_us_session=b; ifp_eu_csrf=c; ifp_us_csrf=d; other=e"}
_, _, data = ask(8080, "GET", "/api/v1/me", jar)
check("E8: portal-eu gets its own cookies and others, never ifp_us_*", got(data, "Cookie") == ["ifp_eu_session=a; ifp_eu_csrf=c; other=e"], got(data, "Cookie"))
_, _, data = ask(8081, "GET", "/api/v1/me", jar)
check("E8: portal-us gets its own cookies and others, never ifp_eu_*", got(data, "Cookie") == ["ifp_us_session=b; ifp_us_csrf=d; other=e"], got(data, "Cookie"))
_, _, data = ask(8082, "GET", "/realms/ifp/account", {"Cookie": "ifp_eu_session=a; KEYCLOAK_IDENTITY=k; ifp_us_login=l"})
check("E9: keycloak gets its own cookie only", got(data, "Cookie") == ["KEYCLOAK_IDENTITY=k"], got(data, "Cookie"))

# ---- EDG-10
for host in ("localhost:8081", "portal-us:8000", "edge:8081"):
    _, _, data = ask(8080, "GET", "/api/v1/me", host=host)
    check(f"EDG-10: Host {host} on port 8080 -> portal-eu", data and data["stub"] == "portal-eu", data and data["stub"])

# ---- 8082: only the realm's paths
for path in ("/admin/", "/realms/master/protocol/openid-connect/token", "/metrics", "/health/ready", "/"):
    status, _, data = ask(8082, "GET", path)
    check(f"EDG-05: GET :8082{path} -> 404 from the door, keycloak not asked",
          status == 404 and data and data.get("error", {}).get("code") == "not_found")


# ---- EDG-11, E13: one event per second; then 120 seconds of silence
def stream(port, path, deadline):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=deadline)
    connection.request("GET", path, headers={"Host": f"localhost:{port}", "Accept": "text/event-stream"})
    response = connection.getresponse()
    events = []
    while True:
        line = response.readline()
        if not line:
            break
        if line.startswith(b"data: "):
            data = json.loads(line[6:])
            events.append((time.time(), data["seq"], data["sent"]))
    connection.close()
    return response, events


response, events = stream(8081, "/api/v1/ticks?n=5", 60)
lags = [round((at - sent) * 1000) for at, _, sent in events]
check(f"EDG-11: :8081 one event per second, 5 events, each read within 200 ms of being sent (lags {lags} ms)",
      [seq for _, seq, _ in events] == [1, 2, 3, 4, 5] and max(lags) < 200,
      f"{response.getheader('Content-Type')}, encoding {response.getheader('Content-Encoding') or 'none'}")
check("EDG-11: the stream is not compressed", not response.getheader("Content-Encoding"))
gaps = [round(b[0] - a[0], 2) for a, b in zip(events, events[1:])]
check(f"EDG-11: the events arrive about a second apart, not in a block (gaps {gaps} s)", all(0.8 <= g <= 1.3 for g in gaps))

started = time.time()
response, events = stream(8080, "/api/v1/ticks?n=2&gap=120", 300)
lags = [round((at - sent) * 1000) for at, _, sent in events]
silent = round(events[-1][0] - events[-2][0], 1) if len(events) >= 3 else 0
check(f"E13: :8080 after {silent} s without a byte the last event still arrives (lag {lags[-1] if lags else '-'} ms); "
      "no time limit of the door cut the stream", len(events) == 3 and silent >= 119 and lags[-1] < 200,
      f"{len(events)} events in {time.time() - started:.0f} s")

print("front door L3 tester: all ok" if failures == 0 else f"front door L3 tester: {failures} FAIL")
sys.exit(0 if failures == 0 else 1)
