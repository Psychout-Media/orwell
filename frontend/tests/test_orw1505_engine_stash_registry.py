"""ORW-1505: every module-level dict and set in src/orwell_engine.py is registered with the per-test reset in tests/conftest.py, so no
process-global state (most of it keyed by user) carries from one test into the next. A new one added to the module without registering it fails
here; a registered name the module no longer has fails too, so the list stays exact."""
import ast
import os

from conftest import ENGINE_COUNTERS, ENGINE_STASHES, _reset_engine_stashes

FE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(FE, "src", "orwell_engine.py")
_FACTORIES = {"dict", "set", "defaultdict", "OrderedDict", "Counter"}


def _module_containers() -> set:
    """Names bound at module level to a dict / set literal or a dict / set factory call."""
    out = set()
    for n in ast.parse(open(ENGINE, encoding="utf-8").read()).body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            name, val = n.targets[0].id, n.value
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
            name, val = n.target.id, n.value
        else:
            continue
        fn = val.func if isinstance(val, ast.Call) else None
        fname = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
        if isinstance(val, (ast.Dict, ast.Set, ast.DictComp, ast.SetComp)) or fname in _FACTORIES:
            out.add(name)
    return out


def test_every_module_level_dict_and_set_is_registered_for_the_per_test_reset():
    found = _module_containers()
    registered = set(ENGINE_STASHES) | set(ENGINE_COUNTERS)
    assert not found - registered, f"unregistered orwell_engine state (add it to ENGINE_STASHES or ENGINE_COUNTERS in tests/conftest.py): {sorted(found - registered)}"
    assert not registered - found, f"registered names orwell_engine no longer defines (remove them): {sorted(registered - found)}"
    assert len(ENGINE_STASHES) == len(set(ENGINE_STASHES))


def test_the_reset_empties_every_stash_and_restarts_every_counter():
    from src import orwell_engine as oe
    for name in ENGINE_STASHES:
        stash = getattr(oe, name)
        if isinstance(stash, set):
            stash.add("u")
        else:
            stash["u"] = False
    for name in ENGINE_COUNTERS:
        getattr(oe, name)["n"] = 7
    _reset_engine_stashes()
    assert all(len(getattr(oe, name)) == 0 for name in ENGINE_STASHES)
    assert all(getattr(oe, name) == start for name, start in ENGINE_COUNTERS.items())


def test_a_stash_left_by_one_test_is_gone_in_the_next_part_one():
    from src import orwell_engine as oe
    oe._DEAL_PITCH["u"] = False
    oe._ENTRANCE_VOICED["u"] = True
    oe._ZONE_AWARE_NEXT.add("u")


def test_a_stash_left_by_one_test_is_gone_in_the_next_part_two():
    from src import orwell_engine as oe
    assert "u" not in oe._DEAL_PITCH and "u" not in oe._ENTRANCE_VOICED and "u" not in oe._ZONE_AWARE_NEXT
