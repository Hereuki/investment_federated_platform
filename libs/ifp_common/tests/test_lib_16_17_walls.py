"""Wall sets: test plan cases LIB-16 and LIB-17, and the registry of wall scopes."""

import copy
import itertools
import json
import random

import pytest

from conftest import policy_data
from ifp_common import walls as walls_module
from ifp_common.walls import UnknownWallScope, WallScope, WallScopes, visible, wall_set

A, B = "M-EU-001", "M-EU-002"


# ---------------------------------------------------------------- LIB-16


def test_lib_16_a_row_behind_no_wall_is_visible_in_the_empty_scope():
    assert visible([], []) is True


def test_lib_16_a_row_behind_a_is_visible_in_scope_a_b():
    assert visible([A], [A, B]) is True


def test_lib_16_a_row_behind_a_and_b_is_hidden_in_scope_a():
    """The case an overlap test gets wrong: one shared wall is not enough."""
    assert visible([A, B], [A]) is False


def test_lib_16_a_row_behind_a_is_hidden_in_the_empty_scope():
    assert visible([A], []) is False


def test_lib_16_the_same_four_cases_through_a_named_scope(scopes):
    assert scopes.sees("eu-public", []) is True
    assert scopes.sees("eu-m001", [A]) is True and scopes.sees("eu-m001", []) is True
    assert scopes.sees("eu-m001", [A, B]) is False
    assert scopes.sees("eu-public", [A]) is False
    assert scopes.sees("eu-m001", [B]) is False


# ---------------------------------------------------------------- LIB-17


UNIVERSE = ["M-EU-001", "M-EU-002", "RL-EU-01", "M-US-001", "RL-US-01"]


def test_lib_17_the_wall_function_agrees_with_set_inclusion_for_every_pair_of_sets():
    """Every subset of five walls against every subset: 32 x 32 = 1024 pairs, all of them."""
    subsets = [frozenset(combo) for size in range(len(UNIVERSE) + 1)
               for combo in itertools.combinations(UNIVERSE, size)]
    assert len(subsets) == 32
    checked = 0
    for row in subsets:
        for scope in subsets:
            expected = row.issubset(scope)
            assert visible(row, scope) is expected
            assert visible(sorted(row), sorted(scope)) is expected  # lists, as they come from JSON
            assert visible(tuple(row), set(scope)) is expected
            assert visible(row, scope, all_walls=True) is True
            checked += 1
    assert checked == 1024


def test_lib_17_the_wall_function_agrees_with_set_inclusion_on_random_sets():
    """Seeded, so a failure can be repeated: 5000 pairs of random sets with random order and
    repeated entries, from a pool of 40 wall ids."""
    rng = random.Random(20261221)
    pool = [f"M-EU-{n:03d}" for n in range(1, 31)] + [f"RL-EU-{n:02d}" for n in range(1, 11)]
    for _ in range(5000):
        scope = rng.sample(pool, rng.randint(0, 12))
        if rng.random() < 0.5:
            row = rng.sample(scope, rng.randint(0, len(scope)))  # often inside the scope
            if rng.random() < 0.3:
                row.append(rng.choice(pool))  # sometimes one wall more
        else:
            row = rng.sample(pool, rng.randint(0, 6))
        row_list = row + rng.sample(row, rng.randint(0, len(row)))  # repeats do not matter
        rng.shuffle(row_list)
        assert visible(row_list, scope) is set(row).issubset(set(scope)), (row_list, scope)


def test_lib_17_a_scope_object_agrees_with_set_inclusion(scopes):
    eu_walls = sorted(scopes.walls_of_cell("eu"))
    rows = [list(combo) for size in range(len(eu_walls) + 1) for combo in itertools.combinations(eu_walls, size)]
    for scope_id in scopes.ids():
        scope = scopes.get(scope_id)
        for row in rows:
            expected = True if scope.all_walls else set(row) <= set(scope.walls)
            assert scope.sees(row) is expected and scopes.sees(scope_id, row) is expected


# ---------------------------------------------------------------- fail closed


def test_a_row_whose_walls_are_unknown_is_never_visible():
    assert visible(None, [A, B]) is False
    assert visible(None, [], all_walls=True) is False


@pytest.mark.parametrize("row,scope", [("M-EU-001", [A]), ([A], "M-EU-001"), (b"M-EU-001", [A]), ([A], None),
                                       ([5], [A]), ([""], [A]), ([None], [A]), ({A: True}, [A]), ([A], [A, 7])])
def test_something_that_is_not_a_set_of_wall_ids_is_refused(row, scope):
    """A text read as a set would be its letters; "M-EU-001" would then be visible in a
    scope that happens to hold those letters. Refused instead."""
    with pytest.raises(TypeError):
        visible(row, scope)


def test_all_walls_must_be_a_real_true():
    for not_a_bool in (1, "true", "false", None, [A]):
        with pytest.raises(TypeError):
            visible([A], [], all_walls=not_a_bool)


