"""ORW-1573 slice 3 - through the REAL loop: real engine (dist/main.js) + real FE chat route + a fake narrator that runs ahead WHILE THE ENTRANCES STILL RUN. Before production calls the champagne circle,
one reply voices a toast for every houseguest who has walked in. Those toasts were shown, so none of those houseguests may be released again once the circle opens (each toasts once); the houseguests
who walk in afterwards still get their own toast, and the player's own slot still comes. The narrator and the reading of the shown reply are stubs; nothing is hand-set. Roles only. Needs the built engine
bundle (skips cleanly without it)."""
from __future__ import annotations

import pytest

from test_a40_due_ceremony_real_loop import _fresh
from test_m0_3_midgen_join import STUB, _fresh_stub_script, _set_hold, _set_one_check, _stack  # noqa: F401  (the shared real-stack fixtures: the stack, the empty scripted queues, the hold and the one check)
from test_orw1623_one_check_rewrite_real_loop import OPENER
from test_p0h_day1_clock_e2e import _engine, _send, _session

pytestmark = pytest.mark.browser


_LAST_REWRITTEN: list = []  # the houseguest the scripted rewrite leaves out of the hold-on reply


def _entrance(stack):
    return (_engine(stack, "premiereIntros") or {}).get("entrance") or {}


def _released(ent):
    """The houseguests in the latest release (never the host or the player)."""
    return [x["name"] for x in ent.get("speakers") or [] if not x.get("host") and not x.get("isPlayer")]


def _line(name):
    return f"Cheers from {name} to the whole house"


def _reader(prompt):
    people, passage = prompt.split("\n\nPassage:\n", 1)
    return [{"name": n, "words": _line(n)} for n in people.removeprefix("People: ").split("; ") if _line(n) in passage]


def _tick(stack, k):
    """Production's own per-message tick, as the web tier sends it (ORW-1524: arrivals come on game minutes)."""
    _engine(stack, "noteMessage", {"messageId": f"o1573c-tick-{k}"})
    _engine(stack, "advanceGame")


def test_toasts_shown_during_the_entrances_are_never_released_again_at_the_circle(_stack, monkeypatch):  # noqa: F811
    """Hold off: the reply streams as written, so the toasts it ran ahead with are shown. On main each of them was released again once the circle opened."""
    monkeypatch.setattr(STUB, "toast_reader", _reader)
    _set_hold(_stack, False)
    try:
        shown, released, everyone, _inside = _run(_stack, "off")
    finally:
        _set_hold(_stack, True)
    assert len(shown) >= 3, f"the running-ahead reply must have been shown: {len(shown)}"


def test_with_the_hold_on_a_toast_the_player_never_saw_costs_no_houseguest_their_own_toast(_stack, monkeypatch):  # noqa: F811
    """Hold on (the default): what the player is shown is the checked reply. A houseguest whose toast it does not carry is still released for their own toast at the circle."""
    monkeypatch.setattr(STUB, "toast_reader", _reader)
    shown, released, everyone, inside = _run(_stack, "on")
    removed = set(inside) - set(shown)
    assert removed, "the check must have taken at least one scripted toast out of the delivered reply, or this guard proves nothing"
    assert _LAST_REWRITTEN and _LAST_REWRITTEN[-1] in removed, f"the scripted rewrite took the last toast out of the delivered reply: {sorted(removed)}"
    assert removed <= released, f"a houseguest whose toast the check took out lost their own toast: {sorted(removed - released)}"
    missing = set(everyone) - set(shown) - released
    assert not missing, f"a houseguest the player never saw toast lost their own toast: {sorted(missing)}"


def _run(_stack, tag):  # noqa: F811
    _fresh(_stack, seed=41)
    sid = _session(_stack, f"orw1573c-{tag}")
    _send(_stack, sid, "Hello house.", f"o1573c-{tag}-first")
    k = 0
    while True:  # the player is inside and a handful have walked in, but the circle is not called yet
        ent = _entrance(_stack)
        if ent.get("stage") == "entrances" and ent.get("playerInside") and len(ent.get("arrivedNames") or []) >= 5:
            break
        assert ent.get("stage") == "entrances" and k < 300, f"never reached a half-full house in the entrances: {ent.get('stage')}"
        _tick(_stack, f"{tag}-{k}")
        k += 1
    inside = list(ent["arrivedNames"])
    if tag == "on":  # ORW-1625: the hold-on case is scripted, not left to chance. The earlier guards (the presence wall) cut a toast for a houseguest the room does not hold, and a cut sends the narrator
        # round again BEFORE the one check reads the reply; so the draft names only the people the room holds, speaks for the player (a go-live rule), and the scripted REWRITE leaves the last toast out.
        here = {x.get("name") for x in ((_engine(_stack, "whereabouts") or {}).get("present") or [])}
        named = [name for name in inside if name in here]
        assert len(named) >= 3, f"the room holds the houseguests the toasts name: {named}"
        toasts = [f'@[{name}] - "{_line(name)}."\n\n' for name in named]
        _LAST_REWRITTEN[:] = [named[-1]]
        STUB.script.append({"deltas": [f"{OPENER}\n\nThe {tag} night goes on.\n\n"] + toasts, "delay": 0})
        STUB.rewrite_script.append(f"The {tag} night goes on.\n\n" + "".join(toasts[:-1]))
        _set_one_check(_stack, True)
    else:
        STUB.script.append({"deltas": [f"The {tag} night goes on.\n\n"] + [f'@[{name}] - "{_line(name)}."\n\n' for name in inside], "delay": 0})  # distinct per run: the reading's per-game dedupe (`_LAST`) is never fed the same reply twice
    try:
        body = _send(_stack, sid, "What a crowd.", f"o1573c-{tag}-ahead")
    finally:
        if tag == "on":
            _set_one_check(_stack, False)
    if tag == "on":
        assert not STUB.rewrite_script, "the one check asked for the rewrite (the scripted rewrite was consumed)"
        assert OPENER not in body, "the player was shown the rewrite, not the draft"
    shown = [name for name in inside if _line(name) in body]
    assert _entrance(_stack).get("stage") == "entrances", "the reply ran ahead before the circle was called"

    for j in range(300):
        if _entrance(_stack).get("stage") != "entrances":
            break
        _tick(_stack, f"{tag}-c{j}")
    ent = _entrance(_stack)
    assert ent.get("stage") == "toast"
    later = [name for name in ent["arrivedNames"] if name not in inside]
    assert later, "some houseguests walked in after the reply ran ahead"

    again, released, player_slot, n = set(), set(), False, 0
    for _ in range(80):
        if ent.get("stage") != "toast":
            break
        n += 1
        _send(_stack, sid, "Next.", f"o1573c-{tag}-{n}")
        ent = _entrance(_stack)
        got = _released(ent)
        released.update(got)
        again.update(x for x in got if x in shown)
        player_slot = player_slot or ent.get("playerToast") in ("now", "done")
    assert not again, f"released at the circle after their toast was already shown in the entrances: {sorted(again)}"
    assert ent.get("stage") == "done" and player_slot, f"the circle closes and the player keeps their slot: {ent.get('stage')} {player_slot}"
    assert set(later) <= released, f"a houseguest who walked in after the early reply still gets their own toast: missing {sorted(set(later) - released)}"
    return shown, released, list(ent["arrivedNames"]), inside
