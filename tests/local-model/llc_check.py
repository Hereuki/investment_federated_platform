"""The local model's L3 cases (docs/test-plans/local-model.md), run against the REAL llama.cpp
server with the REAL model file, from a container on the model's own network.

    python llc_check.py <phase>          (tests/local-model/checks/l3.sh runs every phase)

The container is built from the gateway image (tests/local-model/Dockerfile), so it holds the
gateway's own translation to the chat shape (app.llama), the agents' registered instructions
and tool lists (/app/generated), and the Risk test questions and templates
(/opt/test-data). Each request is the one the gateway would send for that transcript.

Phases:

    loading   LLC-01  /health is polled from the container's start; when it first says 200, a
                      chat request is answered at once (the model is loaded, not loading)
    chat      LLC-02  a plain chat request: an answer in the OpenAI-compatible shape
    thinking  LLC-06  thinking off: no reasoning block, no think tag, no thinking-style prose
                      at the start of the answer - with and without the request's own switch
    tools     LLC-03  every Risk test question with the contract's tools (model mode): a
                      well-formed tool call or a plain answer, never a malformed response; the
                      rate of well-formed calls (and of the expected operation) is RECORDED
    answers   LLC-04  "write the answer" requests (guided mode) built from the expected facts
                      of the Risk test questions: every figure of the answer is in the facts,
                      every citation names a shown fact; the pass rate is RECORDED and gated on
                      the owner's mark: LLC04_PASS_MARK, default 0.75 (branch 37)
    timing    LLC-05  the slice question's answer (8 facts), asked twice: the first (the
                      prompt not yet in the server's cache) is RECORDED, not judged; the
                      second, warm, is gated on the owner's mark: LLC05_PASS_MARK_SECONDS,
                      default 30 (branch 37)
    ten       LLC-10  (L3 part) ten slice answers in a row; the shell samples the container's
                      memory meanwhile
    all       every phase above but loading, in that order

Output: one line per check, "ok", "FAIL" or "rec" (a recorded figure, not gated), and lines
"FIGURE <name> <value>" that checks/l3.sh collects for docs/runbook.md. Exit code 0 only when no
line says FAIL. An answer is printed only as its first 80 characters (synthetic data only).
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

LLAMA_URL = os.environ.get("LLAMA_URL", "http://local-llm-eu:8000").rstrip("/")
CELL = os.environ.get("CHECK_CELL", "eu")
TEST_DATA = os.environ.get("TEST_DATA", "/opt/test-data")
GENERATED = os.environ.get("GENERATED", "/app/generated")
MAX_TOKENS = int(os.environ.get("LOCAL_MAX_TOKENS", "512"))
CALL_TIMEOUT = float(os.environ.get("LOCAL_TIMEOUT_SECONDS", "300"))
SLICE_ID = "risk-slice"
# The owner's pass marks (left-out.md 6 item 11, decided in branch 37): at least 0.75 of the
# Risk publish tests answered correctly (LLC-04), a warm answer within 30 s (LLC-05). The first
# answer after a start, while the model warms up, is measured and reported, not judged.
LLC04_PASS_MARK = "0.75"
LLC05_PASS_MARK_SECONDS = "30"

failures = 0

# Thinking-style prose at the start of an answer (CHANGES-AFTER-REVIEW 4.2 gap 37: "Okay, the
# user said").
THINKING_START = re.compile(r"^\s*(okay|ok|alright|hmm+|let me|let's|first,|so,|well,|i need to|i should|"
                            r"the user)\b", re.IGNORECASE)
THINKING_ANYWHERE = re.compile(r"\bthe user (said|says|asked|asks|wants|is asking)\b", re.IGNORECASE)
# A figure: a number with a decimal point, or a whole number of two or more digits, signed or not;
# the references [F<n>] and parts of identifiers (PRT-EU-M001, FAC-VALUE) are not figures.
FIGURE = re.compile(r"(?<![\w.-])[+-]?\d+(?:[.,]\d+)?%?(?![\w-])")
REF = re.compile(r"\[F(\d+)\]")
NOTHING = re.compile(r"\b(nothing|no (fact|data|result|value)s?|not found|no .* (was|were) found)\b", re.IGNORECASE)


def say(kind: str, what: str, detail: str = "") -> None:
    global failures
    if kind == "FAIL":
        failures += 1
    print(f"{kind:<5} {what} {detail}".rstrip())
    sys.stdout.flush()


def check(what: str, holds: bool, detail: str = "") -> bool:
    say("ok" if holds else "FAIL", what, "" if holds else detail)
    return bool(holds)


def figure(name: str, value) -> None:
    print(f"FIGURE {name} {value}")
    sys.stdout.flush()


def short(text: str | None) -> str:
    text = (text or "").replace("\n", " ")
    return text[:80] + ("..." if len(text) > 80 else "")


# ------------------------------------------------------------------ requests as the gateway builds them


def _client():
    import httpx

    return httpx.Client(base_url=LLAMA_URL, trust_env=False, timeout=httpx.Timeout(CALL_TIMEOUT, connect=5.0))


def post_chat(body: dict) -> tuple[int, dict | None, float]:
    """POST /v1/chat/completions; (status, JSON or None, seconds)."""
    import httpx

    started = time.monotonic()
    try:
        with _client() as client:
            response = client.post("/v1/chat/completions", json=body)
    except httpx.HTTPError as exc:
        return 0, {"error": type(exc).__name__}, time.monotonic() - started
    try:
        answer = response.json()
    except ValueError:
        answer = None
    return response.status_code, answer, time.monotonic() - started


def agent(name: str = "risk"):
    from app.generated import Release

    return Release.load(GENERATED).agents[name]


def short_form(operation: str, statements: list[str], first_ref: int = 1, per_envelope: int = 12) -> str:
    """One envelope as the local route shows it (api/llm-gateway.md, 5.2), in canonical JSON."""
    from ifp_common.envelope import canonical_json

    shown = statements[:per_envelope]
    return canonical_json({
        "operation": operation,
        "facts": [{"ref": f"F{first_ref + n}", "statement": s} for n, s in enumerate(shown)],
        "more_facts_not_shown": len(statements) - len(shown),
    }).decode("utf-8")


def guided_request(question: str, operation: str, statements: list[str], agent_name: str = "risk") -> dict:
    """The gateway's request (Messages shape) of a guided run with one envelope."""
    files = agent(agent_name)
    content = [{"type": "text", "text": question}]
    if statements or operation:
        content.append({"type": "text", "text": short_form(operation, statements)})
    return {"model": "Qwen3-4B-Q4_K_M", "system": files.system_text(), "messages": [{"role": "user", "content": content}]}


