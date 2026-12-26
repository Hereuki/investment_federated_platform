"""The local model's L4 turns on a running platform (branch 28; LLM-32, ARK-12, LLC-05, LLC-10,
LLC-11, LLC-12, LLC-14), played as the portal against the REAL ask-service.

checks/stack_check.sh runs this file AFTER services/ask-service/checks/slice_check.py (its
`if __name__` block cut off), in portal-eu: signin(), ask(), follow(), turn_body(), check() and
the constants come from there, so the turns are made exactly as that check makes them.

Phases (argv[1]); the person's token is PERSON_TOKEN (phase signin of slice_check.py):

    llama       LLM-32, ARK-12, LLC-14, LLC-05 (L4): the slice question with the default route:
                answered and verified, the model route local/llama shown before, an answer with
                citations from the real model whose figures are in the verified envelope, every
                citation verified, the receipt names the local model and its file, the time
                from the question to done (FIGURE; right after a start this is the first answer,
                while the model warms up: measured and reported, not judged)
    stub        LLC-12: the same turn with LOCAL_ROUTE=stub: answered, engine stub
    ten         LLC-10 (L4): ten slice turns in a row, each answered (FIGUREs: times);
                LLC-05 (L4): each of these warm turns within the owner's mark,
                LLC05_PASS_MARK_SECONDS, default 30 (branch 37)
    down        LLC-11: with local-llm-eu stopped: the turn fails (run_failed), no text, no
                citation; the receipt or done never names the hosted route
"""

import time as _time

FIGURE_RE = __import__("re").compile(r"(?<![\w.-])[+-]?\d+(?:[.,]\d+)?%?(?![\w-])")
REF_RE = __import__("re").compile(r"\[\d+\]")
MODEL_NAME = "Qwen3-4B-Q4_K_M"
LLC05_PASS_MARK_SECONDS = float(os.environ.get("LLC05_PASS_MARK_SECONDS") or 30)  # the owner's mark, branch 37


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


def _figures(text: str) -> set:
    text = REF_RE.sub(" ", (text or "").replace("\u2212", "-"))
    return {_norm(m) for m in FIGURE_RE.findall(text)}


def figure(name, value) -> None:
    print(f"FIGURE {name} {value}")
    sys.stdout.flush()


def one_turn(person: str):
    """POST /v1/turns with the slice question, followed to done. (turn_id, route, events, raw, seconds)."""
    started = _time.monotonic()
    created = ask("POST", "/v1/turns", person, turn_body())
    if created.status_code != 201:
        return None, None, [], created.text, _time.monotonic() - started
    made = created.json()
    events, raw = follow(person, made["turn_id"])
    return made["turn_id"], made["route"], events, raw, _time.monotonic() - started


def _by_kind(events) -> dict:
    out = {}
    for _, kind, data in events:
        out.setdefault(kind, []).append(data)
    return out


def phase_llama(person: str) -> None:
    turn_id, route, events, raw, seconds = one_turn(person)
    if not check(f"LLM-32 the slice turn is accepted ({turn_id})", turn_id is not None, str(raw)[:300]):
        return
    model_route = route["model_route"]
    check(f"LLC-14 the route shown before sending: {model_route['route']} / {model_route['engine']}",
          model_route["route"] == "local" and model_route["engine"] == "llama")
    kinds = _by_kind(events)
    done = (kinds.get("done") or [{}])[-1]
    if not check(f"LLM-32 done: status {done.get('status')}, evidence {done.get('evidence_state')} ({seconds:.1f} s)",
                 done.get("status") == "answered" and done.get("evidence_state") == "verified",
                 json.dumps(kinds.get("error"))[:300]):
        return
    figure("llc05_slice_turn_seconds", f"{seconds:.1f}")
    evidence = kinds.get("evidence") or []
    facts = [fact for item in evidence for fact in item["envelope"]["facts"]]
    text = ((kinds.get("text") or [{}])[0]).get("text") or ""
    citations = kinds.get("citation") or []
    check(f"LLM-32 an answer from the real model with {len(citations)} citations, all verified",
          bool(text) and bool(citations) and all(c["verified"] for c in citations))
    fact_ids = {fact["fact_id"] for fact in facts}
    check("ARK-12 every citation names a fact of the verified envelope",
          all(c["fact_id"] in fact_ids for c in citations))
    allowed = set().union(*(_figures(f["statement"]) for f in facts)) if facts else set()
    allowed |= _figures(QUESTION) | {v.lstrip("-") for v in allowed}
    allowed |= {str(n) for n in range(1, len(facts) + 1)}
    invented = sorted(_figures(text) - allowed)
    check(f"ARK-12 every figure of the answer is in the envelope's facts (not found: {invented})", not invented)
    check("no marker of M-EU-002 or RL-EU-01 anywhere in the stream", not any(m in raw for m in MUST_NOT_CONTAIN))
    receipt = (kinds.get("receipt") or [{}])[0]
    model = receipt.get("model") or {}
    check(f"LLC-14 the receipt says local model, inside the EU cell, and names the model file: {json.dumps(model)}",
          model.get("route") == "local" and model.get("engine") == "llama" and model.get("name") == MODEL_NAME)
    print()
    print("answer (real local model):")
    print("  " + text)
    print(f"TURN {turn_id}")


