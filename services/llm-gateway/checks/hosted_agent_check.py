"""L3 of branch 29: agent runs in plan mode `model` on the hosted route, through the REAL agent
container agent-research-public-eu, the REAL gateway with ANTHROPIC_API_KEY=fake-key, the REAL
llm-egress and fake-anthropic. Run by checks/l3_hosted_agent.sh in the test client `ask`, which
plays ask-service. The shell script puts agents/_runtime/checks/teams/run_check.py in front of
this file (without its main block), so signin(), _call(), parse_sse(), check() come from there.

    hosted  (PERSON_TOKEN of ravi.research) two runs in eu-public:
            A. a question without a directive: the gateway opens the run on the hosted route in
               plan mode `model`; the agent takes one step; the fake answers "Nothing was found
               in this view."; the run is final; the fake received one request, through llm-egress.
            B. a question with [[fake:call issuer_peers {...}]]: step 1 asks for the tool; the
               agent calls issuer_peers over MCP and hands back what came of it; step 2 is final.
               The fake's second request carries the model's blocks unchanged (thinking included),
               one user message with the result, and no envelope signature. Until branch 26 the
               query API answers MCP 501: the agent hands back the code, the line is "xfail" and the
               run must still be final.

Exit code 0 only when no line says FAIL.
"""

FAKE_URL = os.environ.get("FAKE_URL", "http://fake-anthropic:8000")  # noqa: F821 - os from run_check.py


def fake(method: str, path: str):
    import httpx

    return httpx.request(method, FAKE_URL + path, timeout=10, trust_env=False)


