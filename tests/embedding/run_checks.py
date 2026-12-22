"""Checks of a running embedding server (cases EMB-01 to EMB-05 of
docs/test-plans/embedding-model.md, and cases 1 to 4 of docs/contracts/api/embedding.md,
section 7).

The server is the third-party image the platform uses as it is
(ghcr.io/huggingface/text-embeddings-inference:cpu-1.10 with BAAI/bge-small-en-v1.5). These
checks say what that image really answers. Where the contract says something else, the line
says so.

Settings (environment variables):
  EMBEDDING_URL        base address of the server. Default: http://embedding:8000
  EMBEDDING_URL_2      optional: a second server on the same model files (the other cell, or
                       the same server started again). The same text must give the same vector.
  WAIT_SECONDS         how long to wait for GET /health to answer 200. Default: 300
  EXPECT_NO_ROUTE_OUT  1 (default): this container shares an internal network with the server
                       and must not be able to open a connection to the internet. 0 skips it.

One line per check: "ok    ..." or "FAIL  ...". A line "note  ..." states a measured time
that is over the callers' limit; it fails nothing, because the time depends on the machine.
Exit code 0 when every check holds, else 1.
Only the standard library is used. The texts are invented; no text and no vector is printed.
"""

from __future__ import annotations

import json
import math
import os
import socket
import sys
import time
import urllib.error
import urllib.request

URL = os.environ.get("EMBEDDING_URL", "http://embedding:8000").rstrip("/")
URL_2 = os.environ.get("EMBEDDING_URL_2", "").rstrip("/")
WAIT_SECONDS = int(os.environ.get("WAIT_SECONDS", "300"))
EXPECT_NO_ROUTE_OUT = os.environ.get("EXPECT_NO_ROUTE_OUT", "1") == "1"

# The fixed values of docs/contracts/api/embedding.md, section 3.
MODEL_PATH = "/models/embedding/bge-small-en-v1.5"
DIMENSIONS = 384
MAX_TOKENS = 512
MAX_BATCH = 32
CALL_SECONDS = 10  # the time limit every caller uses (section 5); only reported here
TRANSPORT_SECONDS = 180  # how long these checks wait for one answer

# What the image cpu-1.10 answers to requests the contract calls defects of the caller, as
# measured on 2026-12-22: (HTTP status, error_type). The contract (section 4.1) says 413
# Validation for the first two. Callers act on "200 or not", so the difference changes no
# caller; the lines below still fail when the image starts to answer something else.
MEASURED = {
    "more than 32 inputs": (422, "Validation"),
    "an empty input": (400, "Empty"),
    "no input at all": (400, "Empty"),
    "a text over 512 tokens with truncate false": (422, "Validation"),
}
CONTRACT_SAYS = {
    "more than 32 inputs": 413,
    "an empty input": 413,
}

# Same call twice: the server must give the same numbers. Alone and in a batch: the numbers
# may differ in the last digits, because a batch is padded to its longest text.
SAME_CALL_TOLERANCE = 1e-6
BATCH_TOLERANCE = 1e-4

SENTENCE = "Aurora Global Equity Fund holds Cobalt Semiconductors Inc: weight 4.5 percent, quantity 12500."
QUESTION = "Which suppliers does Halcyon Robotics AG depend on?"
NEAR_1 = "Halcyon Robotics AG depends on three suppliers of precision gearboxes."
NEAR_2 = "Halcyon Robotics AG relies on three suppliers of precision gearboxes."
UNRELATED = "The canteen serves tomato soup and rye bread on Tuesday."
WORDS = (
    "fund holds issuer weight quantity supplier depends region sector rating coupon maturity "
    "price volume order trade desk limit breach report note risk exposure hedge yield spread"
).split()

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy
_failed = 0
_lines = 0


def ok(text: str) -> None:
    global _lines
    _lines += 1
    print(f"ok    {text}", flush=True)


def note(text: str) -> None:
    print(f"note  {text}", flush=True)


def timed(seconds: float, what: str) -> None:
    if seconds > CALL_SECONDS:
        note(f"{what} took {seconds:.1f} seconds; callers wait {CALL_SECONDS} seconds for one call")


def fail(text: str) -> None:
    global _failed, _lines
    _failed += 1
    _lines += 1
    print(f"FAIL  {text}", flush=True)


