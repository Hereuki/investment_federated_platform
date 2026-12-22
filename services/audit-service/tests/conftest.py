"""Fixtures. The same tests run in two forms (see harness.py):

    unit   in the "test" stage of the Dockerfile: the application in this process;
    l2     in compose.test.yaml (AUDIT_TEST_TARGET=l2): the real containers.

`h` gives the harness of the form that is running. `unit` and `l2` give one form and skip
the test in the other.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))

import harness  # noqa: E402

L2 = os.environ.get("AUDIT_TEST_TARGET") == "l2"

# Variables Python and pytest need themselves; everything else is removed before a unit test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


@pytest.fixture
def clean_env(monkeypatch):
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)


@pytest.fixture
def make_unit(tmp_path, monkeypatch, request):
    """UnitHarness(**settings): the application with other settings than the defaults."""
    if L2:
        pytest.skip("unit form only")
    request.getfixturevalue("clean_env")
    made = []

    def make(**settings):
        folder = tmp_path / f"h{len(made)}"
        folder.mkdir()
        made.append(harness.UnitHarness(folder, monkeypatch, **settings))
        return made[-1]

    yield make
    for one in made:
        one.close()


@pytest.fixture
def unit(make_unit):
    return make_unit()


@pytest.fixture
def l2():
    if not L2:
        pytest.skip("needs the containers of compose.test.yaml")
    one = harness.L2Harness()
    yield one
    one.close()


@pytest.fixture
def h(request):
    return request.getfixturevalue("l2" if L2 else "unit")