def hosted_run(person_token: str, label: str, question: str, *, with_tool: bool) -> None:
    from ifp_common import _jws, hashes, keys
    from ifp_common.envelope import verify_envelope
    from ifp_common.keys import KeySet

    fake("DELETE", "/_test/requests")
    agent, context, holder = "research", "eu-public", "agent-research-public"
    run_id = "run_" + secrets.token_hex(16)  # noqa: F821
    body = {"context_id": context, "agent": agent, "time_pair": {"mode": "latest"},
            "conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),  # noqa: F821
            "run_id": run_id, "question_hash": hashes.question_hash(keys.load_secret("question-hash"), question)}
    opened = _call("POST", SESSION_URL, "/v1/sessions", "session-service", body, person_token)  # noqa: F821
    if not check(f"{label}: a session for the research agent in eu-public ({opened.status_code})",  # noqa: F821
                 opened.status_code == 201, opened.text[:200]):
        return
    sid, token = opened.json()["session"]["sid"], opened.json()["session_token"]
    check(f"{label}: the token's holder is {holder}", _jws.peek_claims(token).get("holder") == holder)  # noqa: F821
    resolved = _call("POST", REGISTRY_URL, "/v1/builds/resolve", "registry-api",  # noqa: F821
                     {"projection": agent, "wall_scope": context, "time_pair": {"mode": "latest"}})
    build = resolved.json().get("build", {}) if resolved.status_code == 200 else {}
    stamps = {"build_id": build.get("build_id"), "synthetic": build.get("synthetic"), "resident": build.get("resident")}
    if not check(f"{label}: the live research build of eu-public holds no resident row ({stamps})",  # noqa: F821
                 resolved.status_code == 200 and stamps["resident"] is False and stamps["synthetic"] is True):
        return
    started = _call("POST", GATEWAY_URL, "/v1/runs", "llm-gateway",  # noqa: F821
                    {"question": question, "history": [], "build": stamps, "accept_model_routes": ["local", "hosted"]},
                    token)
    run = started.json() if started.status_code == 201 else {}
    if not check(f"{label}: the run is opened on the hosted route in plan mode model ({started.status_code}, "  # noqa: F821
                 f"{run.get('route')}, {run.get('backend')}, {run.get('plan_mode')}, {run.get('rule')})",
                 (run.get("route"), run.get("backend"), run.get("plan_mode")) == ("hosted", "anthropic", "model"),
                 started.text[:300]):
        return
    client, stream = _call("POST", f"http://{holder}-eu:8000", "/v1/runs", holder,  # noqa: F821
                           {"run_id": run_id, "question": question, "plan_mode": "model",
                            "time_pair": {"mode": "latest"}, "cross_region": False}, token, stream=True)
    with client, stream as response:
        status = response.status_code
        text = "".join(response.iter_text())
    events = parse_sse(text)  # noqa: F821
    done = events[-1][1] if events else {}
    tools = [data for name, data in events if name == "tool"]
    check(f"{label}: the agent ran in plan mode model to done ({status}, {done.get('outcome')}, steps "  # noqa: F821
          f"{done.get('steps')}); tool events {[(t['operation'], t['surface'], t['outcome'], t['error_code']) for t in tools]}",
          status == 200 and done.get("outcome") == "final"
          and [t["operation"] for t in tools] == (["issuer_peers"] if with_tool else []))
    record = _call("GET", GATEWAY_URL, f"/v1/runs/{run_id}/answer", "llm-gateway", None, token)  # noqa: F821
    answer = record.json() if record.status_code == 200 else {}
    received = fake("GET", "/_test/requests").json()
    check(f"{label}: the answer of record is final, answered by {answer.get('model', {}).get('model')} on the "  # noqa: F821
          f"hosted route ({answer.get('status')})",
          answer.get("status") == "final" and answer.get("model", {}).get("route") == "hosted")
    check(f"{label}: the fake received {len(received)} request(s), the key in none of the records",  # noqa: F821
          len(received) == (2 if with_tool else 1) and "fake-key" not in json.dumps(received))  # noqa: F821
    if not with_tool:
        check(f"{label}: the answer says {answer.get('answer', {}).get('text')!r}",  # noqa: F821
              answer.get("answer", {}).get("text") == NOTHING_FOUND)  # noqa: F821
    elif len(received) == 2:
        one, two = received
        assistant = two["body"]["messages"][1]["content"]
        results = two["body"]["messages"][2]["content"]
        check(f"{label}: the second request repeats the first, then the model's blocks unchanged "  # noqa: F821
              f"({[b.get('type') for b in assistant]}), then one user message with {len(results)} tool result(s)",
              two["body"]["messages"][:len(one["body"]["messages"])] == one["body"]["messages"]
              and [b.get("type") for b in assistant] == ["thinking", "tool_use"]
              and str(assistant[0].get("signature", "")).startswith("fake-signature-")
              and [b.get("type") for b in results] == ["tool_result"] and len(two["body"]["messages"]) == 3)
        check(f"{label}: no envelope signature was sent to the hosted model",  # noqa: F821
              '"sig"' not in json.dumps(two["body"]["messages"]))  # noqa: F821
        refused_501 = bool(tools) and tools[0]["outcome"] == "refused" and tools[0]["error_code"] == "not_implemented"
        if refused_501:
            print(f"xfail {label}: issuer_peers over MCP refused 501 not_implemented by query-api-eu (the MCP "
                  "surface: until branch 26); the hosted model was shown only the code")
            check(f"{label}: the tool result shown to the model is the code only ({results[0].get('content')!r})",  # noqa: F821
                  results[0].get("content") == "the operation was refused: operation_failed")
        else:
            envelopes = answer.get("envelopes") or []
            ok_envelope = False
            if envelopes:
                try:
                    verify_envelope(envelopes[0], KeySet.load(), signer="query-api", session_id=sid, run_id=run_id)
                    ok_envelope = True
                except Exception:  # noqa: BLE001
                    ok_envelope = False
            shown = results[0].get("content", "")
            check(f"{label}: one verified envelope; the model was shown its body without the signature; "  # noqa: F821
                  f"{len((answer.get('answer') or {}).get('citations') or [])} citation(s)",
                  ok_envelope and '"envelope"' in shown and envelopes[0]["sig"]["value"] not in shown
                  and bool((answer.get("answer") or {}).get("citations")))
    check(f"{label}: the stream carried no question and no answer text",  # noqa: F821
          question not in text and (answer.get("answer", {}).get("text") or "\u0000") not in text)
    closed = _call("POST", SESSION_URL, f"/v1/sessions/{sid}/close", "session-service",  # noqa: F821
                   {"reason": "answer_filed"})
    check(f"{label}: the session closed ({closed.status_code})", closed.status_code == 200)  # noqa: F821


def hosted_main(argv: list[str]) -> int:
    if len(argv) > 1 and argv[1] == "signin":
        print(signin(os.environ.get("CHECK_USER") or stop("CHECK_USER is not set")))  # noqa: F821
        return 0
    token = os.environ.get("PERSON_TOKEN") or stop("PERSON_TOKEN is not set")  # noqa: F821
    hosted_run(token, "A (no tool)", "Who are the peers of Northwind Energy SE?", with_tool=False)
    hosted_run(token, "B (one tool)",
               'Who are the peers of issuer ISS-GL-0001? [[fake:call issuer_peers {"issuer": "ISS-GL-0001"}]]',
               with_tool=True)
    return 0 if failures == 0 else 1  # noqa: F821


sys.exit(hosted_main(sys.argv))  # noqa: F821
