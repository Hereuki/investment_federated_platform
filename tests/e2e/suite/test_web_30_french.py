"""WEB-30 (branch 56a, web.md 4.4): the portal in French, and Keycloak's sign-in page with it.

In a fresh browser: open the sign-in screen, choose FR, follow « Se connecter » to Keycloak's
page, which is in French (`<html lang="fr">`, the theme's button « Se connecter »), sign in, and
come back to a portal still in French. The choice is the only thing kept in localStorage.
"""

import re

from app.portal import KEYCLOAK_PATH

PERSON = "rob.risk"


def test_web_30_switch_to_french_then_sign_in(open_window, world):
    window = open_window("eu")
    portal, page = window.portal, window.portal.page
    person = world.person(PERSON)

    page.goto(f"{portal.origin}/signin")
    page.get_by_role("link", name="Sign in").wait_for()
    page.locator(".lang-switch").get_by_text("FR", exact=True).click()
    page.get_by_role("heading", name="Connexion").wait_for()
    assert page.evaluate("() => document.documentElement.lang") == "fr"
    assert page.evaluate("() => localStorage.getItem('ifp-lang')") == "fr"

    link = page.get_by_role("link", name="Se connecter")
    assert "lang=fr" in (link.get_attribute("href") or "")
    link.click()
    page.wait_for_url(re.compile(rf"^{re.escape(portal.signin_origin)}{re.escape(KEYCLOAK_PATH)}.*"))
    assert "ui_locales=fr" in page.url
    assert page.evaluate("() => document.documentElement.lang") == "fr"
    assert (page.locator("#kc-login").text_content() or "").strip() == "Se connecter"

    page.fill("#username", person.username)
    page.fill("#password", person.password)
    page.click("#kc-login")
    page.wait_for_url(re.compile(rf"^{re.escape(portal.origin)}/(contexts|ask|c/.*)?$"))
    page.get_by_text("Démonstration : toutes les données sont synthétiques").wait_for()
    page.get_by_role("link", name="Historique").first.wait_for()
    page.get_by_role("button", name="Se déconnecter").first.wait_for()
    assert page.evaluate("() => Object.keys(localStorage)") == ["ifp-lang"]
