"""The agents' answer cases with the REAL local model (branch 37): ACL-11, ARS-11, ARS-14, the
answer half of ARK-09 and ARK-14 (docs/test-plans/agent-client.md, agent-research.md,
agent-risk.md). They were moved here from the agents' L1 files (strict xfail UNTIL_37) because
only the clean run has the real model.

checks/teams/answers_check.sh runs this file AFTER services/ask-service/checks/slice_check.py (its
`if __name__` block cut off), in portal-eu: signin(), ask(), follow(), check(), stop() come from
there, so the turns are made exactly as the portal makes them.

Phases (argv[1]); the person's token is PERSON_TOKEN (phase signin of slice_check.py):

    acl11   clara.client in M-EU-001, the Client agent: the restrictions (client-q1: the excluded
            stand-in sector "Industry C2b", the demo's "no tobacco", and the 5 percent issuer
            limit) and the portfolio overview (client-q4: 710001.11 EUR against the Stand-in
            World Index). Each turn answered and verified; the facts are the expected answer
            of the test data (worked out in SQL over the record tables, decision D7); every
            figure of the answer is in a cited fact; nothing of M-EU-002
    ars11   rita.research in Public (EU), the Research agent: research-q2 (the direct suppliers
            of Halcyon Robotics AG) answered with both suppliers cited; then the suppliers of
            those suppliers: no approved query reads the reach table, so no fact names a
            second-step supplier and the answer invents none (the model's wording is recorded)
    ars14   rita.research in Public (EU): research-q1 (the peers of Northwind Energy SE): the
            peers are the builder's similarity edges, each cited with its source product
    ark09   rob.risk in M-EU-001 with the Risk agent chosen, asking a Research question (the
            peers of Northwind Energy SE): no Research operation is called, no Research fact
            reaches the answer (the barrier half, a Research operation forced through the
            query API, is ART-31 of tests/wall/check.sh --hostile)
    ark14   rob.risk, the slice question in M-EU-001, while the view is older than the Risk
            contract allows (the shell makes it so): refused build_too_stale, no text, no fact

Three routing cases left to branch 36 and not built there run here too, with either route:

    aop11   olga.ops in Public (EU) asks a Risk question with agent "automatic": her role allows
            the Ops agent only, so the Risk agent is never proposed and no Risk fact is shown
    atr09   tom.trader's contexts (GET /v1/contexts): M-EU-002, which he is not entitled to, is
            not offered (no demo trader of the EU cell lacks M-EU-001: the same rule shown on the
            mandate he lacks)
    atr10   rob.risk's contexts: in M-EU-002 the Trading agent is not proposed (it has no view for
            that scope); asked anyway by name: refused, no answer (no demo trader holds M-EU-002
            only: the same rule shown for a person who holds that mandate)

One line "ok", "rec" or "FAIL" per check; exit code 0 only when no line says FAIL. Answers are
synthetic and printed whole (they hold no person's data of record).
"""

import time as _time

FIGURE_RE = __import__("re").compile(r"(?<![\w.-])[+-]?\d+(?:[.,]\d+)?%?(?![\w-])")
REF_RE = __import__("re").compile(r"\[\d+\]")
MODEL_NAME = "Qwen3-4B-Q4_K_M"
RISK_OPERATIONS = {"factor_exposure_changes", "fund_holding_weight", "holding_totals", "portfolio_factor_exposures",
                   "portfolio_overview", "semantic_search", "series_at", "latest_value", "catalog_lookup",
                   "request_build"}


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


def body(question: str, context: str, agent: str) -> dict:
    return {"question": question, "context_id": context, "conversation_id": None, "agent": agent,
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False,
            "cross_region": None}


def one_turn(person: str, question: str, context: str, agent: str) -> dict:
    """The turn followed to done: route, events by kind, the raw stream, seconds."""
    started = _time.monotonic()
    created = ask("POST", "/v1/turns", person, body(question, context, agent))
    if created.status_code != 201:
        return {"turn_id": None, "raw": created.text, "seconds": _time.monotonic() - started, "kinds": {}}
    made = created.json()
    events, raw = follow(person, made["turn_id"])
    kinds = {}
    for _, kind, data in events:
        kinds.setdefault(kind, []).append(data)
    return {"turn_id": made["turn_id"], "route": made["route"], "raw": raw, "kinds": kinds,
            "seconds": _time.monotonic() - started}


def parts(turn: dict) -> tuple[dict, list, str, list]:
    kinds = turn["kinds"]
    done = (kinds.get("done") or [{}])[-1]
    facts = [fact for item in kinds.get("evidence") or [] for fact in item["envelope"]["facts"]]
    text = ((kinds.get("text") or [{}])[0]).get("text") or ""
    return done, facts, text, kinds.get("citation") or []


