"""A person's browser window: a fresh Playwright browser context (no cookies, no storage) with
the WEB-10 watcher, a recorder of everything it sent and received, and a first tab on a portal."""

from __future__ import annotations

from dataclasses import dataclass

from playwright.sync_api import Browser, BrowserContext

from app.portal import WATCH_SCRIPT, Portal, Seen

# One step may wait this long for the page (a sign-in, a screen, a two-person approval); waiting
# for a filed answer has its own limit (E2E_ANSWER_TIMEOUT_S).
STEP_TIMEOUT_MS = 30_000


def origin_of(cell: str, settings) -> str:
    return {"eu": settings.e2e_eu_url, "us": settings.e2e_us_url}[cell]


@dataclass
class Window:
    context: BrowserContext
    seen: Seen
    portal: Portal

    def tab(self, cell: str, settings) -> Portal:
        """Another tab of the same browser (the same cookies), on the portal of `cell`."""
        page = self.context.new_page()
        page.set_default_timeout(STEP_TIMEOUT_MS)
        return Portal(page, origin_of(cell, settings), settings.e2e_signin_url, settings.e2e_answer_timeout_s)


def new_window(browser: Browser, settings, cell: str = "eu") -> Window:
    context = browser.new_context()
    context.add_init_script(WATCH_SCRIPT)
    seen = Seen().attach(context)
    page = context.new_page()
    page.set_default_timeout(STEP_TIMEOUT_MS)
    portal = Portal(page, origin_of(cell, settings), settings.e2e_signin_url, settings.e2e_answer_timeout_s)
    return Window(context=context, seen=seen, portal=portal)
