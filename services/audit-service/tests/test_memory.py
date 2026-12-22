"""Memory: request bodies in work at one moment are bounded (app/api.py, BodyBudget and
body_cost). The service has 160 MiB and, on a host without swap, is ended when it needs
more. Review finding M3: three events of the largest size at once ended it.

The same three events against the real container, without swap: tests/test_l2.py.
"""

import asyncio
import json
import time
import tracemalloc

import pytest

from support import new_id

EMOJI = "\U0001F600"   # outside the Basic Multilingual Plane: four bytes per character in memory


def test_m3_small_bodies_are_free_and_others_are_charged_their_worst_cost():
    from app import api

    budget = api.BodyBudget(total_bytes=800, small_bytes=10)
    assert budget.charge_of("10") == 0            # nearly every event: never counted, never waits
    assert budget.charge_of("11") == 132          # 12 bytes of memory per body byte
    assert budget.charge_of("66") == 792
    assert budget.charge_of("67") == 800 and budget.charge_of("5000") == 800   # never more than the whole
    # No declared length, or one that is no number: charged as the largest.
    assert budget.charge_of(None) == 800 and budget.charge_of("x") == 800 and budget.charge_of("-1") == 800
    assert api.BodyBudget().total == api.BODY_MEMORY_BYTES
    # The limits of the contract: one event of the largest size takes the whole budget.
    assert api.BodyBudget().charge_of(str(16 * 1024 * 1024)) == api.BODY_MEMORY_BYTES


def test_m3_large_bodies_are_worked_on_one_after_the_other():
    from app import api

    async def scenario():
        budget = api.BodyBudget(total_bytes=100, wait_seconds=5, small_bytes=0)
        order, highest = [], []

        async def body(name, charge):
            await budget.take(charge)
            order.append(("in", name))
            highest.append(budget.in_use)
            await asyncio.sleep(0.02)
            order.append(("out", name))
            budget.give_back(charge)

        await asyncio.gather(body("a", 100), body("b", 100), body("c", 100), body("d", 60), body("e", 40))
        return order, max(highest), budget

    order, highest, budget = asyncio.run(scenario())
    assert highest <= 100 and budget.in_use == 0 and budget.waiting == 0
    assert sorted(name for step, name in order if step == "in") == ["a", "b", "c", "d", "e"]
    inside = set()
    for step, name in order:   # a body of the full size is never inside together with another
        inside.add(name) if step == "in" else inside.discard(name)
        assert len(inside) <= 1 or inside <= {"d", "e"}, order


def test_m3_a_body_that_waits_too_long_or_behind_too_many_is_refused():
    from app import api

    async def scenario():
        budget = api.BodyBudget(total_bytes=100, wait_seconds=0.05, max_waiting=1, small_bytes=0)
        await budget.take(100)
        with pytest.raises(api.Busy):
            await budget.take(1)                      # waits 0.05 s, then gives up
        assert budget.waiting == 0 and budget.in_use == 100
        waiting = asyncio.create_task(budget.take(60))
        await asyncio.sleep(0)
        assert budget.waiting == 1
        with pytest.raises(api.Busy):
            await budget.take(1)                      # one waits already: refused at once
        budget.give_back(100)
        await waiting
        assert budget.in_use == 60 and budget.waiting == 0
        await budget.take(40)                         # fits beside it
        assert budget.in_use == 100

    asyncio.run(scenario())


def test_m3_a_cancelled_wait_leaves_the_budget_as_it_was():
    from app import api

    async def scenario():
        budget = api.BodyBudget(total_bytes=100, wait_seconds=5, small_bytes=0)
        await budget.take(100)
        waiting = asyncio.create_task(budget.take(100))
        await asyncio.sleep(0)
        waiting.cancel()                              # the sender went away
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert budget.waiting == 0 and budget.in_use == 100
        budget.give_back(100)
        await budget.take(100)

    asyncio.run(scenario())


