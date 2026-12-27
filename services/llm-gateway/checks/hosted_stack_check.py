"""The L4 cases of branch 29 on a RUNNING platform, cell EU (the hosted route against the fake).
Run in containers by services/llm-gateway/checks/hosted_stack_check.sh, which puts
agents/_runtime/checks/teams/stack_check.py in front of this file (without its main block), so
person(), ask(), parse_sse(), check() and the Keycloak sign-in come from there.

Phases (argv[1]):

    turn     (portal-eu)  one turn of the case CASE through ask-service, as the person who owns
                          the context, with the routes SHOWN (default local,hosted); prints
                          "RESULT <json>": the 201 body's model route, the events in short
    clear    (fake-anthropic-eu) empties the fake's record and attempt counters
    summary  (fake-anthropic-eu) prints "SUMMARY <json>": what reached the fake, in short (never
                          a header value, never the key)
    judge    (portal-eu)  CASE, RESULT, SUMMARY from the environment; one line ok / xfail / FAIL
                          per expectation of the case

Every question carries the marker CHECK_MARK, so the shell script can prove it is in no log.
"""

CHECK_MARK = os.environ.get("CHECK_MARK", "HSC-0000")  # noqa: F821 - os from stack_check.py
CALL = '[[fake:call issuer_peers {"issuer": "ISS-GL-0001"}]]'
NOTHING = "Nothing was found in this view."

# case -> (person, context, agent, question, expectation)
#   hosted        the hosted route; the fake answers
#   local         a walled or resident context: the local route only, the fake receives nothing
CASES = {
    "LLM-20": ("ravi.research", "eu-public", "research", "Who are the peers of Northwind Energy SE?", "hosted"),
    "LLM-21": ("ravi.research", "eu-public", "research", f"Who are the peers of issuer ISS-GL-0001? {CALL}", "hosted"),
    "LLM-23": ("ravi.research", "eu-public", "research", "Who are the peers of Northwind Energy SE? [[fake:refusal]]",
               "hosted"),
    "LLM-24": ("ravi.research", "eu-public", "research",
               "Who are the peers of Northwind Energy SE? [[fake:rate_limit 1]]", "hosted"),
    "LLM-25": ("ravi.research", "eu-public", "research",
               "Who are the peers of Northwind Energy SE? [[fake:overloaded 9]]", "hosted"),
    "LLM-26": ("ravi.research", "eu-public", "research",
               "Who are the peers of Northwind Energy SE? [[fake:slow 150]]", "hosted"),
    "LLM-27": ("ravi.research", "eu-public", "research",
               "Who are the peers of Northwind Energy SE? [[fake:stream_cut]]", "hosted"),
    "ARS-13": ("rita.research", "eu-rl01", "research", "Who are the peers of Northwind Energy SE?", "local"),
    "ACL-09": ("clara.client", "eu-m001", "client", "Which investment restrictions apply to mandate M-EU-001?",
               "local"),
    "ATR-12": ("tom.trader", "eu-m001", "trading", "What is the M-EU-001 position in Northwind Energy SE?", "local"),
    "ARK-11": ("rob.risk", "eu-m001", "risk", "Which factor exposures moved most this week in mandate M-EU-001?",
               "local"),
    "AOP-10": ("olga.ops", "eu-public", "ops", "Which funds are domiciled in Luxembourg?", "local"),
    "LLM-16": ("ravi.research", "eu-public", "research", "Who are the peers of Northwind Energy SE?", "local"),
}
# The cases whose operation goes over MCP (branch 26, merged: they answer).
MCP = {"LLM-21", "ARS-13", "AOP-10"}


# ------------------------------------------------------------------ turn (portal-eu)