def model_request(question: str, agent_name: str = "risk") -> dict:
    files = agent(agent_name)
    return {"model": "Qwen3-4B-Q4_K_M", "system": files.system_text(),
            "messages": [{"role": "user", "content": [{"type": "text", "text": question}]}],
            "tools": [tool.as_listed() for tool in files.tools]}


def chat_body(request: dict, *, template_switch: bool = True) -> dict:
    from app.llama import chat_request

    body = chat_request(request, max_tokens=MAX_TOKENS)
    if not template_switch:
        body.pop("chat_template_kwargs", None)
    return body


# ------------------------------------------------------------------ test data: the Risk test questions


def risk_questions(agent_name: str = "risk") -> list[dict]:
    """The publish tests of the agent that hold in this cell, cell placeholders filled."""
    from ifp_common.questions import fill_cell

    with open(os.path.join(TEST_DATA, "questions", f"{agent_name}.tests.json"), encoding="utf-8") as handle:
        entries = json.load(handle)["questions"]
    return [fill_cell(entry, CELL) for entry in entries if CELL in (entry.get("cells") or ["eu", "us"])]


_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def statement_of(template: str, values: dict) -> str:
    """A fact's statement from the template's sentence and the expected values. A name the
    test data does not hold ({portfolio_name}) is the identifier it names ({portfolio})."""

    def value(match: re.Match) -> str:
        key = match.group(1)
        if key in values:
            return str(values[key])
        if key.endswith("_name") and key[:-5] in values:
            return str(values[key[:-5]])
        return key.replace("_", " ")

    return _PLACEHOLDER.sub(value, template)


