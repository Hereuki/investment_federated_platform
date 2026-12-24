"""WEB-25: keyboard only. rob.risk signs in, picks a context, asks and reads the receipt with the
keyboard alone (Tab, Shift+Tab, Enter, the arrow keys, typing): no click, no mouse. Every control
of the portal that takes the focus on the way shows a visible focus and has a name.

The sign-in pages on 8082 are Keycloak's own; they are walked by keyboard too, but their styling
is not this platform's, so the focus and name rule is checked on the portal's pages only.
"""

import pytest

PERSON = "rob.risk"
CONTEXT = "Mandate M-EU-001 (EU)"
QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"

FOCUSED = """() => {
  const e = document.activeElement;
  if (!e || e === document.body) return null;
  const s = getComputedStyle(e);
  const byId = (ids) => (ids || '').split(' ').map((i) => document.getElementById(i)).filter(Boolean)
    .map((x) => x.textContent.trim()).join(' ');
  const labels = e.labels ? [...e.labels].map((l) => l.textContent.trim()).join(' ') : '';
  const name = (e.getAttribute('aria-label') || byId(e.getAttribute('aria-labelledby')) || labels ||
    (e.tagName === 'TEXTAREA' || e.tagName === 'INPUT' || e.tagName === 'SELECT' ? '' : e.textContent.trim()) ||
    e.getAttribute('title') || '').replace(/\\s+/g, ' ');
  const visible = (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || s.boxShadow !== 'none';
  return { tag: e.tagName.toLowerCase(), id: e.id, role: e.getAttribute('role') || '', name, visible,
           text: e.textContent.trim().slice(0, 80), href: e.getAttribute('href') || '' };
}"""


class Keyboard:
    def __init__(self, page, portal_origin):
        self.page = page
        self.origin = portal_origin
        self.seen = []

    def focused(self):
        return self.page.evaluate(FOCUSED)

    def tab_to(self, wanted, limit=80, back=False):
        """Presses Tab (Shift+Tab when back) until wanted(focused) holds. Records every control
        of the portal that took the focus on the way."""
        for _ in range(limit):
            self.page.keyboard.press("Shift+Tab" if back else "Tab")
            now = self.focused()
            if now and self.page.url.startswith(self.origin):
                self.seen.append(now)
            if now and wanted(now):
                return now
        pytest.fail(f"the focus never reached the control (last: {self.focused()})")


@pytest.mark.web("WEB-25")
def test_web_25_sign_in_pick_ask_and_read_the_receipt_by_keyboard(open_window, world):
    window = open_window("eu")
    portal = window.portal
    page = portal.page
    person = world.person(PERSON)
    keys = Keyboard(page, portal.origin)

    # sign in
    page.goto(f"{portal.origin}/signin")
    page.get_by_role("link", name="Sign in").wait_for()
    keys.tab_to(lambda f: f["tag"] == "a" and f["name"] == "Sign in")
    page.keyboard.press("Enter")
    page.wait_for_url(lambda url: url.startswith(portal.signin_origin))
    page.locator("#username").wait_for()
    if (keys.focused() or {}).get("id") != "username":
        keys.tab_to(lambda f: f["id"] == "username")
    page.keyboard.type(person.username)
    keys.tab_to(lambda f: f["id"] == "password")
    page.keyboard.type(person.password)
    page.keyboard.press("Enter")
    page.wait_for_url(lambda url: url.startswith(portal.origin))

    # pick a context
    page.goto(f"{portal.origin}/contexts")
    page.get_by_role("heading", name="Where are you working?").wait_for()
    page.locator(".card").first.wait_for()
    keys.tab_to(lambda f: f["tag"] == "button" and f["text"].startswith(CONTEXT))
    page.keyboard.press("Enter")
    page.wait_for_url(f"{portal.origin}/ask")

    # ask: the agent and time chips and the route line are passed on the way; Enter sends
    portal.question_box().wait_for()
    keys.tab_to(lambda f: f["tag"] == "textarea")
    page.keyboard.type(QUESTION)
    page.keyboard.press("Enter")
    page.wait_for_url(lambda url: "/c/cnv_" in url)
    outcome = portal.wait_for_turn()
    assert outcome.answered, str(outcome)

    # read the receipt: to the selected Evidence tab, then the arrow keys
    keys.tab_to(lambda f: f["role"] == "tab")
    for _ in range(5):
        if (keys.focused() or {}).get("name") == "Receipt" or page.locator(".receipt").count():
            break
        page.keyboard.press("ArrowRight")
    receipt = page.locator(".receipt")
    receipt.wait_for()
    assert "evt_" in (receipt.text_content() or "")
    # The tab list says which tab is open.
    selected = page.get_by_role("tab", name="Receipt").last
    assert selected.get_attribute("aria-selected") == "true"

    # every control of the portal that took the focus: a visible focus and a name
    assert len(keys.seen) >= 5, keys.seen
    unnamed = [f for f in keys.seen if not f["name"]]
    invisible = [f for f in keys.seen if not f["visible"]]
    assert unnamed == [], f"controls without a name: {unnamed[:5]}"
    assert invisible == [], f"controls without a visible focus: {invisible[:5]}"