def phase_stub(person: str) -> None:
    turn_id, route, events, raw, seconds = one_turn(person)
    if not check(f"LLC-12 the slice turn is accepted with LOCAL_ROUTE=stub ({turn_id})", turn_id is not None,
                 str(raw)[:300]):
        return
    done = (_by_kind(events).get("done") or [{}])[-1]
    check(f"LLC-12 answered by the stub ({route['model_route']['engine']}), status {done.get('status')} "
          f"({seconds:.1f} s)", route["model_route"]["engine"] == "stub" and done.get("status") == "answered")


def phase_ten(person: str) -> None:
    times, answered = [], 0
    for number in range(1, 11):
        turn_id, _, events, _, seconds = one_turn(person)
        done = (_by_kind(events).get("done") or [{}])[-1]
        times.append(seconds)
        answered += 1 if done.get("status") == "answered" else 0
        print(f"rec   LLC-10 turn {number} of 10 ({turn_id}): {done.get('status')} in {seconds:.1f} s")
        sys.stdout.flush()
    figure("llc10_turns_answered", answered)
    figure("llc10_turn_seconds_mean", f"{sum(times) / len(times):.1f}")
    figure("llc10_turn_seconds_max", f"{max(times):.1f}")
    check(f"LLC-10 ten slice turns in a row, all answered ({answered} of 10)", answered == 10)
    check(f"LLC-05 every warm turn within the owner's mark of {LLC05_PASS_MARK_SECONDS:g} s (slowest {max(times):.1f} s)",
          max(times) <= LLC05_PASS_MARK_SECONDS)


def phase_down(person: str) -> None:
    turn_id, route, events, raw, seconds = one_turn(person)
    if not check(f"LLC-11 a walled turn with local-llm-eu stopped is accepted ({turn_id})", turn_id is not None,
                 str(raw)[:300]):
        return
    kinds = _by_kind(events)
    done = (kinds.get("done") or [{}])[-1]
    codes = [e.get("code") for e in kinds.get("error") or []]
    check(f"LLC-11 the turn fails ({done.get('status')}, {codes}) with no text and no citation ({seconds:.1f} s)",
          done.get("status") in ("failed", "refused") and not kinds.get("text") and not kinds.get("citation"))
    # The route shown before sending is "local" while llm-gateway has not yet noticed the stop, and
    # "none" (no model available, the O1 behaviour) once it has: either is right. What must never
    # appear is the hosted route.
    check(f"LLC-11 nothing goes to the hosted route: the route stays local or none ({route['model_route']['route']})",
          route["model_route"]["route"] in ("local", "none") and "hosted_api" not in raw)


def llc_main(argv) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    person = os.environ.get("PERSON_TOKEN") or stop("PERSON_TOKEN is not set")
    phases = {"llama": phase_llama, "stub": phase_stub, "ten": phase_ten, "down": phase_down}
    if phase not in phases:
        stop(f"phase: one of {', '.join(phases)}")
    phases[phase](person)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(llc_main(sys.argv))
