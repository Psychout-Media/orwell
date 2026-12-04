"""ORW-1470 - the ratchet: the casting handlers that mean "kept a substitute and nothing will try again" may only shrink.

Kevin, 2026-12-04: "If something fails it doesn't fail and avoid. It must fail and retry." Before ORW-1470 a casting stage recorded a failure with
``record_soft_failure(..., corrected="<handler>")`` and the word "auto-corrected" read the same for a step tried again and one that gave up. This test
reads every ``corrected=`` handler name in the casting files (an AST scan, so a handler added with any wrapper is seen) and compares it to the list
below, which is what the code did on 2026-12-04 (main d9d29ec21 plus the ORW-1470 conversions).

  - A handler name that is not on the list FAILS: a new "kept a substitute" handler is not allowed. Retry the step through ``src/orwell_retry_policy.py``
    (``run_with_retry``, or ``defer_now`` / ``enqueue`` for a substitute with a retry pending) and record it with ``outcome=``; a call that passes
    ``outcome=`` states how it ended and is not counted here.
  - A count that has GROWN fails for the same reason; a count that has FALLEN also fails, so that the list is lowered in the same change
    (ratchet: it can only shrink). Delete the entry when the last site is converted.

Every entry is owned by a card (ORW-1477 to ORW-1486 hold the class IDs). Never raise a number to make this pass.
"""
import ast
import collections
import glob
import os

FE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAST_GLOBS = ("src/orwell_cast_*.py", "src/orwell_portrait*.py", "src/orwell_photo_brief.py", "src/orwell_prewarm.py", "src/orwell_season_checklist.py")

# Handler names that DO retry (a later attempt beyond one try); not part of the baseline. billing-breaker: the provider is re-probed hourly.
RETRY_HANDLERS = frozenset({"strict-retry", "doubled-cap-retry", "billing-breaker"})

# handler name (or "dynamic:<file>" when the name is a variable) -> number of call sites that keep a substitute with no later retry. May only shrink.
BASELINE = {
    "accepted-backfill-later": 1,                              # cast-gate: non-blocking codes other than look-missing (ORW-1479)
    "committed-roster-identity": 1,                            # authoring (ORW-1481)
    "committed-roster-vocation": 1,                            # authoring (ORW-1481)
    "dealt-closed-facet": 1,                                   # authoring (ORW-1481)
    "deterministic-check": 1,                                  # believability judge and rewrite (ORW-1479; both calls now retried inline first)
    "dynamic:src/orwell_portraits.py": 1,                      # _note_generation_failure's `corrected` argument (ORW-1485)
    "engine-version-stands": 1,                                # season checklist, after 4 persisted attempts (ORW-1486)
    "image-budget-precheck": 1,                                # portraits (ORW-1485)
    # engine-deal-stands (ORW-1471, on main): a SUBSTITUTE with no later retry. run_identity already tries the model call 3 times with growing waits inside a wall-clock
    # window (_IDENTITY_MAX_ATTEMPTS), which is a real inline retry; but when all three fail, or the write-back is refused, the engine's seeded deal stands and nothing
    # asks again (no retry list item, no later pass; mark_applied is simply never set). It is recorded loudly, so it is not silent, but it keeps a substitute and ends.
    # Follow-up: ORW-1477 moves it onto run_with_retry/defer_now ("identity-card" handler) and removes this entry.
    "engine-deal-stands": 1,                                   # identity (ORW-1477)
    "kept-best-photo": 1,                                      # portraits: photo still failing after its one re-shoot (ORW-1456)
    "kept-existing-photos": 1,                                 # portraits: season budget (ORW-1485)
    "kept-marked-unverified": 1,                               # portraits: photo check gave no verdict (ORW-1456)
    "left-for-backfill": 1,                                    # authoring (ORW-1483)
    "left-unauthored": 2,                                      # authoring (ORW-1481); the gate's own left-unauthored now carries an outcome and a retry-list item
    "photo-kept-unchecked": 1,                                 # portrait check timeout / exception (ORW-1456)
    "placeholder-floor": 4,                                    # portraits whole-run crashes (ORW-1485)
    "placeholder-fallback": 1,                                 # portraits: the default `corrected` of the generation-failure recorder (ORW-1485)
    "portrait-shown-beat-pending|portrait-shown-beat-skipped": 1,  # portraits shown-beat (ORW-1485)
    "seeded-brief": 1,                                         # authoring look fallback (ORW-1389, ORW-1457, ORW-1469)
    "seeded-identity-floor": 1,                                # identity (ORW-1477, ORW-1471)
    "seeded-voice-dial": 1,                                    # authoring (ORW-1481)
}


