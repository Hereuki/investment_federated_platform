"""The browser suite's fixtures: one Chromium for the whole run, one fresh browser context (cookies,
storage) per person and case, the demo world, the settings.

The job shares the network namespace of edge, so http://localhost:8080 (EU portal), :8081 (US
portal) and :8082 (sign-in pages) are the front door exactly as a person's browser on the host
sees it: the sign-in redirects name http://localhost:8082 and simply work.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import sync_playwright

from app import demo_world
from app.config import load_settings
from app.windows import Window, new_window


def pytest_configure(config):
    config.addinivalue_line("markers", "web(*cases): the cases of docs/test-plans/web-app.md this test proves")
    config.addinivalue_line(
        "markers",
        "gate: uses up a person's daily quota; runs only with E2E_GATE=true (the merge gate)",
    )


def pytest_collection_modifyitems(config, items):
    if load_settings().e2e_gate:
        return
    skip = pytest.mark.skip(reason="gate only (E2E_GATE=true): uses one of the person's 3 builds on request a day")
    for item in items:
        if item.get_closest_marker("gate"):
            item.add_marker(skip)


@pytest.fixture(scope="session")
def settings():
    return load_settings()


@pytest.fixture(scope="session")
def world():
    return demo_world.load()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as playwright:
        # /dev/shm of a container is small (64 MiB); Chromium uses /tmp instead.
        chromium = playwright.chromium.launch(args=["--disable-dev-shm-usage"])
        yield chromium
        chromium.close()


@pytest.fixture
def open_window(browser, settings):
    """open_window(cell) -> Window: a fresh browser (no cookies) with one tab on that cell's portal."""
    opened: list[Window] = []

    def make(cell: str = "eu") -> Window:
        window = new_window(browser, settings, cell)
        opened.append(window)
        return window

    yield make
    for window in opened:
        window.context.close()


@pytest.fixture
def signed_in(open_window, world):
    """signed_in(username, cell) -> Window: that person signed in on that cell's portal."""

    def make(username: str, cell: str = "eu") -> Window:
        window = open_window(cell)
        window.portal.sign_in(world.person(username))
        return window

    return make
