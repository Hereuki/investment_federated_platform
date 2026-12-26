"""The level-2 cases of the schema-compiler test plan.

CMP-13 runs in compiler/l2/ (a throw-away Compose project with the platform's record database
image): `compiler/l2/run.ps1` or `compiler/l2/run.sh`. In this unit image there is no database,
so it is skipped here with that pointer.
"""

from __future__ import annotations

import os

import pytest

L2 = "L2 case: runs against a real record database in compiler/l2/ (run.sh or run.ps1), not in the unit image"


@pytest.mark.skipif(not os.environ.get("RECORD_DB_HOST"), reason=L2)
def test_cmp13_migrations_apply_twice_to_an_empty_record_database():
    """CMP-13 (fix C6): see compiler/l2/tests/test_record_db.py, which this case points at."""
    pytest.skip("the L2 runner runs compiler/l2/tests/ itself")


CYPHER_L2 = ("L2 case (branch 43): runs in compiler/l2/cypher/ (sh compiler/l2/cypher/run.sh, project ifp-t43-l2), "
             "compiler/l2/cypher/tests/test_cypher_l2.py, with a PostgreSQL and a Neo4j 5.26")


@pytest.mark.skip(reason=CYPHER_L2)
def test_cmp54_the_deny_expansion_on_a_fixture_build_schema():
    """CMP-54: the Risk fixture's defining relations expand ISS-GL-0042 to its instrument and every
    holding in that instrument, and nothing else. See compiler/l2/cypher/tests/test_cypher_l2.py."""


@pytest.mark.skip(reason=CYPHER_L2)
def test_cmp63_an_optional_match_neighbour_in_deny_comes_back_null():
    """CMP-63: see compiler/l2/cypher/tests/test_cypher_l2.py, which also runs EXPLAIN on Neo4j for every
    compiled team-Cypher text of the L1 conformance fixtures."""


CMP61 = ("L2 case, expected to fail until branch 42 and integration/phase-h: it loads the slice fixture build with "
         "the export plan into ifp/neo4j-slot (the supervisor's load sequence, branch 42) and runs the Cypher form of "
         "risk/factor_exposure_changes, which the Risk switch (branch 49) writes")


@pytest.mark.skip(reason=CMP61)
def test_cmp61_the_slice_build_on_a_neo4j_slot():
    """CMP-61: rows equal the SQL-computed expected answer; decimals come back as scaled integers."""