def do_turn(case: str) -> None:
    person_name, context, agent, question, _ = CASES[case]
    question = f"{question} ({CHECK_MARK})"
    shown = [route for route in os.environ.get("SHOWN", "local,hosted").split(",") if route]  # noqa: F821
    token = person(person_name)  # noqa: F821
    body = {"question": question, "context_id": context, "conversation_id": None, "agent": agent,
            "time": {"mode": "latest"}, "shown_model_routes": shown, "build_if_missing": False, "cross_region": None}
    created = ask("POST", "/v1/turns", token, body)  # noqa: F821
    data = created.json() if created.headers.get("content-type", "").startswith("application/json") else {}
    result = {"status_code": created.status_code, "code": (data.get("error") or {}).get("code"),
              # api/ask-service.md 5.3: the model route is route.model_route of the 201 answer
              "model_route": ((data.get("route") or {}).get("model_route") or {}).get("route"), "events": []}
    if created.status_code == 201:
        client, stream = ask("GET", f"/v1/turns/{data['turn_id']}/events", token, stream=True, timeout=400)  # noqa: F821
        with client, stream as response:
            raw = "".join(response.iter_text()) if response.status_code == 200 else ""
        events = parse_sse(raw)  # noqa: F821
        done = ([d for n, d in events if n == "done"] or [{}])[-1]
        texts = [d.get("text") for n, d in events if n == "text"]
        result.update({
            "turn_id": data["turn_id"],
            "done_status": done.get("status"), "evidence_state": done.get("evidence_state"),
            "done_code": done.get("code") or done.get("refusal_code"),
            "receipt_ref": done.get("receipt_ref"),
            "receipt_audit_ref": ([d.get("audit_ref") for n, d in events if n == "receipt"] or [None])[0],
            "error_codes": [d.get("code") for n, d in events if n == "error"],
            # model_refused: the refusal is filed, so error.audit_ref is the receipt reference
            # (api/ask-service.md 5.4)
            "refusal_audit_ref": ([d.get("audit_ref") for n, d in events
                                   if n == "error" and d.get("code") == "model_refused"] or [None])[0],
            "called": [d["detail"]["operation"] for n, d in events
                       if n == "status" and d.get("code") == "calling_operation"],
            "evidence": len([1 for n, _ in events if n == "evidence"]),
            "text": texts[0] if texts else None,
            "question_in_stream": question in raw,
        })
    print("RESULT " + json.dumps(result))  # noqa: F821


# ------------------------------------------------------------------ clear, summary (fake-anthropic-eu)


def _fake(method: str, path: str):
    connection = http.client.HTTPConnection("127.0.0.1", 8000, timeout=10)  # noqa: F821
    connection.request(method, path)
    response = connection.getresponse()
    text = response.read().decode("utf-8")
    connection.close()
    return json.loads(text)  # noqa: F821


def do_clear() -> None:
    print(json.dumps(_fake("DELETE", "/_test/requests")))  # noqa: F821


def do_summary() -> None:
    received = _fake("GET", "/_test/requests")
    out = []
    for item in received:
        body = item.get("body") or {}
        messages = body.get("messages") or []
        tools = body.get("tools") or []
        out.append({
            "header_names": sorted(item.get("headers") or {}),
            "anthropic_version": bool((item.get("headers") or {}).get("anthropic-version")),
            "sdk": "anthropic/python" in (item.get("headers") or {}).get("user-agent", "").lower(),
            "beta": (item.get("headers") or {}).get("anthropic-beta"),
            "model": body.get("model"), "max_tokens": body.get("max_tokens"), "stream": body.get("stream"),
            "fields": sorted(body), "tool_choice": body.get("tool_choice"),
            "tools_strict": all(tool.get("strict") is True for tool in tools) if tools else None,
            "tool_names": [tool.get("name") for tool in tools],
            "roles": [message.get("role") for message in messages],
            "blocks": [[block.get("type") for block in message.get("content") or [] if isinstance(block, dict)]
                       for message in messages],
            "thinking_signatures": [block.get("signature") for message in messages if message.get("role") == "assistant"
                                    for block in message.get("content") or [] if block.get("type") == "thinking"],
            "tool_results": [block.get("content") if isinstance(block.get("content"), str) else "(blocks)"
                             for message in messages for block in message.get("content") or []
                             if isinstance(block, dict) and block.get("type") == "tool_result"],
            "has_sig": '"sig"' in json.dumps(messages),  # noqa: F821
            "has_key": "fake-key" in json.dumps(item),  # noqa: F821
            "messages_json": json.dumps(messages, sort_keys=True),  # noqa: F821
        })
    # Append-only: each request starts with the previous request's messages.
    for before, after in zip(out, out[1:]):
        after["extends_previous"] = after["messages_json"].startswith(before["messages_json"][:-1])
    for item in out:
        del item["messages_json"]
    print("SUMMARY " + json.dumps(out))  # noqa: F821


