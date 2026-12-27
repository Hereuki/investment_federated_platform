"""The login theme "ifp" of ifp/keycloak (branch 38), level L1.

Runs in the image's test stage (docker build -f deploy/images/keycloak/Dockerfile --target test .),
from /work, where the stage has put: the theme's sources (deploy/images/keycloak/theme), the theme
as the image holds it (built-theme/ifp), Keycloak's own theme jar (kc-themes.jar, for the parent
keycloak.v2) and portal/web/package.json (the font pin).

T1  the realm uses the theme, and the theme extends Keycloak's keycloak.v2
T2  template.ftl is keycloak.v2's template of this Keycloak version, except the marked header block
T3  the form keeps what the sign-in tests drive: kc-form-login, username, password, kc-login
T4  the wording: the demo password hint, "Sign in", the product and the cell badges
T5  nothing is fetched from another address: no http(s) address, no @import, every url() a file of
    the theme that the image holds
T6  the font: Inter, the same version as portal/web, four weights, with its licence
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

ROOT = Path(".")
SOURCE = ROOT / "deploy/images/keycloak/theme/ifp/login"
BUILT = ROOT / "built-theme/ifp/login"
JAR = ROOT / "kc-themes.jar"
PARENT = "theme/keycloak.v2/login/"
BEGIN = "      <#-- ifp (begin)"
END = "      <#-- ifp (end) -->\n"


def parent_file(name: str) -> str:
    with zipfile.ZipFile(JAR) as jar:
        return jar.read(PARENT + name).decode("utf-8")


def properties(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def test_t1_the_realm_uses_the_theme_and_the_theme_extends_keycloak_v2():
    realm = json.loads((ROOT / "deploy/keycloak/realm-ifp.json").read_text(encoding="utf-8"))
    assert realm["loginTheme"] == "ifp"
    props = properties((SOURCE / "theme.properties").read_text(encoding="utf-8"))
    assert props["parent"] == "keycloak.v2"
    assert props["import"] == "common/keycloak"
    parent = properties(parent_file("theme.properties"))
    # the parent's style sheets first, then ours; the common ones unchanged
    assert props["styles"].split() == parent["styles"].split() + ["css/ifp.css"]
    assert props["stylesCommon"] == parent["stylesCommon"]
    assert props["darkMode"] == "false"


def test_t2_the_template_is_keycloak_v2s_except_the_marked_header():
    ours = (SOURCE / "template.ftl").read_text(encoding="utf-8")
    theirs = parent_file("template.ftl")
    start = ours.index(BEGIN)
    stop = ours.index(END) + len(END)
    block = ours[start:stop]
    without = ours[:start] + ours[stop:]
    original_header = (
        '      <div id="kc-header-wrapper"\n'
        "              class=\"pf-v5-c-brand\">${kcSanitize(msg(\"loginTitleHtml\",(realm.displayNameHtml!'')))?no_esc}</div>\n"
    )
    assert theirs.count(original_header) == 1, "keycloak.v2's header changed: compare template.ftl again"
    assert without == theirs.replace(original_header, "")
    assert 'id="kc-header-wrapper"' in block
    assert 'client.clientId?ends_with("-eu")' in block and 'client.clientId?ends_with("-us")' in block


def test_t3_the_form_keeps_what_the_sign_in_tests_drive():
    # login.ftl and its macros are keycloak.v2's own: the theme does not replace them
    assert not (SOURCE / "login.ftl").exists()
    assert not (SOURCE / "field.ftl").exists()
    assert not (SOURCE / "buttons.ftl").exists()
    login = parent_file("login.ftl")
    assert 'id="kc-form-login"' in login
    assert '@field.input name="username"' in login and '@field.password name="password"' in login
    assert 'id="kc-login"' in parent_file("buttons.ftl")
    # the footer is the one the template imports, with the hint
    footer = (SOURCE / "footer.ftl").read_text(encoding="utf-8")
    assert "<#macro content>" in footer and 'msg("ifpDemoHint")' in footer


def test_t4_the_wording():
    messages = properties((SOURCE / "messages/messages_en.properties").read_text(encoding="utf-8"))
    assert messages["ifpDemoHint"] == (
        "Demonstration users are listed in the welcome text. Each password is demo- followed by the username."
    )
    assert messages["doLogIn"] == "Sign in"
    assert messages["ifpProduct"] == "Investment federated platform"
    assert (messages["ifpCellEu"], messages["ifpCellUs"]) == ("EU cell", "US cell")
    # the page title stays Keycloak's own: "Sign in to your account"
    assert "loginAccountTitle" not in messages


def test_t4b_the_french_wording():
    """Branch 56a: every word of the theme also in French; the rest is Keycloak's own French."""
    english = properties((SOURCE / "messages/messages_en.properties").read_text(encoding="utf-8"))
    french = properties((SOURCE / "messages/messages_fr.properties").read_text(encoding="utf-8"))
    assert set(french) == set(english)
    assert french["doLogIn"] == "Se connecter"
    assert french["ifpProduct"] == "Plateforme d'investissement fédérée"
    assert (french["ifpCellEu"], french["ifpCellUs"]) == ("cellule EU", "cellule US")
    assert french["ifpDemoHint"].endswith("demo- suivi du nom d'utilisateur.")
    assert all(french[key] != english[key] for key in english)


def our_files() -> list[Path]:
    return [p for p in SOURCE.rglob("*") if p.is_file()]


def test_t5_nothing_is_fetched_from_another_address():
    address = re.compile(r"(?:https?:)?//[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    for path in our_files():
        text = path.read_text(encoding="utf-8")
        if path.name == "template.ftl":
            # keycloak.v2's own part is compared in T2; only our block is ours
            text = text[text.index(BEGIN) : text.index(END)]
        if path.suffix == ".svg":
            text = text.replace('xmlns="http://www.w3.org/2000/svg"', "")
        assert not address.search(text), f"{path} names another address: {address.search(text).group(0)}"
        assert "@import" not in text, f"{path} imports a style sheet"
    css = (SOURCE / "resources/css/ifp.css").read_text(encoding="utf-8")
    urls = re.findall(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", css)
    assert urls, "the style sheet uses its fonts and images"
    for url in urls:
        assert url.startswith("../"), url
        target = BUILT / "resources/css" / url
        assert target.resolve().is_file(), f"{url} is not in the image"


def test_t6_the_font_is_inter_of_portal_web_with_its_licence():
    ours = json.loads((ROOT / "deploy/images/keycloak/theme/fonts/package.json").read_text(encoding="utf-8"))
    portal = json.loads((ROOT / "portal/web/package.json").read_text(encoding="utf-8"))
    assert ours["dependencies"]["@fontsource/inter"] == portal["dependencies"]["@fontsource/inter"]
    lock = json.loads((ROOT / "deploy/images/keycloak/theme/fonts/package-lock.json").read_text(encoding="utf-8"))
    entry = lock["packages"]["node_modules/@fontsource/inter"]
    assert entry["version"] == ours["dependencies"]["@fontsource/inter"] and entry["license"] == "OFL-1.1"
    fonts = BUILT / "resources/fonts"
    for weight in (400, 500, 600, 700):
        data = (fonts / f"inter-latin-{weight}-normal.woff2").read_bytes()
        assert data[:4] == b"wOF2", weight
    assert "SIL OPEN FONT LICENSE" in (fonts / "OFL.txt").read_text(encoding="utf-8").upper()