def _names(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    return sorted({x.value for x in ast.walk(node) if isinstance(x, ast.Constant) and isinstance(x.value, str)})


def scan(paths):
    """{handler key: [(path, line), ...]} for every call that passes `corrected=` without `outcome=`, and every `corrected` parameter default."""
    found = collections.defaultdict(list)
    for path in paths:
        rel = os.path.relpath(path, FE).replace(os.sep, "/")
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                kw = {k.arg: k.value for k in node.keywords if k.arg}
                if "corrected" in kw and "outcome" not in kw:
                    names = _names(kw["corrected"])
                    found["|".join(names) if names else "dynamic:" + rel].append((rel, node.lineno))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = node.args.args + node.args.kwonlyargs
                defaults = [None] * (len(node.args.args) - len(node.args.defaults)) + list(node.args.defaults) + list(node.args.kw_defaults)
                for a, d in zip(args, defaults):
                    if a.arg == "corrected" and isinstance(d, ast.Constant) and isinstance(d.value, str):
                        found[d.value].append((rel, node.lineno))
    return {k: v for k, v in found.items() if k not in RETRY_HANDLERS}


def cast_files():
    out = set()
    for g in CAST_GLOBS:
        out.update(glob.glob(os.path.join(FE, g)))
    return sorted(out)


def test_no_new_substitute_handler_and_the_baseline_only_shrinks():
    found = scan(cast_files())
    problems = []
    for key, sites in sorted(found.items()):
        # a `corrected` parameter default is the same handler as the literal it names; the wrapper's own literal is counted once
        if key not in BASELINE:
            problems.append(f"NEW handler {key!r} at {sites[:3]}: a casting step must retry (src/orwell_retry_policy.run_with_retry / defer_now) and record with outcome=, "
                            f"not keep a substitute with no later retry")
        elif len(sites) > BASELINE[key]:
            problems.append(f"handler {key!r} has {len(sites)} sites, the baseline allows {BASELINE[key]}: {sites}")
    for key, n in sorted(BASELINE.items()):
        have = len(found.get(key, []))
        if have < n:
            problems.append(f"baseline {key!r} says {n} but the code has {have}: lower or delete the entry (the ratchet only shrinks)")
    assert not problems, "\n".join(problems)


def test_the_baseline_names_no_retry_handler():
    assert not (set(BASELINE) & RETRY_HANDLERS)


def test_the_scan_catches_a_new_handler_and_ignores_one_that_states_its_outcome(tmp_path, monkeypatch):
    f = tmp_path / "orwell_cast_x.py"
    f.write_text(
        "def a(log_rings):\n"
        "    log_rings.record_soft_failure('cast-x:one', 'boom', corrected='brand-new-floor', user=None)\n"
        "    log_rings.record_soft_failure('cast-x:two', 'boom', corrected='fine', outcome='substitute-in-place-retry-pending', item='n1')\n"
        "    log_rings.record_soft_failure('cast-x:three', 'boom', corrected=('a-handler' if 1 else 'b-handler'))\n"
        "    log_rings.record_soft_failure('cast-x:four', 'boom', corrected=name)\n"
        "def b(corrected='default-handler'):\n"
        "    pass\n")
    monkeypatch.setattr(os.path, "relpath", lambda p, start=None: "src/" + os.path.basename(p))
    found = scan([str(f)])
    assert set(found) == {"brand-new-floor", "a-handler|b-handler", "dynamic:src/orwell_cast_x.py", "default-handler"}  # `fine` states its outcome: not counted
    assert found["brand-new-floor"] == [("src/orwell_cast_x.py", 2)]


def test_a_retry_handler_is_not_a_baseline_entry(tmp_path, monkeypatch):
    f = tmp_path / "orwell_cast_y.py"
    f.write_text("def a(log_rings):\n    log_rings.record_soft_failure('c', 'x', corrected='strict-retry')\n")
    monkeypatch.setattr(os.path, "relpath", lambda p, start=None: "src/" + os.path.basename(p))
    assert scan([str(f)]) == {}