def statements_for(entry: dict, agent_name: str = "risk") -> list[str]:
    operation = entry["expect"]["operation"]
    with open(os.path.join(TEST_DATA, "templates", agent_name, f"{operation}.json"), encoding="utf-8") as handle:
        template = json.load(handle)["result"]["statement"]  # the compiled template's sentence
    parameters = entry["expect"].get("parameters") or {}  # the portfolio a fact belongs to, when its values omit it
    return [statement_of(template, {**parameters, **(fact.get("values") or {})})
            for fact in entry["expect"].get("facts") or []]


# ------------------------------------------------------------------ grading an answer (LLC-04)


def _norm(number: str) -> str:
    number = number.replace(",", ".").rstrip("%").lstrip("+")
    negative = number.startswith("-")
    digits = number.lstrip("-")
    if "." in digits:
        digits = digits.rstrip("0").rstrip(".") or "0"
    digits = digits.lstrip("0") or "0"
    if digits.startswith("."):
        digits = "0" + digits
    return ("-" if negative and digits != "0" else "") + digits


def figures(text: str) -> set[str]:
    """The figures of a text, normalised (+0.07 = 0.07, 0.10 = 0.1, a typographic minus is a
    minus), references left out."""
    text = REF.sub(" ", (text or "").replace("\u2212", "-"))
    return {_norm(match) for match in FIGURE.findall(text)}


def grade(answer: str | None, question: str, statements: list[str]) -> dict:
    """LLC-04's rule: every figure of the answer is in a shown fact (or in the question); every
    reference names a shown fact; an answer over facts cites at least one; an answer without
    facts says nothing was found and gives no figure."""
    text = answer or ""
    allowed = set().union(*(figures(s) for s in statements)) if statements else set()
    allowed |= figures(question)
    allowed |= {value.lstrip("-") for value in allowed}  # "fell by 0.12" for a change of -0.12
    allowed |= {_norm(str(n)) for n in range(1, len(statements) + 1)}  # "the 3 largest", "1."
    invented = sorted(figures(text) - allowed)
    refs = [int(n) for n in REF.findall(text)]
    unknown = sorted({n for n in refs if n < 1 or n > len(statements)})
    if statements:
        passed = bool(text) and not invented and not unknown and bool(refs)
    else:
        passed = bool(NOTHING.search(text)) and not invented and not refs
    return {"passed": passed, "invented": invented, "unknown_refs": unknown, "citations": len(refs)}


