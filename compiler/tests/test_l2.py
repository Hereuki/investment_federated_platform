"""The level-2 cases of the schema-compiler test plan.

CMP-13 runs in compiler/l2/ (a throw-away Compose project with the platform's record database
image): `compiler/l2/run.ps1` or `compiler/l2/run.sh`. In this unit image there is no database,
so it is skipped here with that pointer.

CMP-16 needs the real Ontop image with its supervisor: it runs in the L2 project of that image
(deploy/images/ontop/compose.test.yaml, `sh deploy/images/ontop/l2/run.sh`), in
deploy/images/ontop/l2/tests/test_cmp16.py, so it is skipped here with that pointer, as CMP-13 is.
CMP-17 is in the acceptance of branch 31 and is marked expected to fail until then.
"""

from __future__ import annotations

import os

import pytest

L2 = "L2 case: runs against a real record database in compiler/l2/ (run.sh or run.ps1), not in the unit image"


@pytest.mark.skipif(not os.environ.get("RECORD_DB_HOST"), reason=L2)
def test_cmp13_migrations_apply_twice_to_an_empty_record_database():
    """CMP-13 (fix C6): see compiler/l2/tests/test_record_db.py, which this case points at."""
    pytest.skip("the L2 runner runs compiler/l2/tests/ itself")


CMP16 = ("L2 case: runs in the Ontop image's L2 project (deploy/images/ontop/l2/run.sh), "
         "deploy/images/ontop/l2/tests/test_cmp16.py; the compiler's unit image has no Java")


@pytest.mark.skip(reason=CMP16)
def test_cmp16_a_generated_mapping_loads_in_ontop_and_answers_the_templates():
    """CMP-16 (decision D3): load ontop/<contract>/mapping.obda into ifp/ontop against a fixture build
    schema; Ontop starts and answers the contract's templates; no lens is needed for build tables.
    See deploy/images/ontop/l2/tests/test_cmp16.py, which this case points at."""


@pytest.mark.xfail(reason="expected to fail until branch 31 (feat/steward-route-and-oversight), on the Ontop image "
                          "of branch 14", strict=True)
def test_cmp17_steward_lenses_load_in_ontop_and_their_keys_hold():
    """CMP-17 (drawing 04): Ontop starts with ontop/steward/mapping.obda and lenses.json over the stw
    views; every key a lens declares holds in the data."""
    import shutil

    assert shutil.which("java"), "needs ontop-steward with the Ontop image"
