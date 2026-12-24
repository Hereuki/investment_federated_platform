"""What a person does in the portal, as Playwright steps (sync API), and what the browser saw.

Every wait is on the page's own state (an address, a heading, the answer's banner, a refusal
panel), never on a timer: the earlier browser walk raced the first answer by about 200 ms when
it waited on a fixed delay (integration of phase D, part B). The only sleeps are the pauses
between retries of a question the platform refused because the agent was busy.

A question is retried when the platform says the agent cannot take it now: the agent's own 429
`agent_busy` reaches the browser as the refusal `agent_unavailable`; `too_many_turns` is the
person's own limit of two. Another suite (the barrier tests) may be asking the same agents.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from playwright.sync_api import BrowserContext, Page, Request, Response

from app.demo_world import Person

KEYCLOAK_PATH = "/realms/ifp/"
CONVERSATION_URL = re.compile(r"/c/cnv_[0-9a-f]{32}$")
TURN_EVENTS = re.compile(r"/api/v1/turns/(trn_[0-9a-f]{32})/events")
JWT_SHAPE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")
RETRYABLE = frozenset({"agent_unavailable", "too_many_turns"})
RETRY_PAUSES_S = (3, 6, 12, 20, 30)

# The watcher of WEB-10, installed before the page's first script: no answer text may be on the
# page while progress is shown, and none before its receipt exists.
WATCH_SCRIPT = """
(() => {
  window.__e2e = { overlap: 0, answerWithoutReceipt: 0, progress: [], firstProgressAt: 0, answerAt: 0, policy: 0 };
  document.addEventListener("securitypolicyviolation", () => (window.__e2e.policy += 1));
  const watch = () => {
    const progress = document.querySelector(".progress p");
    const answer = document.querySelector(".answer-text");
    const receipt = document.querySelector(".receipt") ||
      [...document.querySelectorAll("[role='tab']")].some((tab) => /Receipt/.test(tab.textContent || ""));
    if (progress && answer) window.__e2e.overlap += 1;
    if (answer && !receipt) window.__e2e.answerWithoutReceipt += 1;
    if (answer && !window.__e2e.answerAt) window.__e2e.answerAt = performance.now();
    const line = progress && progress.textContent;
    if (line && window.__e2e.progress[window.__e2e.progress.length - 1] !== line) {
      if (!window.__e2e.firstProgressAt) window.__e2e.firstProgressAt = performance.now();
      window.__e2e.progress.push(line);
    }
  };
  new MutationObserver(watch).observe(document, { subtree: true, childList: true, characterData: true });
})();
"""


@dataclass
class Seen:
    """Every request and response of one browser context (one person's browser)."""

    requests: list[dict] = field(default_factory=list)  # url, method, headers, post_data
    responses: list[dict] = field(default_factory=list)  # url, status, headers
    bodies: list[tuple[str, str]] = field(default_factory=list)  # (url, text) of JSON and HTML answers
    unreadable: int = 0

    def attach(self, context: BrowserContext) -> "Seen":
        context.on("request", self._request)
        context.on("response", self._response)
        return self

    def _request(self, request: Request) -> None:
        try:
            post = request.post_data
        except Exception:  # a binary body
            post = None
        self.requests.append({"url": request.url, "method": request.method, "headers": request.headers, "post_data": post})

    def _response(self, response: Response) -> None:
        headers = response.headers
        self.responses.append({"url": response.url, "status": response.status, "headers": headers})
        kind = headers.get("content-type", "")
        # An event stream is read by the page as it arrives; asking for its whole body here
        # would wait for its end. Its events are checked by what the page draws.
        if "application/json" in kind or "text/html" in kind:
            try:
                self.bodies.append((response.url, response.text()))
            except Exception:
                self.unreadable += 1

    def turn_ids(self) -> list[str]:
        out = []
        for r in self.requests:
            m = TURN_EVENTS.search(r["url"])
            if m and m.group(1) not in out:
                out.append(m.group(1))
        return out


@dataclass
class Outcome:
    """How one question ended, as the page shows it."""

    answered: bool
    code: str | None = None  # the refusal's code (data-code of the panel)
    sentence: str | None = None
    seconds: float = 0.0
    tries: int = 1
    url: str = ""

    def __str__(self) -> str:
        if self.answered:
            return f"answered in {self.seconds:.1f} s ({self.tries} tries)"
        return f"refused {self.code}: {self.sentence} ({self.tries} tries)"


class Portal:
    """One person's browser on the portal of one cell."""

    def __init__(self, page: Page, origin: str, signin_origin: str, timeout_s: int):
        self.page = page
        self.origin = origin
        self.signin_origin = signin_origin
        self.timeout_ms = timeout_s * 1000

    # ------------------------------------------------------------------ sign-in
    def sign_in(self, person: Person, *, expect_form: bool | None = None) -> bool:
        """Opens /signin, follows "Sign in" to the sign-in pages on 8082 and back. Fills the form
        when Keycloak shows it (it does not when the browser already holds a sign-in session).
        Returns whether the form was shown."""
        page = self.page
        page.goto(f"{self.origin}/signin")
        link = page.get_by_role("link", name="Sign in")
        link.wait_for()
        link.click()
        form_or_back = re.compile(
            rf"^({re.escape(self.signin_origin)}{re.escape(KEYCLOAK_PATH)}.*|{re.escape(self.origin)}/(contexts|ask|c/.*)?)$"
        )
        page.wait_for_url(form_or_back)
        shown = page.url.startswith(self.signin_origin)
        if expect_form is not None:
            assert shown == expect_form, f"the sign-in form was {'shown' if shown else 'not shown'}: {page.url}"
        if shown:
            page.fill("#username", person.username)
            page.fill("#password", person.password)
            page.click("#kc-login")
        page.wait_for_url(re.compile(rf"^{re.escape(self.origin)}/(contexts|ask|c/.*)?$"))
        return shown

    def sign_out(self) -> None:
        self.page.get_by_role("button", name="Sign out").click()
        self.page.get_by_role("link", name="Sign in").wait_for()

    def me(self) -> dict:
        return self.page.evaluate("() => fetch('/api/v1/me').then((r) => r.json())")

    def api(self, method: str, path: str, body: dict | None = None) -> dict:
        """A call from the page itself, as the application makes it (same origin, the CSRF
        header named by GET /api/v1/me on changing requests). Used only where a case must
        bypass the screen (WEB-21) or read what the screen drew from (WEB-16, WEB-24)."""
        return self.page.evaluate(
            """async ([method, path, body]) => {
                const me = await fetch('/api/v1/me').then((r) => r.json());
                const headers = { 'Content-Type': 'application/json' };
                if (method !== 'GET' && me.csrf) {
                  const value = document.cookie.split('; ').find((c) => c.startsWith(me.csrf.cookie + '='));
                  if (value) headers[me.csrf.header] = decodeURIComponent(value.split('=').slice(1).join('='));
                }
                const r = await fetch(path, { method, headers, body: body === null ? undefined : JSON.stringify(body) });
                let json = null;
                try { json = await r.json(); } catch (e) { json = null; }
                return { status: r.status, body: json };
            }""",
            [method, path, body],
        )

    # ------------------------------------------------------------------ contexts
    def open_picker(self) -> list[str]:
        page = self.page
        page.goto(f"{self.origin}/contexts")
        page.get_by_role("heading", name="Where are you working?").wait_for()
        page.locator(".cards, .empty").first.wait_for()
        return page.locator(".card-title").all_text_contents()

    def pick_context(self, label: str) -> None:
        self.open_picker()
        self.page.locator(".card", has=self.page.locator(".card-title", has_text=re.compile(rf"^{re.escape(label)}$"))).click()
        self.page.wait_for_url(f"{self.origin}/ask")
        self.question_box().wait_for()

    def question_box(self):
        return self.page.get_by_role("textbox", name="Your question")

    def suggestions(self) -> list[str]:
        section = self.page.get_by_role("region", name="Suggested questions")
        section.wait_for()
        return section.get_by_role("button").all_text_contents()

    def agent_names(self) -> list[str]:
        """The agents of the chip, without "Automatic"."""
        options = self.page.get_by_role("combobox", name="Agent").locator("option").all_text_contents()
        return [o for o in options if o != "Automatic"]

    # ------------------------------------------------------------------ asking
    def ask(self, question: str | None, *, agent_label: str | None = None, context_label: str | None = None,
            dates: tuple[str, str] | None = None, retry: bool = True) -> Outcome:
        """On /ask: types the question (None: the box is already filled), chooses the agent and
        the time pair when given, sends, and waits until the page shows the filed answer or a
        refusal. A busy agent is asked again after a pause (the context is chosen again first
        when `context_label` is given)."""
        started = time.monotonic()
        tries = 0
        filled = question if question is not None else self.question_box().input_value()
        while True:
            tries += 1
            if tries > 1 and context_label:
                self.pick_context(context_label)
            if question is not None or tries > 1:
                self.question_box().fill(filled)
            if agent_label:
                self.page.get_by_role("combobox", name="Agent").select_option(label=agent_label)
            if dates:
                self.page.get_by_role("combobox", name="Time").select_option(label="Choose dates")
                self.page.get_by_label("True as of").fill(dates[0])
                self.page.get_by_label("As known on").fill(dates[1])
            outcome = self.send_and_wait()
            outcome.tries = tries
            outcome.seconds = time.monotonic() - started
            if outcome.answered or not retry or outcome.code not in RETRYABLE or tries > len(RETRY_PAUSES_S):
                return outcome
            time.sleep(RETRY_PAUSES_S[tries - 1])
            if not context_label:
                self.page.goto(f"{self.origin}/ask")
                self.question_box().wait_for()

    def send_and_wait(self) -> Outcome:
        page = self.page
        page.get_by_role("button", name="Send").click()
        # Either the turn is made (the address becomes the conversation's) or the Ask screen
        # shows the platform's refusal of the request itself.
        page.wait_for_function(
            """() => /\\/c\\/cnv_[0-9a-f]{32}$/.test(location.pathname) || document.querySelector('.ask .refusal')""",
            timeout=60_000,
        )
        if not CONVERSATION_URL.search(page.url):
            return self._refusal(page.locator(".ask .refusal").first)
        return self.wait_for_turn()

    def wait_for_turn(self, *, timeout_ms: int | None = None) -> Outcome:
        """Waits until the newest turn on the page shows its filed answer or a refusal."""
        page = self.page
        page.wait_for_function(
            """() => {
                const banner = [...document.querySelectorAll('.banner-verified, .banner-incomplete')];
                return banner.length > 0 || document.querySelector('.conversation .refusal');
            }""",
            timeout=timeout_ms or self.timeout_ms,
        )
        refusal = page.locator(".conversation .refusal")
        if refusal.count():
            return self._refusal(refusal.last)
        return Outcome(answered=True, url=page.url)

    def _refusal(self, panel) -> Outcome:
        return Outcome(
            answered=False,
            code=panel.get_attribute("data-code"),
            sentence=panel.locator(".refusal-sentence").text_content() if panel.locator(".refusal-sentence").count() else panel.text_content(),
            url=self.page.url,
        )

    # ------------------------------------------------------------------ reading an answer
    def banner(self) -> str:
        return self.page.locator(".banner-verified, .banner-incomplete").last.text_content() or ""

    def markers(self) -> int:
        return self.page.locator(".answer-text .marker").count()

    def tab(self, name: str):
        self.page.get_by_role("tab", name=name).last.click()
        return self.page.get_by_role("tabpanel").last

    def fact_rows(self) -> tuple[int, int]:
        self.tab("Facts")
        rows = self.page.locator("table.facts tbody tr")
        return rows.count(), self.page.locator("table.facts tbody tr .mark.verified").count()

    def receipt(self) -> str:
        self.tab("Receipt")
        receipt = self.page.locator(".receipt").last
        receipt.wait_for()
        return receipt.text_content() or ""

    def title(self) -> str:
        return self.page.locator(".conversation-header h1").text_content() or ""

    def watch(self) -> dict:
        return self.page.evaluate("() => window.__e2e")