def test_m3_once_a_body_is_read_its_charge_is_raised_to_what_parsing_it_takes():
    from app import api

    async def scenario():
        budget = api.BodyBudget(total_bytes=1000, wait_seconds=0.05, small_bytes=10)
        lease = await budget.lease("50")
        assert lease.charge == 600 and budget.in_use == 600
        await lease.settle(100)                       # the usual case: less than the worst. Not lowered.
        assert lease.charge == 600 and budget.in_use == 600
        other = await budget.lease("25")
        assert budget.in_use == 900
        with pytest.raises(api.Busy):                 # more than was charged, and it does not fit
            await lease.settle(750)
        assert lease.charge == 600 and budget.in_use == 900 and budget.waiting == 0
        other.release()
        await lease.settle(750)                       # now it fits
        assert lease.charge == 750 and budget.in_use == 750
        await lease.settle(5000)                      # never more than the whole
        assert budget.in_use == 1000
        lease.release()
        lease.release()                               # a second release gives nothing back twice
        assert budget.in_use == 0
        small = await budget.lease("10")
        await small.settle(99999)                     # a small body is never counted
        small.release()
        assert budget.in_use == 0
        with pytest.raises(api.Busy):                 # nothing is held when the lease is refused
            full = await budget.lease("5000")
            await budget.lease("5000")
        assert budget.in_use == 1000
        full.release()

    asyncio.run(scenario())


X = "x" * 300000
# name: (body, cost per byte of the body or None). The cost of these is what their texts take.
TEXTS = {
    "ascii": ('{"text": "' + X + '"}', 2),                                         # bytes + text
    "ascii with a backslash": ('{"text": "' + X + '\\n"}', 2.25),                # text + a buffer a quarter too large
    "latin-1": ('{"text": "' + "\u00e9" * 300000 + '"}', 3),                       # decoding: bytes + two buffers
    "latin-1 after a backslash": ('{"text": "\\n' + X + '\u00e9"}', None),
    "one character from U+0100 on": ('{"text": "' + X + '\u4e2d"}', 4),            # text 2x, parsed 2x
    "one character outside the plane": ('{"text": "' + X + EMOJI + '"}', 8),
    "only such characters": ('{"text": "' + EMOJI * 100000 + '"}', 7),             # decoding
    "an escape of a latin-1 character": ('{"text": "' + X + '\\u00e9"}', 4.75),
    "an escape of a character from U+0100 on": ('{"text": "' + X + '\\u4e2d"}', 4.75),
    "an escape of a character outside the plane": ('{"text": "' + X + '\\ud83d\\ude00"}', 8.5),
    "two escapes that widen twice": ('{"text": "' + X[:150000] + '\\u4e2d' + X[:150000] + '\\ud83d\\ude00"}', 8.5),
    "wide text and a backslash": ('{"text": "' + EMOJI + X + '\\n"}', 11.5),
    "the worst found": ('{"a": "' + EMOJI + '", "text": "' + X[:150000] + '\\n\\u4e2d' + X[:150000]
                        + '\\ud83d\\ude00"}', 11.5),
}
MANY = 20000
# Bodies of very many values: what they cost is not their texts.
VALUES = {
    "empty arrays": "[" + ",".join(["[]"] * MANY) + "]",
    "empty objects": "[" + ",".join(["{}"] * MANY) + "]",
    "objects of one member": "[" + ",".join(['{"a":{}}'] * MANY) + "]",
    "numbers": "[" + ",".join(["1.5"] * MANY) + "]",
    "arrays of one number": "[" + ",".join(["[1.5]"] * MANY) + "]",
    "short texts": "[" + ",".join(['"ab"'] * MANY) + "]",
    "short wide texts with a backslash": "[" + ",".join(['"a\\n' + EMOJI + '"'] * MANY) + "]",
    "one object of many members": "{" + ",".join('"k%d":"vw"' % i for i in range(MANY)) + "}",
    "one object of many wide members": "{" + ",".join('"%s\\nk%d":"%s\\nw"' % (EMOJI, i, EMOJI) for i in range(MANY)) + "}",
    "objects in objects with wide keys": "[" + ",".join('{"%sk%d":{"%sj%d":{}}}' % (EMOJI, i, EMOJI, i)
                                                        for i in range(MANY)) + "]",
    "objects of six members": "[" + ",".join(['{"a":1.5,"b":2.5,"c":3.5,"d":4.5,"e":5.5,"f":6.5}'] * MANY) + "]",
    "arrays in arrays": "[" + ",".join(["[" * 300 + "]" * 300] * 60) + "]",
}