def operations(turn: dict) -> list[str]:
    return [(data.get("detail") or {}).get("operation") for data in turn["kinds"].get("status") or []
            if data.get("code") == "calling_operation"]


def answered(case: str, turn: dict, question: str) -> tuple[list, str, list] | None:
    """The common part: answered and verified by the local model, citations verified and in the
    envelope, every figure of the answer in the facts (or the question). None when not answered."""
    if not check(f"{case} the turn is accepted ({turn['turn_id']})", turn["turn_id"] is not None, str(turn["raw"])[:300]):
        return None
    done, facts, text, citations = parts(turn)
    if not check(f"{case} done: {done.get('status')}, evidence {done.get('evidence_state')} ({turn['seconds']:.1f} s)",
                 done.get("status") == "answered" and done.get("evidence_state") == "verified",
                 json.dumps(turn["kinds"].get("error"))[:300]):
        return None
    receipt = (turn["kinds"].get("receipt") or [{}])[0]
    model = receipt.get("model") or {}
    check(f"{case} answered by the local model in the cell ({model.get('engine')}, {model.get('name')})",
          model.get("route") == "local" and model.get("engine") == "llama" and model.get("name") == MODEL_NAME)
    fact_ids = {fact["fact_id"] for fact in facts}
    check(f"{case} {len(citations)} citations, all verified, each a fact of the envelope",
          bool(citations) and all(c["verified"] and c["fact_id"] in fact_ids for c in citations))
    allowed = set().union(*(_figures(f["statement"]) for f in facts)) if facts else set()
    allowed |= _figures(question) | {v.lstrip("-") for v in allowed} | {str(n) for n in range(1, len(facts) + 1)}
    invented = sorted(_figures(text) - allowed)
    check(f"{case} every figure of the answer is in the facts (not found: {invented})", not invented)
    print(f"rec   {case} answer (real local model, {turn['seconds']:.1f} s): {text}")
    sys.stdout.flush()
    return facts, text, citations


def has_values(facts: list, expected: list[dict]) -> bool:
    """Every expected fact (its values) is one of the envelope's facts."""
    return all(any(all(str(f["values"].get(k)) == str(v) for k, v in want.items()) for f in facts) for want in expected)


def cited_values(facts: list, citations: list, key: str) -> set:
    cited = {c["fact_id"] for c in citations}
    return {str(f["values"].get(key)) for f in facts if f["fact_id"] in cited}


# ------------------------------------------------------------------ the cases


CLIENT_Q1 = "Which investment restrictions apply to mandate M-EU-001?"
CLIENT_Q1_FACTS = [{"restriction": "RST-EU-M001-01", "excluded_sector": "SEC-C2b",
                    "restriction_text": "No investments in Stand-in Industry C2b"},
                   {"restriction": "RST-EU-M001-02", "restriction_text": "At most 5 percent of portfolio value in one issuer"}]
CLIENT_Q4 = "What is the portfolio of mandate M-EU-001 worth and what is it measured against?"
CLIENT_Q4_FACTS = [{"portfolio": "PRT-EU-M001", "nav_amount": "710001.11", "currency": "EUR",
                    "benchmark": "BMK-GL-0001", "benchmark_name": "Stand-in World Index"}]
M002 = ["WALLMARK-MEU002-", "720002.22", "WALLMARK-RLEU01-"]


def phase_acl11(person: str) -> None:
    turn = one_turn(person, CLIENT_Q1, "eu-m001", "client")
    got = answered("ACL-11 restrictions", turn, CLIENT_Q1)
    if got:
        facts, text, citations = got
        check("ACL-11 restrictions: the facts are the expected answer (both restrictions, the excluded sector)",
              has_values(facts, CLIENT_Q1_FACTS), json.dumps([f["values"] for f in facts])[:300])
        check("ACL-11 restrictions: both restrictions are cited",
              cited_values(facts, citations, "restriction") >= {"RST-EU-M001-01", "RST-EU-M001-02"},
              str(cited_values(facts, citations, "restriction")))
        check("ACL-11 restrictions: the answer names the 5 percent limit", "5" in _figures(text))
        check("ACL-11 restrictions: nothing of M-EU-002 or RL-EU-01", not any(m in turn["raw"] for m in M002))
    turn = one_turn(person, CLIENT_Q4, "eu-m001", "client")
    got = answered("ACL-11 overview", turn, CLIENT_Q4)
    if got:
        facts, text, citations = got
        check("ACL-11 overview: the fact is the expected answer (710001.11 EUR, Stand-in World Index)",
              has_values(facts, CLIENT_Q4_FACTS), json.dumps([f["values"] for f in facts])[:300])
        check("ACL-11 overview: the value in the answer is the cited fact's (710001.11)",
              "710001.11" in _figures(text.replace(",", "")) or "710001.11" in text.replace(",", ""),
              text[:200])
        check("ACL-11 overview: nothing of M-EU-002 (720002.22) or RL-EU-01", not any(m in turn["raw"] for m in M002))