# ------------------------------------------------------------------ judge (portal-eu)


def judge(case: str, result: dict, summary: list[dict]) -> None:
    _, context, agent, _, expectation = CASES[case]
    label = f"{case} ({agent}, {context})"
    if result.get("status_code") != 201:
        check(f"{label}: the turn is accepted", False, f"{result.get('status_code')} {result.get('code')}")  # noqa: F821
        return
    check(f"{label}: the question never appears in the event stream", not result.get("question_in_stream"))  # noqa: F821
    if expectation == "local":
        check(f"{label}: the route shown is local ({result.get('model_route')})", result.get("model_route") == "local")  # noqa: F821
        check(f"{label}: the fake received nothing ({len(summary)} requests)", summary == [])  # noqa: F821
        status = result.get("done_status")
        codes = (result.get("error_codes") or []) + [result.get("done_code")]
        # Branch 26 is merged: the operations over MCP answer, so every such turn must be answered
        # (the "until 26" expected failure was removed at integration).
        check(f"{label}: answered on the local route ({status}, evidence {result.get('evidence_state')}, "  # noqa: F821
              f"codes {codes})", status == "answered")
        return
    check(f"{label}: the route shown is hosted ({result.get('model_route')})", result.get("model_route") == "hosted")  # noqa: F821
    first = summary[0] if summary else {}
    if case in ("LLM-20", "LLM-21", "LLM-24"):
        check(f"{label}: the request came from the vendor's SDK, with anthropic-version, the model "  # noqa: F821
              f"{first.get('model')}, streaming, max_tokens {first.get('max_tokens')}",
              bool(first) and first["sdk"] and first["anthropic_version"] and first["model"] == "claude-opus-5-5"
              and first["stream"] is True and first["max_tokens"] == 4096)
        check(f"{label}: strict tools, tool_choice auto, no sampling and no thinking field, the refusal fallback "  # noqa: F821
              "with its beta header",
              bool(first) and first["tools_strict"] is True and first["tool_choice"] == {"type": "auto"}
              and not {"temperature", "top_p", "top_k", "thinking"} & set(first["fields"])
              and first.get("beta") and "server-side-fallback-2026-07-01" in first["beta"])
        check(f"{label}: the key is in no record of the fake; neither x-api-key nor authorization is kept",  # noqa: F821
              bool(summary) and not any(item["has_key"] or {"x-api-key", "authorization"} & set(item["header_names"]) for item in summary))
    # The fake's reply to LLM-20 and LLM-24 is text without a tool call. Since branch 39 (item A) a run
    # that looked nothing up ends refused no_approved_query, so these cases judge the call and that
    # refusal; the answer through a tool call is LLM-21.
    codes = (result.get("error_codes") or []) + [result.get("done_code")]
    if case == "LLM-20":
        check(f"{label}: one request; nothing looked up, so refused ({result.get('done_status')}, codes {codes})",  # noqa: F821
              len(summary) == 1 and result.get("done_status") == "refused" and "no_approved_query" in codes)
    elif case == "LLM-21":
        check(f"{label}: two requests ({len(summary)})", len(summary) == 2)  # noqa: F821
        if len(summary) == 2:
            second = summary[1]
            check(f"{label}: append-only: the second request starts with the first; the model's blocks went back "  # noqa: F821
                  f"unchanged {second['blocks'][1] if len(second['blocks']) > 1 else None}; one user message with "
                  f"the result {second['blocks'][2] if len(second['blocks']) > 2 else None}",
                  second.get("extends_previous") is True and second["blocks"][1] == ["thinking", "tool_use"]
                  and all(str(sig).startswith("fake-signature-") for sig in second["thinking_signatures"])
                  and second["blocks"][2] == ["tool_result"] and second["roles"][-1] == "user")
            check(f"{label}: no envelope signature was sent to the hosted model", not second["has_sig"])  # noqa: F821
            shown = second["tool_results"][0] if second["tool_results"] else ""
            check(f"{label}: the hosted model was shown the envelope body (with refs, without sig)",  # noqa: F821
                  shown.startswith('{"envelope"') and '"refs"' in shown and result.get("evidence", 0) >= 1)
    elif case == "LLM-23":
        check(f"{label}: the model declined: done {result.get('done_status')}, codes {result.get('error_codes')}, "  # noqa: F821
              f"receipt {result.get('receipt_audit_ref') or result.get('refusal_audit_ref')}; one request, no other route",
              result.get("done_status") == "refused"
              and "model_refused" in (result.get("error_codes") or []) + [result.get("done_code")]
              and bool(result.get("receipt_audit_ref") or result.get("receipt_ref") or result.get("refusal_audit_ref"))
              and len(summary) == 1)
    elif case == "LLM-24":
        check(f"{label}: one retry by the SDK ({len(summary)} requests), then the reply; nothing looked up, so "  # noqa: F821
              f"refused ({result.get('done_status')}, codes {codes})",
              len(summary) == 2 and result.get("done_status") == "refused" and "no_approved_query" in codes)
    elif case in ("LLM-25", "LLM-26", "LLM-27"):
        # ask-service ends such a turn "failed" with its own code (run_failed); the gateway's code
        # (hosted_model_overloaded) is checked in the gateway's log by the shell script.
        codes = (result.get("error_codes") or []) + [result.get("done_code")]
        check(f"{label}: no answer: done {result.get('done_status')}, codes {codes}, text {result.get('text')!r}",  # noqa: F821
              result.get("done_status") in ("failed", "refused") and result.get("text") is None
              and bool({"hosted_model_overloaded", "run_failed"} & set(codes)))
        if case == "LLM-25":
            check(f"{label}: one call and the SDK's two retries ({len(summary)} requests)", len(summary) == 3)  # noqa: F821