def parsing_peak(original: bytes) -> int:
    """What it takes to parse this body the way read_json does: the bytes and the text,
    then the text and the parsed values."""
    tracemalloc.start()
    try:
        data = bytearray(original)
        decoded = data.decode("utf-8")
        del data
        parsed = json.loads(decoded)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert parsed
    return peak


@pytest.mark.parametrize("name", list(TEXTS))
def test_m3_the_cost_of_a_body_is_an_upper_bound_of_what_parsing_it_takes(name):
    from app import api

    text, per_byte = TEXTS[name]
    original = text.encode("utf-8")
    cost = api.body_cost(original)
    assert cost == api.body_cost(bytearray(original))
    if per_byte is not None:
        assert 0 <= cost - per_byte * len(original) < 3 * api.VALUE_MEMORY_BYTES + api.PARSER_MEMORY_BYTES + 100, \
            (cost, len(original))
    assert cost <= api.BODY_COST_PER_BYTE * len(original)   # what the budget charges before reading is enough
    peak = parsing_peak(original)
    assert peak <= cost, (peak, cost)
    assert peak >= cost // 2, (peak, cost)   # and not a wild guess


@pytest.mark.parametrize("name", list(VALUES))
def test_m3_the_cost_of_a_body_of_very_many_values_is_an_upper_bound_too(name):
    from app import api

    original = VALUES[name].encode("utf-8")
    cost = api.body_cost(original)
    peak = parsing_peak(original)
    assert peak <= cost, (peak, cost)
    if name == "empty objects":
        # Such a body takes more than twice what it is charged before it is read: the reason
        # why the charge is settled once the body is there.
        assert peak > 2 * api.BODY_COST_PER_BYTE * len(original)


def test_m3_the_values_of_a_body_are_counted_outside_its_texts_and_in_one_pass():
    from app import api

    # Commas and brackets inside a text are no values, also behind an escaped quotation mark.
    quiet = b'{"text": "' + b'xxx\\"' * 200 + b'"}'
    loud = b'{"text": "' + b',[{\\"' * 200 + b'"}'
    assert api.body_cost(loud) == api.body_cost(quiet)
    # Outside a text each of them is one value.
    one_text = b'{"text": "' + b"x" * 1000 + b'"}'
    more_values = b'{"text": "' + b"x" * 987 + b'", "a": [1, 2]}'
    assert len(more_values) == len(one_text)
    assert api.body_cost(more_values) - api.body_cost(one_text) == 3 * api.VALUE_MEMORY_BYTES
    # A body that is not JSON is counted too, and never read twice: a text that does not end,
    # with a quotation mark in every second place, took minutes before the pattern was fixed.
    for broken in (b'"' + b'\\"' * 1000000, b'"' + b'\\"' * 1000000 + b"\\", b'["a", "b', b'"x' * 1000000, b""):
        started = time.monotonic()
        assert api.body_cost(broken) >= 2 * len(broken)
        assert time.monotonic() - started < 5