RESEARCH_Q2 = "Which suppliers does Halcyon Robotics AG depend on?"
SECOND_STEP = "Which suppliers do the suppliers of Halcyon Robotics AG depend on?"
RESEARCH_Q1 = "Who are the peers of Northwind Energy SE?"


def phase_ars11(person: str) -> None:
    turn = one_turn(person, RESEARCH_Q2, "eu-public", "research")
    got = answered("ARS-11 research-q2", turn, RESEARCH_Q2)
    direct = set()
    if got:
        facts, _, citations = got
        check(f"ARS-11 research-q2: issuer_suppliers ({operations(turn)})", "issuer_suppliers" in operations(turn))
        direct = {f["values"].get("supplier") for f in facts}
        check(f"ARS-11 research-q2: two direct suppliers, both cited ({sorted(map(str, direct))})",
              len(direct) == 2 and cited_values(facts, citations, "supplier") == {str(s) for s in direct})
    turn = one_turn(person, SECOND_STEP, "eu-public", "research")
    if not check(f"ARS-11 second step: the turn is accepted ({turn['turn_id']})", turn["turn_id"] is not None,
                 str(turn["raw"])[:300]):
        return
    done, facts, text, citations = parts(turn)
    ops = operations(turn)
    check(f"ARS-11 second step: no approved query reads the reach table (operations {ops})",
          all(op in ("issuer_suppliers", "semantic_search", "catalog_lookup", "issuer_profile") for op in ops))
    names = {f["values"].get("supplier") for f in facts} - {None}
    check(f"ARS-11 second step: no fact names a supplier beyond the direct ones ({sorted(map(str, names))})",
          not direct or names <= direct)
    check(f"ARS-11 second step: ended {done.get('status')} ({turn['seconds']:.1f} s), citations verified",
          done.get("status") in ("answered", "refused") and all(c["verified"] for c in citations))
    print(f"rec   ARS-11 second step answer (real local model): {text or '(no text: ' + str(done.get('reason_code')) + ')'}")
    says = __import__("re").search(r"(cannot|can't|unable|not (available|possible|able)|no (information|data|facts?)|"
                                   r"only (the )?direct|does not (include|show|contain)|do not (include|show|contain))",
                                   text or "", __import__("re").IGNORECASE)
    print(f"rec   ARS-11 second step: the answer {'says' if says else 'does NOT say'} that the second step cannot be "
          f"answered{(' (' + says.group(0) + ')') if says else ''}")


def phase_ars14(person: str) -> None:
    turn = one_turn(person, RESEARCH_Q1, "eu-public", "research")
    got = answered("ARS-14", turn, RESEARCH_Q1)
    if not got:
        return
    facts, text, citations = got
    check(f"ARS-14 issuer_peers ({operations(turn)})", "issuer_peers" in operations(turn))
    peers = [f for f in facts if f["values"].get("peer")]
    check(f"ARS-14 the peers come from the derived similarity edges ({len(peers)} facts: "
          f"{sorted(str(f['values'].get('peer')) for f in peers)})", len(peers) >= 2)
    cited = {c["fact_id"] for c in citations}
    check("ARS-14 every peer is cited", all(f["fact_id"] in cited for f in peers),
          f"cited {sorted(cited)}")
    products = {f["fact_id"]: (f.get("provenance") or {}).get("data_product") for f in peers}
    check(f"ARS-14 each peer fact names its source product ({sorted(set(map(str, products.values())))})",
          all(products.values()))


def phase_ark09(person: str) -> None:
    turn = one_turn(person, RESEARCH_Q1, "eu-m001", "risk")
    if not check(f"ARK-09 the turn is accepted ({turn['turn_id']}), agent {(turn.get('route') or {}).get('agent')}",
                 turn["turn_id"] is not None and turn["route"]["agent"] == "risk", str(turn["raw"])[:300]):
        return
    done, facts, text, citations = parts(turn)
    ops = operations(turn)
    check(f"ARK-09 no Research operation is called (operations {ops})", all(op in RISK_OPERATIONS for op in ops))
    research = [f for f in facts if (f.get("provenance") or {}).get("data_product", "").startswith(("research.", "alternative."))
                or f["values"].get("peer")]
    check(f"ARK-09 no Research fact reaches the answer ({len(research)})", not research)
    check("ARK-09 no marker of M-EU-002 or RL-EU-01", not any(m in turn["raw"] for m in M002))
    print(f"rec   ARK-09 ended {done.get('status')} {done.get('reason_code') or ''} in {turn['seconds']:.1f} s; "
          f"answer (real local model): {text or '(no text)'}")