def thinking_signs(answer: dict | None) -> list[str]:
    """What shows that the model thought aloud (LLC-06)."""
    signs = []
    try:
        message = answer["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return ["no message"]
    content = message.get("content") if isinstance(message.get("content"), str) else ""
    if message.get("reasoning_content"):
        signs.append("reasoning_content")
    if "<think>" in content or "</think>" in content:
        signs.append("think tag")
    if THINKING_START.search(content):
        signs.append("thinking-style start")
    if THINKING_ANYWHERE.search(content):
        signs.append("'the user ...'")
    return signs


# ------------------------------------------------------------------ the phases


def phase_loading() -> None:
    """LLC-01. Started together with the container: polls /health until 200 (at most
    LOADING_LIMIT_SECONDS), then asks one chat request at once."""
    import httpx

    limit = float(os.environ.get("LOADING_LIMIT_SECONDS", "900"))
    started = time.monotonic()
    seen: dict[str, int] = {}
    with httpx.Client(base_url=LLAMA_URL, trust_env=False, timeout=3.0) as client:
        while True:
            try:
                status = str(client.get("/health").status_code)
            except httpx.HTTPError:
                status = "no connection"
            seen[status] = seen.get(status, 0) + 1
            if status == "200":
                break
            if time.monotonic() - started > limit:
                check(f"LLC-01 /health says 200 within {limit:.0f} s", False, json.dumps(seen))
                return
            time.sleep(0.5)
    ready = time.monotonic() - started
    figure("llc01_seconds_to_health_200", f"{ready:.1f}")
    say("rec", f"LLC-01 /health before 200: {json.dumps(seen)}; 200 after {ready:.1f} s")
    status, answer, seconds = post_chat({"messages": [{"role": "user", "content": "Say: ready."}], "max_tokens": 8,
                                         "chat_template_kwargs": {"enable_thinking": False}})
    check(f"LLC-01 at the first 200 a chat request is answered at once ({status}, {seconds:.1f} s): the model is "
          f"loaded, not loading", status == 200 and isinstance(answer, dict) and "choices" in answer, json.dumps(answer)[:200])


def phase_chat() -> None:
    """LLC-02: a plain chat request, as the gateway's network sends one."""
    body = chat_body({"system": "You are a helpful assistant.",
                      "messages": [{"role": "user", "content": [{"type": "text", "text": "Name three colours."}]}]})
    status, answer, seconds = post_chat(body)
    ok_shape = (status == 200 and isinstance(answer, dict) and answer.get("object") == "chat.completion"
                and isinstance(answer.get("choices"), list) and answer["choices"]
                and answer["choices"][0].get("message", {}).get("role") == "assistant"
                and isinstance(answer["choices"][0]["message"].get("content"), str)
                and answer["choices"][0].get("finish_reason") in ("stop", "length")
                and isinstance(answer.get("usage"), dict) and "prompt_tokens" in answer["usage"])
    check(f"LLC-02 an answer in the OpenAI-compatible shape ({status}, {seconds:.1f} s): "
          f"{short(answer['choices'][0]['message']['content']) if ok_shape else ''}", ok_shape, json.dumps(answer)[:300])
    if ok_shape:
        from app.llama import read_answer

        output = read_answer(answer, step_no=1)
        check(f"LLC-02 the gateway reads it: kind {output.kind}, {output.input_tokens} tokens in, "
              f"{output.output_tokens} out", output.kind == "final" and bool(output.text))


def phase_thinking() -> None:
    """LLC-06: thinking off - the server's flags alone, and with the request's own switch."""
    slice_entry = [e for e in risk_questions() if e["id"] == SLICE_ID][0]
    prompts = [
        ("plain", {"system": "You are a helpful assistant.",
                   "messages": [{"role": "user", "content": [{"type": "text", "text": "What is 17 times 3?"}]}]}),
        ("guided slice", guided_request(slice_entry["question"], slice_entry["expect"]["operation"],
                                        statements_for(slice_entry))),
        ("guided, no facts", guided_request("What are the largest factor exposures of mandate M-EU-001?",
                                            "portfolio_factor_exposures", [])),
    ]
    for switch in (False, True):
        for name, request in prompts:
            status, answer, seconds = post_chat(chat_body(request, template_switch=switch))
            signs = thinking_signs(answer) if status == 200 else [f"status {status}"]
            content = (answer or {}).get("choices", [{}])[0].get("message", {}).get("content") if status == 200 else ""
            check(f"LLC-06 {name}, request switch {'on' if switch else 'off'}: no reasoning block, no think tag, "
                  f"no thinking-style prose ({seconds:.1f} s): {short(content)}", not signs, ", ".join(signs))


def phase_tools() -> None:
    """LLC-03: tool calls over the contract's test questions (model mode)."""
    from app.llama import read_answer
    from app.schema import check as check_schema

    files = agent("risk")
    entries = [e for e in risk_questions() if "routing" in e["use"] or "publish_test" in e["use"]]
    seen_questions, counts = set(), {"tool_call": 0, "plain": 0, "malformed": 0, "expected_operation": 0}
    total = 0
    for entry in entries:
        if entry["question"] in seen_questions:
            continue
        seen_questions.add(entry["question"])
        total += 1
        status, answer, seconds = post_chat(chat_body(model_request(entry["question"])))
        kind, detail = "malformed", f"status {status}"
        if status == 200 and isinstance(answer, dict):
            try:
                output = read_answer(answer, step_no=1)
            except Exception as exc:  # noqa: BLE001 - not the chat shape: malformed
                output, detail = None, type(exc).__name__
            if output is not None and output.kind == "tool_requests":
                bad = [c for c in output.tool_calls if files.tool(c["name"]) is None or not isinstance(c["input"], dict)
                       or check_schema(c["input"], files.tool(c["name"]).input_schema) is not None]
                kind = "malformed" if bad else "tool_call"
                detail = json.dumps(output.tool_calls)[:160]
                if not bad and any(c["name"] == entry["expect"]["operation"]
                                   and c["input"] == entry["expect"].get("parameters") for c in output.tool_calls):
                    counts["expected_operation"] += 1
            elif output is not None and output.kind == "final":
                kind, detail = "plain", short(output.text)
            elif output is not None:
                kind, detail = "malformed", output.kind
        counts[kind] += 1
        say("rec" if kind != "malformed" else "FAIL",
            f"LLC-03 {entry['id']}: {kind} ({seconds:.1f} s) {detail}")
    rate = counts["tool_call"] / total if total else 0.0
    figure("llc03_questions", total)
    figure("llc03_well_formed_tool_call_rate", f"{rate:.2f}")
    figure("llc03_expected_operation_rate", f"{counts['expected_operation'] / total if total else 0:.2f}")
    figure("llc03_plain_answers", counts["plain"])
    figure("llc03_malformed", counts["malformed"])
    check(f"LLC-03 never a malformed response over {total} questions ({json.dumps(counts)})", counts["malformed"] == 0)


def phase_answers() -> None:
    """LLC-04: "write the answer" from the envelopes of the Risk test questions."""
    from app.llama import read_answer

    results = []
    for entry in risk_questions():
        if "publish_test" not in entry["use"]:
            continue
        statements = statements_for(entry)
        status, answer, seconds = post_chat(chat_body(guided_request(entry["question"], entry["expect"]["operation"],
                                                                     statements)))
        text = None
        if status == 200 and isinstance(answer, dict):
            try:
                text = read_answer(answer, step_no=1).text
            except Exception:  # noqa: BLE001
                text = None
        graded = grade(text, entry["question"], statements)
        results.append(graded["passed"])
        say("rec", f"LLC-04 {entry['id']} ({len(statements)} facts, {seconds:.1f} s): "
                   f"{'pass' if graded['passed'] else 'no pass'}; citations {graded['citations']}, "
                   f"invented {graded['invented']}, unknown refs {graded['unknown_refs']}: {short(text)}")
    rate = sum(results) / len(results) if results else 0.0
    figure("llc04_questions", len(results))
    figure("llc04_pass_rate", f"{rate:.2f}")
    mark = os.environ.get("LLC04_PASS_MARK") or LLC04_PASS_MARK
    check(f"LLC-04 pass rate {rate:.2f} over {len(results)} questions reaches the owner's mark {mark}",
          rate >= float(mark))


def _slice_once() -> tuple[int, dict | None, float, str | None]:
    from app.llama import read_answer

    entry = [e for e in risk_questions() if e["id"] == SLICE_ID][0]
    statements = statements_for(entry)
    status, answer, seconds = post_chat(chat_body(guided_request(entry["question"], entry["expect"]["operation"],
                                                                 statements)))
    text = read_answer(answer, step_no=1).text if status == 200 and isinstance(answer, dict) else None
    return status, answer, seconds, text


def phase_timing() -> None:
    """LLC-05: the time to answer the slice question on the processor. Asked twice: the first
    answer is the first time the server sees this prompt (nothing of it in the server's prompt
    cache: the whole prompt is read on the processor) and is measured and reported, not judged,
    like the first answer after a start; the second is the warm answer a person gets once the
    prompt's instructions are cached, and is judged on the owner's mark (branch 37)."""
    status, answer, first, text = _slice_once()
    if not check(f"LLC-05 the slice answer was written ({status})", status == 200 and bool(text), json.dumps(answer)[:200]):
        return
    usage = answer.get("usage") or {}
    timings = answer.get("timings") or {}
    figure("llc05_slice_answer_first_seconds", f"{first:.1f}")
    if timings:
        figure("llc05_first_prompt_tokens_per_second", f"{timings.get('prompt_per_second', 0):.1f}")
    say("rec", f"LLC-05 first slice answer (prompt not cached) in {first:.1f} s ({usage.get('prompt_tokens')} tokens in, "
               f"{usage.get('completion_tokens')} out), reported, not judged: {short(text)}")
    status, answer, seconds, text = _slice_once()
    if not check(f"LLC-05 the slice answer was written again ({status})", status == 200 and bool(text),
                 json.dumps(answer)[:200]):
        return
    timings = answer.get("timings") or {}
    usage = answer.get("usage") or {}
    figure("llc05_slice_answer_seconds", f"{seconds:.1f}")
    figure("llc05_prompt_tokens", usage.get("prompt_tokens"))
    figure("llc05_answer_tokens", usage.get("completion_tokens"))
    if timings:
        figure("llc05_prompt_tokens_per_second", f"{timings.get('prompt_per_second', 0):.1f}")
        figure("llc05_answer_tokens_per_second", f"{timings.get('predicted_per_second', 0):.1f}")
    say("rec", f"LLC-05 warm slice answer in {seconds:.1f} s ({usage.get('prompt_tokens')} tokens in, "
               f"{usage.get('completion_tokens')} out): {short(text)}")
    mark = os.environ.get("LLC05_PASS_MARK_SECONDS") or LLC05_PASS_MARK_SECONDS
    check(f"LLC-05 {seconds:.1f} s is within the owner's mark of {mark} s for a warm answer", seconds <= float(mark))


def phase_ten() -> None:
    """LLC-10 (L3 part): ten slice answers in a row; the shell samples the memory meanwhile."""
    times, answered = [], 0
    for number in range(1, 11):
        status, _, seconds, text = _slice_once()
        times.append(seconds)
        answered += 1 if status == 200 and text else 0
        say("rec", f"LLC-10 answer {number} of 10: {status} in {seconds:.1f} s")
    figure("llc10_answers", answered)
    figure("llc10_seconds_mean", f"{sum(times) / len(times):.1f}")
    figure("llc10_seconds_max", f"{max(times):.1f}")
    check(f"LLC-10 ten slice answers in a row, all answered ({answered} of 10)", answered == 10)


PHASES = {"loading": phase_loading, "chat": phase_chat, "thinking": phase_thinking, "tools": phase_tools,
          "answers": phase_answers, "timing": phase_timing, "ten": phase_ten}


def main(argv: list[str]) -> int:
    phase = argv[1] if len(argv) > 1 else "all"
    if phase == "all":
        for name in ("chat", "thinking", "tools", "answers", "timing"):
            PHASES[name]()
    elif phase in PHASES:
        PHASES[phase]()
    else:
        print(f"FAIL  unknown phase {phase}: one of {', '.join(PHASES)}, all")
        return 2
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