def judge_nokey(result: dict, summary: list[dict], shown: str) -> None:
    label = f"LLM-16 (no key, shown {shown})"
    if shown == "hosted":
        check(f"{label}: a turn that would need the hosted route is refused: {result.get('status_code')} "  # noqa: F821
              f"{result.get('code')}", result.get("status_code") == 409 and result.get("code") == "model_route_not_shown")
    else:
        check(f"{label}: the route shown is local ({result.get('model_route')}); answered ({result.get('done_status')})",  # noqa: F821
              result.get("model_route") == "local" and result.get("done_status") == "answered")
    check(f"{label}: the fake received nothing", summary == [])  # noqa: F821


def hosted_main(argv: list[str]) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    if phase == "turn":
        do_turn(os.environ["CASE"])  # noqa: F821
    elif phase == "clear":
        do_clear()
    elif phase == "summary":
        do_summary()
    elif phase == "judge":
        result = json.loads(os.environ["RESULT"])  # noqa: F821
        summary = json.loads(os.environ["SUMMARY"])  # noqa: F821
        if os.environ.get("NOKEY") == "1":  # noqa: F821
            judge_nokey(result, summary, os.environ.get("SHOWN", "local"))  # noqa: F821
        else:
            judge(os.environ["CASE"], result, summary)  # noqa: F821
    else:
        stop("phase: turn, clear, summary or judge")  # noqa: F821
    return 0 if failures == 0 else 1  # noqa: F821


sys.exit(hosted_main(sys.argv))  # noqa: F821