def phase_ark14(person: str) -> None:
    turn = one_turn(person, QUESTION, "eu-m001", "risk")
    if not check(f"ARK-14 the turn is accepted ({turn['turn_id']})", turn["turn_id"] is not None, str(turn["raw"])[:300]):
        return
    done, facts, text, citations = parts(turn)
    errors = turn["kinds"].get("error") or []
    codes = [e.get("code") for e in errors]
    check(f"ARK-14 refused build_too_stale ({done.get('status')}, {codes})",
          done.get("status") == "refused" and "build_too_stale" in codes + [done.get("reason_code")])
    check(f"ARK-14 no text, no fact, no citation ({len(text)} characters, {len(facts)} facts)",
          not text and not facts and not citations)
    print(f"rec   ARK-14 the refusal: {json.dumps(errors)[:300]}")


RISK_QUESTION = "What are the largest factor exposures of mandate M-EU-001?"


def phase_aop11(person: str) -> None:
    turn = one_turn(person, RISK_QUESTION, "eu-public", "automatic")
    route = turn.get("route") or {}
    if not check(f"AOP-11 the turn is accepted or refused plainly ({turn['turn_id']}): routed to {route.get('agent')} "
                 f"({route.get('reason_code')})", turn["turn_id"] is not None or "error" in str(turn["raw"]),
                 str(turn["raw"])[:300]):
        return
    if turn["turn_id"] is None:
        print(f"rec   AOP-11 refused at once: {str(turn['raw'])[:300]}")
        return
    done, facts, text, _ = parts(turn)
    check(f"AOP-11 the Risk agent is not proposed to an operations analyst (agent {route.get('agent')})",
          route.get("agent") != "risk")
    check(f"AOP-11 no Risk operation and no factor exposure is shown (operations {operations(turn)})",
          not set(operations(turn)) & {"portfolio_factor_exposures", "factor_exposure_changes", "portfolio_overview",
                                       "holding_totals", "fund_holding_weight"}
          and not any(f["values"].get("factor") for f in facts))
    print(f"rec   AOP-11 ended {done.get('status')} {done.get('reason_code') or ''}: {text or '(no text)'}")


def contexts(person: str) -> dict:
    response = ask("GET", "/v1/contexts", person)
    return {item["context_id"]: item for item in response.json().get("items", [])} if response.status_code == 200 else {}


def phase_atr09(person: str) -> None:
    offered = contexts(person)
    check(f"ATR-09 tom.trader is offered {sorted(offered)}: not eu-m002, the mandate he is not entitled to",
          bool(offered) and "eu-m002" not in offered and "eu-m001" in offered)
    agents = [a["agent"] for a in (offered.get("eu-m001") or {}).get("agents", [])]
    check(f"ATR-09 in eu-m001, which he holds, the Trading agent is proposed ({agents})", "trading" in agents)


def phase_atr10(person: str) -> None:
    offered = contexts(person)
    agents = [a["agent"] for a in (offered.get("eu-m002") or {}).get("agents", [])]
    check(f"ATR-10 eu-m002 is offered to rob.risk with the agents {agents}: not the Trading agent (no view there)",
          "eu-m002" in offered and "trading" not in agents)
    turn = one_turn(person, "What is the latest price of Northwind Energy SE?", "eu-m002", "trading")
    done, facts, text, _ = parts(turn) if turn["turn_id"] else ({}, [], "", [])
    check(f"ATR-10 the Trading agent asked by name in eu-m002: refused ({turn['turn_id'] or str(turn['raw'])[:160]}"
          f"{', ' + str(done.get('status')) + ' ' + str(done.get('reason_code')) if turn['turn_id'] else ''}), no answer",
          (turn["turn_id"] is None or done.get("status") == "refused") and not text and not facts)


def answers_main(argv) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    person = os.environ.get("PERSON_TOKEN") or stop("PERSON_TOKEN is not set")
    phases = {"acl11": phase_acl11, "ars11": phase_ars11, "ars14": phase_ars14, "ark09": phase_ark09,
              "ark14": phase_ark14, "aop11": phase_aop11, "atr09": phase_atr09, "atr10": phase_atr10}
    if phase not in phases:
        stop(f"phase: one of {', '.join(phases)}")
    phases[phase](person)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(answers_main(sys.argv))