def test_m3_a_body_that_would_take_too_much_memory_is_refused_before_it_is_parsed(unit, monkeypatch):
    from app import api

    token = unit.creds.session()[0]
    wide = [{"kind": "question", "text": "x" * 200000 + EMOJI}]     # 0.2 MB of bytes, 1.6 MB to parse
    plain = [{"kind": "question", "text": "x" * 200000}]            # 0.4 MB to parse
    assert unit.event("ask-service", "question.received", session=token, payloads=wide).status_code == 201
    monkeypatch.setattr(api, "BODY_MEMORY_BYTES", 1000000)
    before = len(unit.rows())
    refused = unit.event("ask-service", "question.received", session=token, payloads=wide)
    assert unit.code(refused) == (413, "payload_too_large") and len(unit.rows()) == before
    assert unit.event("ask-service", "question.received", session=token, payloads=plain).status_code == 201
    # A body over half of the limit can never fit: refused by its declared length alone.
    large = [{"kind": "question", "text": "x" * 600000}]
    assert unit.code(unit.event("ask-service", "question.received", session=token, payloads=large)) \
        == (413, "payload_too_large")
    assert len(unit.rows()) == before + 1


def test_m3_while_the_budget_is_full_a_large_body_gets_503_and_a_small_one_is_served(unit):
    budget = unit.app.state.body_budget
    budget._wait = 0.05
    token = unit.creds.session()[0]
    large = [{"kind": "question", "text": "x" * 100000}]
    budget.in_use = budget.total                      # as if an event of the largest size were in work
    try:
        before = len(unit.rows())
        refused = unit.event("ask-service", "question.received", session=token, payloads=large)
        assert unit.code(refused) == (503, "audit_unavailable") and refused.headers["retry-after"] == "1"
        assert refused.json()["error"]["audit_ref"] is None and len(unit.rows()) == before   # nothing appended
        answer = unit.file(token, {"question_ref": new_id("evt"), "answer": {"text": "y" * 100000, "citations": []},
                                   "envelopes": []})
        assert unit.code(answer) == (503, "audit_unavailable") and answer.headers["retry-after"] == "1"
        small = unit.event("tick-ingest", "tick.window", fields={"window_id": "w-1"})
        assert small.status_code == 201               # the usual event never waits
    finally:
        budget.in_use = 0
    stored = unit.event("ask-service", "question.received", session=token, payloads=large)
    assert stored.status_code == 201 and budget.in_use == 0   # the charge was given back
    # A refused request gives its charge back too.
    assert unit.code(unit.event("ask-service", "nonsense.type", session=token, payloads=large)) \
        == (422, "event_type_unknown")
    assert budget.in_use == 0 and budget.waiting == 0


def test_m3_a_body_of_very_many_values_is_charged_what_it_takes_or_refused(unit, monkeypatch):
    from app import api

    budget = unit.app.state.body_budget
    budget._wait = 0.05
    # 90 kB of empty objects: charged 1.1 MB before it is read, takes about 15 MB to parse.
    dense = b'{"event_type": "tick.window", "fields": {"window_id": "w-1"}, "more": [' + b"{}," * 30000 + b"{}]}"
    cost = api.body_cost(dense)
    assert cost > 10 * budget.charge_of(str(len(dense)))
    before = len(unit.rows())

    def send():
        return unit.call("tick-ingest", "POST", "/v1/events", content=dense,
                         headers={"Content-Type": "application/json"})

    assert unit.code(send()) == (422, "validation_failed")       # it fits: parsed, and then not an event
    assert budget.in_use == 0
    budget.in_use = budget.total - cost + 1                         # the first charge fits, the rest does not
    try:
        refused = send()
        assert unit.code(refused) == (503, "audit_unavailable") and refused.headers["retry-after"] == "1"
        assert budget.in_use == budget.total - cost + 1 and budget.waiting == 0
    finally:
        budget.in_use = 0
    monkeypatch.setattr(api, "BODY_MEMORY_BYTES", cost - 1)        # more than one body may take at all
    assert unit.code(send()) == (413, "payload_too_large")
    assert budget.in_use == 0 and len(unit.rows()) == before