def check(holds: bool, text: str, otherwise: str = "") -> bool:
    if holds:
        ok(text)
    else:
        fail(f"{text}{': ' + otherwise if otherwise else ''}")
    return holds


def call(base: str, path: str, body: dict | None = None, timeout: float = TRANSPORT_SECONDS):
    """(status, parsed JSON or None). Status 0 means: no answer."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = urllib.request.Request(base + path, data=data, headers=headers)
    try:
        with _opener.open(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except (urllib.error.URLError, OSError):
        return 0, None
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, None


def embed(base: str, texts: list[str], truncate: bool = True):
    return call(base, "/embed", {"inputs": texts, "normalize": True, "truncate": truncate})


def vectors(base: str, texts: list[str]) -> list[list[float]]:
    """The vectors of `texts`, or an empty list (and a FAIL line) if the call did not answer 200."""
    status, answer = embed(base, texts)
    if status != 200 or not isinstance(answer, list):
        fail(f"POST /embed with {len(texts)} text(s) answered {status}, expected 200")
        return []
    return answer


def length(vector: list[float]) -> float:
    return math.sqrt(sum(x * x for x in vector))


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b)) / (length(a) * length(b))


def largest_difference(a: list[float], b: list[float]) -> float:
    return max(abs(x - y) for x, y in zip(a, b)) if len(a) == len(b) and a else float("inf")


def is_vector(candidate) -> bool:
    return (
        isinstance(candidate, list)
        and len(candidate) == DIMENSIONS
        and all(isinstance(x, float) and math.isfinite(x) for x in candidate)
    )


def long_text(words: int, tail: str) -> str:
    """`words` words: the same first 1,000, then a tail that differs with `tail`."""
    head = [WORDS[(i * 7) % len(WORDS)] for i in range(1000)]
    rest = [f"{tail}{WORDS[(i * 3) % len(WORDS)]}" for i in range(words - 1000)]
    return " ".join(head + rest)


def can_connect(host: str, port: int) -> str | None:
    """None if no connection opens, else a word saying that one did."""
    try:
        with socket.create_connection((host, port), timeout=3):
            return "connected"
    except OSError:
        return None


# ---------------------------------------------------------------------------------------

def wait_until_healthy(base: str) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        status, _ = call(base, "/health", timeout=3)
        if status == 200:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)


def emb_01_healthy_from_local_files(base: str) -> None:
    if not check(wait_until_healthy(base), f"EMB-01 GET /health answers 200 ({base})",
                 f"not within {WAIT_SECONDS} seconds"):
        return
    status, info = call(base, "/info")
    if not check(status == 200 and isinstance(info, dict), "EMB-01 GET /info answers 200 with a JSON object",
                 f"status {status}"):
        return
    check(info.get("model_id") == MODEL_PATH,
          f"EMB-01 the model is loaded from the volume: model_id is {MODEL_PATH}", f"model_id is {info.get('model_id')!r}")
    check(info.get("max_input_length") == MAX_TOKENS,
          f"EMB-01 /info: max_input_length is {MAX_TOKENS}", f"it is {info.get('max_input_length')!r}")
    check(info.get("max_client_batch_size") == MAX_BATCH,
          f"EMB-01 /info: max_client_batch_size is {MAX_BATCH}", f"it is {info.get('max_client_batch_size')!r}")
    check(info.get("auto_truncate") is True,
          "EMB-01 /info: auto_truncate is true (the image cuts long texts unless a call says truncate false)",
          f"it is {info.get('auto_truncate')!r}")
    ok(f"EMB-01 /info also says: version {info.get('version')}, model_dtype {info.get('model_dtype')}, "
       f"max_batch_requests {info.get('max_batch_requests')}, max_concurrent_requests {info.get('max_concurrent_requests')}")


def emb_01_no_route_out() -> None:
    if not EXPECT_NO_ROUTE_OUT:
        return
    for host, port in (("1.1.1.1", 443), ("example.com", 443)):
        check(can_connect(host, port) is None,
              f"EMB-01 from the network of the server no connection opens to {host}:{port}",
              "a connection opened: the network is not internal")


def emb_02_dimensions(base: str) -> None:
    one = vectors(base, [SENTENCE])
    if one:
        check(len(one) == 1 and is_vector(one[0]), f"EMB-02 one sentence gives one vector of {DIMENSIONS} numbers",
              f"{len(one)} vector(s), first has {len(one[0]) if isinstance(one[0], list) else '?'} entries")
    status, as_text = call(base, "/embed", {"inputs": SENTENCE, "normalize": True, "truncate": True})
    check(status == 200 and isinstance(as_text, list) and len(as_text) == 1 and is_vector(as_text[0])
          and bool(one) and largest_difference(as_text[0], one[0]) <= SAME_CALL_TOLERANCE,
          "EMB-02 \"inputs\" as one string gives the same single vector as an array of one", f"status {status}")
    two = vectors(base, [SENTENCE, QUESTION])
    if two:
        check(len(two) == 2 and all(is_vector(v) for v in two),
              f"contract case 1: two texts give two vectors of {DIMENSIONS} numbers", f"{len(two)} vector(s)")
        lengths = [length(v) for v in two if is_vector(v)]
        check(len(lengths) == 2 and all(abs(x - 1.0) <= 0.001 for x in lengths),
              "contract case 1: each vector has length 1 within 0.001 (normalised)",
              f"lengths {[round(x, 6) for x in lengths]}")
        check(largest_difference(two[0], two[1]) > 0.01, "contract case 1: two different texts give two different vectors")


def emb_03_same_text_same_vector(base: str) -> None:
    first, second = vectors(base, [SENTENCE]), vectors(base, [SENTENCE])
    if first and second:
        difference = largest_difference(first[0], second[0])
        check(difference <= SAME_CALL_TOLERANCE,
              f"EMB-03 the same sentence in two calls gives the same vector (largest difference {difference:.2e})",
              f"allowed {SAME_CALL_TOLERANCE:.0e}")

    # A batch of 32 texts of different lengths; three of them are also embedded alone.
    batch = [" ".join(WORDS[: 3 + (i * 5) % 20]) + f" item {i}." for i in range(MAX_BATCH)]
    batch[7] = SENTENCE
    started = time.monotonic()
    answers = vectors(base, batch)
    seconds = time.monotonic() - started
    if not answers:
        return
    check(len(answers) == MAX_BATCH and all(is_vector(v) for v in answers),
          f"EMB-03 a batch of {MAX_BATCH} short texts gives {MAX_BATCH} vectors of {DIMENSIONS} numbers "
          f"({seconds:.1f} seconds)", f"{len(answers)} vector(s)")
    timed(seconds, f"a batch of {MAX_BATCH} short texts")
    worst = 0.0
    in_order = True
    for index in (0, 7, MAX_BATCH - 1):
        alone = vectors(base, [batch[index]])
        if not alone:
            return
        worst = max(worst, largest_difference(alone[0], answers[index]))
        nearest = max(range(len(answers)), key=lambda other: cosine(alone[0], answers[other]))
        in_order = in_order and nearest == index
    check(worst <= BATCH_TOLERANCE,
          f"EMB-03 a text gives the same vector alone and in a batch (largest difference {worst:.2e})",
          f"allowed {BATCH_TOLERANCE:.0e}")
    check(in_order, "EMB-03 the vectors of a batch come in the order of the texts")


def emb_03_two_servers(base: str, other: str) -> None:
    if not check(wait_until_healthy(other), f"EMB-03 the second server answers ({other})",
                 f"not within {WAIT_SECONDS} seconds"):
        return
    here, there = vectors(base, [SENTENCE, QUESTION]), vectors(other, [SENTENCE, QUESTION])
    if here and there:
        difference = max(largest_difference(a, b) for a, b in zip(here, there))
        check(difference <= SAME_CALL_TOLERANCE,
              f"EMB-03 two servers on the same model files give the same vectors (largest difference {difference:.2e})",
              f"allowed {SAME_CALL_TOLERANCE:.0e}")


def emb_04_near_and_far(base: str) -> None:
    answers = vectors(base, [NEAR_1, NEAR_2, UNRELATED])
    if len(answers) != 3:
        return
    near, far = cosine(answers[0], answers[1]), cosine(answers[0], answers[2])
    check(near > far + 0.2,
          f"EMB-04 two near-identical sentences are closer (cosine {near:.3f}) than an unrelated one ({far:.3f})")


def emb_05_long_text(base: str) -> None:
    tail_a, tail_b = long_text(5000, "a"), long_text(5000, "b")
    started = time.monotonic()
    answers = vectors(base, [tail_a])
    timed(time.monotonic() - started, "one text of 5,000 words")
    if answers:
        check(len(answers) == 1 and is_vector(answers[0]) and abs(length(answers[0]) - 1.0) <= 0.001,
              "EMB-05 a text of 5,000 words with truncate true is accepted: one vector of "
              f"{DIMENSIONS} numbers, length 1 (contract case 3)")
        other = vectors(base, [tail_b])
        short = vectors(base, [" ".join(tail_a.split()[:40])])
        if other and short:
            difference = largest_difference(answers[0], other[0])
            check(difference <= BATCH_TOLERANCE,
                  "EMB-05 the text is cut at the end: two long texts with the same first 1,000 words and "
                  f"different ends give the same vector (largest difference {difference:.2e})")
            check(largest_difference(answers[0], short[0]) > 0.01,
                  "EMB-05 the first 40 words alone give another vector (the cut is not at the very start)")
    refused("a text over 512 tokens with truncate false", "EMB-05",
            {"inputs": [tail_a], "normalize": True, "truncate": False}, base)


def refused(name: str, case: str, body: dict, base: str) -> None:
    """The server must not answer 200; the status and error_type are compared with MEASURED."""
    status, answer = call(base, "/embed", body)
    error_type = answer.get("error_type") if isinstance(answer, dict) else None
    has_shape = isinstance(answer, dict) and isinstance(answer.get("error"), str) and isinstance(error_type, str)
    says = f" (the contract says {CONTRACT_SAYS[name]})" if name in CONTRACT_SAYS else ""
    if not check(status != 200 and 400 <= status < 500, f"{case} {name}: refused, not answered with vectors",
                 f"status {status}"):
        return
    check((status, error_type) == MEASURED[name],
          f"{case} {name}: the image answers {status} {error_type}{says}",
          f"measured before: {MEASURED[name][0]} {MEASURED[name][1]}")
    check(has_shape, f"{case} {name}: the body is {{\"error\": text, \"error_type\": text}}")


def batch_limits(base: str) -> None:
    texts = [f"text number {i}" for i in range(MAX_BATCH + 1)]
    refused("more than 32 inputs", "contract case 4", {"inputs": texts, "normalize": True, "truncate": True}, base)
    refused("an empty input", "limits", {"inputs": ["a text", ""], "normalize": True, "truncate": True}, base)
    refused("no input at all", "limits", {"inputs": [], "normalize": True, "truncate": True}, base)
    # A body the server cannot read at all is answered with plain text, not with its JSON error.
    status, answer = call(base, "/embed", {"normalize": True, "truncate": True})
    check(status == 422 and answer is None,
          "limits a request without \"inputs\": the image answers 422 with a body that is not JSON", f"status {status}")
    # A text of blanks is not "empty" for the image. Callers must not send one (section 4.1).
    status, answer = embed(base, [" "])
    check(status == 200 and isinstance(answer, list) and len(answer) == 1 and is_vector(answer[0]),
          "limits a text that is one blank: the image does not refuse it, it answers 200 with a vector",
          f"status {status}")
    # The image cuts a long text also when the caller leaves \"truncate\" out (/info: auto_truncate).
    status, answer = call(base, "/embed", {"inputs": [long_text(1200, "c")], "normalize": True})
    check(status == 200 and isinstance(answer, list) and len(answer) == 1 and is_vector(answer[0]),
          "limits a long text without \"truncate\": the image cuts it and answers 200", f"status {status}")
    after = vectors(base, [SENTENCE])
    check(bool(after) and is_vector(after[0]), "limits: after the refused calls the server still answers")


def main() -> int:
    emb_01_healthy_from_local_files(URL)
    if _failed:
        print(f"\nembedding checks: the server at {URL} is not usable; nothing else was tried")
        return 1
    emb_01_no_route_out()
    emb_02_dimensions(URL)
    emb_03_same_text_same_vector(URL)
    if URL_2:
        emb_03_two_servers(URL, URL_2)
    emb_04_near_and_far(URL)
    emb_05_long_text(URL)
    batch_limits(URL)
    if _failed:
        print(f"\nembedding checks: {_failed} FAILED of {_lines}")
        return 1
    print(f"\nembedding checks: all hold ({_lines} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
