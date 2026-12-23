# Test plan: llm-egress

The contract's test plan: `docs/contracts/api/llm-egress.md`, section 8 (tests 1 to 12). The
gateway's cases that need the proxy: `docs/test-plans/llm-gateway.md` (LLM-20, LLM-30, LLM-31).

## How to run

```
docker build -f services/llm-egress/Dockerfile --target test .     # L1: tests/
```

Measured (branch 29, Windows 11, Docker Desktop, with another branch's full stack running):
**L1 67 passed**, 35 seconds of tests. The image's L2 (with the gateway and the fake, in
`services/llm-gateway/checks/`) passes (integration of phase D: peak 30 MiB of 64); the L4 stack
cases are not run yet (full stack).

## L1 (tests/)

### Start, settings, stop (`test_start.py`)

| # | Case | Test |
|---|---|---|
| S1 | each required setting, when missing, is named | `test_s1_a_missing_setting_is_named` |
| S2 | a missing setting stops `python -m app.main` with exit code 1 and a plain message | `test_s2_a_missing_setting_stops_the_start_with_a_clear_message` |
| S3 | the image refuses another `IFP_SERVICE` | `test_s3_the_image_refuses_another_service_name` |
| S4 | the defaults of section 3 | `test_s4_the_settings_have_the_defaults_of_the_contract` |
| S5 | one `host:port` is accepted (a name, an IP named on purpose) | `test_s5_one_host_and_port_is_accepted` |
| S6 | contract test 8: empty, two pairs, `*`, a scheme, a path, upper case, a port out of range: exit code 2, `egress.config_invalid` | `test_s6_a_wrong_egress_allow_stops_the_start_with_exit_code_2` |
| S7 | importing the module starts nothing | `test_s7_importing_the_module_starts_nothing` |
| S8 | it serves on port 8000 (the platform's health probe reads 200) and stops with exit code 0 on SIGTERM | `test_s8_it_serves_on_port_8000_and_stops_with_exit_code_0_on_sigterm` |

### The proxy (`test_proxy.py`)

| # | Contract test | Case | Test |
|---|---|---|---|
| P1 | 1 | `CONNECT` to the allowed pair: 200, bytes pass both ways unchanged | `test_p1_*` |
| P2 | 2 | absolute-URI `POST`: method, path, query, body, the API key header and others arrive unchanged; the eight hop-by-hop headers are gone; `Host` rewritten; a chunked request body sent on whole; a chunked answer and an answer until close streamed back; two requests on one connection; httpx through the proxy | `test_p2_*` |
| P3 | 3 (barrier) | `CONNECT example.org:443`: 403 `egress_host_not_allowed`, no outward connection opened; httpx gets `ProxyError`; forwarding to another host 403 | `test_p3_*` |
| P4 | 4 (barrier) | the allowed host with another port: 403 | `test_p4_*` |
| P5 | 5 (barrier) | the address of the allowed name (`127.0.0.1` for `localhost`): 403 | `test_p5_*` |
| P6 | 6 (barrier) | a sub-domain, a trailing dot, other names: 403; a `Host` header naming the allowed host does not help; upper-case letters of the allowed host itself are accepted | `test_p6_*` |
| P7 | 7 | an absolute-URI with `https://` or another scheme: 400; malformed request lines: 400 | `test_p7_*` |
| P9 | 9 | the allowed destination down: 502; no connection in time: 504; an answer dropped upstream is dropped for the client (no last chunk; httpx raises) | `test_p9_*` |
| P10 | 10 | one log line per connection: kind, host, port, allowed, outcome, counts, duration only; no path, query, key, header or body | `test_p10_*` |
| P13 | - | `/healthz`, `/readyz`; the platform's bash probe reads a 200 status line | `test_p13_*` |
| P14 | - | an unknown own path: 404 `not_found` (the 4.5 to-do of row 29) | `test_p14_*` |
| P15 | - | one connection more than `EGRESS_MAX_CONNECTIONS`: 503 `egress_busy` | `test_p15_*` |
| P16 | - | a silent tunnel is closed after the idle time (`outcome: idle`) | `test_p16_*` |
| P17 | - | a silent client without a request is closed after the idle time | `test_p17_*` |
| P18 | - | a request head over 64 KiB: 400 | `test_p18_*` |

Contract test 9 through the gateway (503 `llm_egress_unavailable`, no local fall-back):
`services/llm-gateway/tests/test_hosted.py::test_egress_9_*` (L1, passes).

## L2 (passes, integration of phase D) and L4 (not run yet, full stack)

| Contract test | Where | What |
|---|---|---|
| 11 (barrier) | `services/llm-gateway/checks/l2_hosted.sh` step 2; `hosted_stack_check.sh` step 1 | from `llm-gateway-<cell>`, a direct connection to the fake or outside fails (no network with a route out) |
| 12 (barrier) | the same | from a container not on `<cell>-llm-out` (a stand-in in L2, `ask-service-eu` in L4), `llm-egress-<cell>:8000` cannot be reached |
| LLM-30 | the same | from the gateway through the proxy: another host 403, CONNECT refused (in L4 also `api.anthropic.com:443`, since profile `test` allows only the fake), the fake 200 |
| memory | `l2_hosted.sh` step 4; `hosted_stack_check.sh` step 4 | cgroup `memory.peak` under 64 MiB, no OOM kill (the 4.5 to-do of row 29) |
| logs | `l2_hosted.sh` step 4 | connection lines to `fake-anthropic`, no path, no key |
| stop | `l2_hosted.sh` step 5 | exit code 0 |
