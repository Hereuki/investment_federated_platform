"""Shared set-up of the semantics checker.

pytest puts this folder on the import path, so test modules can write
"import semlib".
"""

import pytest

import semlib


@pytest.fixture(scope="session")
def denylist():
    return semlib.load_denylist()
