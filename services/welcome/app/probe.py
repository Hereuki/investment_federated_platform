"""Wait until the doors answer.

A door has passed when a plain GET of its address gives HTTP 200. A redirect, an error status,
a refused connection or a time-out all mean "not yet". The JSON body of a door's last answer
is kept (status 200 or 503): the banner reads the check "local_model" from the portals' answers.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

POLL_SECONDS = 5  # default of WELCOME_POLL_SECONDS
REQUEST_TIMEOUT_SECONDS = 5
REPORT_EVERY_SECONDS = 30
MAX_BODY_BYTES = 64 * 1024


@dataclass(frozen=True)
class Answer:
    passed: bool  # the door answered with status 200
    body: dict | None = None  # the JSON object it sent, if it sent one


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # a redirect is an answer that is not 200
        return None


# No proxy: the doors are inside the Compose network. No redirects. No credential is sent.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _body(response) -> dict | None:
    try:
        data = json.loads(response.read(MAX_BODY_BYTES + 1)[:MAX_BODY_BYTES].decode("utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def ask(url: str) -> Answer:
    request = urllib.request.Request(url, headers={"User-Agent": "welcome/1.0", "Accept": "application/json"})
    try:
        with _OPENER.open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return Answer(response.status == 200, _body(response))
    except urllib.error.HTTPError as exc:  # 503 with a body: not passed, but the body is kept
        with exc:
            return Answer(False, _body(exc))
    except Exception:  # any other failure means "no answer"
        return Answer(False, None)


def wait_for_doors(
    doors: dict[str, str],
    timeout_seconds: float,
    *,
    poll_seconds: float = POLL_SECONDS,
    check: Callable[[str], Answer] = ask,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    report: Callable[[list[str], int], None] = lambda waiting, seconds: None,
) -> tuple[list[str], dict[str, dict | None]]:
    """Poll every door (name -> address) until all have passed once, or the time is up.

    Returns the names that never passed, in the order given, and the body of each door's last
    answer (None if it gave none). Each door is tried at least once.
    """
    waiting = list(doors)
    last: dict[str, dict | None] = {name: None for name in doors}
    started = now()
    last_report = started
    while True:
        # All doors that still wait are asked at the same time, so that one slow door does
        # not eat the time of the others.
        with ThreadPoolExecutor(max_workers=len(waiting)) as pool:
            answers = list(pool.map(lambda name: check(doors[name]), waiting))
        for name, answer in zip(waiting, answers):
            last[name] = answer.body
        waiting = [name for name, answer in zip(waiting, answers) if not answer.passed]
        if not waiting:
            return [], last
        elapsed = now() - started
        if elapsed >= timeout_seconds:
            return waiting, last
        if now() - last_report >= REPORT_EVERY_SECONDS:
            last_report = now()
            report(waiting, int(elapsed))
        sleep(min(poll_seconds, max(timeout_seconds - elapsed, 0.1)))