def test_wall_ids_are_compared_exactly():
    assert visible(["M-EU-001"], ["m-eu-001"]) is False
    assert visible(["M-EU-001"], ["M-EU-001 "]) is False
    assert visible(["M-EU-001"], ["M-EU-0010"]) is False


def test_wall_set():
    assert wall_set([B, A, A]) == frozenset({A, B})
    assert wall_set(()) == frozenset()
    for bad in (None, "M-EU-001", {A: 1}, [1], [""]):
        with pytest.raises(TypeError):
            wall_set(bad)


# ---------------------------------------------------------------- the registry of wall scopes


def test_a_scope_name_gives_its_set_of_walls(scopes):
    assert scopes.ids() == ["eu-all", "eu-m001", "eu-m002", "eu-public", "eu-rl01",
                            "us-all", "us-m001", "us-m002", "us-public", "us-rl01"]
    assert scopes.walls_of("eu-public") == frozenset()
    assert scopes.walls_of("eu-m001") == {"M-EU-001"}
    assert scopes.walls_of("us-rl01") == {"RL-US-01"}
    scope = scopes.get("eu-m002")
    assert isinstance(scope, WallScope)
    assert (scope.id, scope.slug, scope.cell, scope.region, scope.all_walls) == ("eu-m002", "m002", "eu", "EU", False)
    assert scope.token_walls() == ["M-EU-002"]


def test_the_all_scope_holds_every_wall_of_its_cell_and_of_no_other(scopes):
    eu = scopes.get("eu-all")
    assert eu.all_walls is True
    assert eu.walls == {"M-EU-001", "M-EU-002", "RL-EU-01"} == scopes.walls_of_cell("eu")
    assert scopes.walls_of("us-all") == {"M-US-001", "M-US-002", "RL-US-01"}
    assert eu.walls.isdisjoint(scopes.walls_of("us-all"))
    assert eu.sees(["M-EU-001", "M-EU-002", "RL-EU-01"]) and eu.sees([])
    assert eu.token_walls() == []  # tokens.md, 3.2, rule 5
    # every other scope of the cell is contained in the all scope
    for scope_id in scopes.ids():
        if scope_id.startswith("eu-"):
            assert scopes.walls_of(scope_id) <= eu.walls
    with pytest.raises(ValueError):
        scopes.walls_of_cell("global")


@pytest.mark.parametrize("name", ["eu-m003", "m001", "EU-M001", "eu-m001 ", "", None, 5, "eu-m001,eu-m002",
                                  ["eu-m001"]])
def test_an_unknown_scope_name_is_an_error_not_an_empty_set(scopes, name):
    with pytest.raises(UnknownWallScope):
        scopes.walls_of(name)
    with pytest.raises(UnknownWallScope):
        scopes.sees(name, [])


def test_policy_data_is_read_with_or_without_its_top_key_and_from_a_file(tmp_path, monkeypatch):
    data = policy_data()
    assert WallScopes.from_policy_data(data).ids() == WallScopes.from_policy_data(data["ifp"]).ids()
    path = tmp_path / "data.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert WallScopes.load(str(path)).walls_of("eu-m001") == {"M-EU-001"}
    monkeypatch.setattr(walls_module, "DEFAULT_POLICY_DATA", str(path))
    assert WallScopes.load().walls_of("us-m002") == {"M-US-002"}
    empty = WallScopes.from_policy_data({"ifp": {"wall_scopes": {}, "walls": {}}})
    assert empty.ids() == [] and empty.walls_of_cell("eu") == frozenset()


def change(path: list, value) -> dict:
    data = copy.deepcopy(policy_data())
    target = data["ifp"]
    for key in path[:-1]:
        target = target[key]
    if value is ...:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return data


@pytest.mark.parametrize("data", [
    None, [], {"ifp": {"wall_scopes": [], "walls": {}}},
    change(["wall_scopes", "eu-m001", "cell"], "us"),  # the id says eu
    change(["wall_scopes", "eu-m001", "slug"], "m002"),
    change(["wall_scopes", "eu-m001", "region"], "US"),
    change(["wall_scopes", "eu-m001", "walls"], ["M-US-001"]),  # a wall of the other cell
    change(["wall_scopes", "eu-m001", "walls"], ["M-EU-999"]),  # a wall nobody registered
    change(["wall_scopes", "eu-m001", "walls"], "M-EU-001"),
    change(["wall_scopes", "eu-m001", "walls"], ...),
    change(["wall_scopes", "eu-m001", "all_walls"], True),  # only <cell>-all sees everything
    change(["wall_scopes", "eu-all", "all_walls"], False),
    change(["wall_scopes", "eu-all", "walls"], ["M-EU-001"]),  # "all" that lists less than all
    change(["wall_scopes", "eu-m001"], "M-EU-001"),
    change(["walls", "M-EU-001", "cell"], "global"),
    change(["walls", "M-EU-001"], "mandate"),
])
def test_policy_data_that_contradicts_itself_is_refused(data):
    with pytest.raises((ValueError, TypeError)):
        WallScopes.from_policy_data(data)
