"""ORW-1156: the narrator's per-turn presence blocks come from ONE engine snapshot (the turn's briefing), and a conflict is repaired before the narrator sees it.

Live shape (ORW-1156, on the work board): during a whole-house event (the premiere toast) the engine's `whereabouts.present` lists the whole house, a houseguest the clock had put to bed
included, while `asleep` lists them too. The GAME CONTEXT "With you" line (a separate moment-prompt read) named the sleeper, and the movement cue diffed the previous turn's raw beat
signature (sleeper included) against the awake list, so the sleeper "had gone to sleep" again on every turn. Roles only."""
import asyncio
import importlib

from routes import chat_helpers as ch
from routes.briefing import Briefing, repair_presence
from routes.briefing_audit import audit_briefing

orwell_engine = importlib.import_module("src.orwell_engine")


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def _board(present=("Houseguest A", "Houseguest B"), asleep=("Houseguest B",)):
    return {"started": True, "phase": "premiere", "moment": "premiere", "week": 1, "timeOfDay": "night", "dayNumber": 1, "clockLabel": "11:40pm, Day 1",
            "asleep": [{"name": n} for n in asleep],
            "whereabouts": {"room": "backyard", "present": [{"name": n} for n in present], "houseEvent": {"kind": "premiere-toast"}}}


def _engine_ctx(with_you):
    return ("GAME CONTEXT:\n- Week: 1\n- Phase: premiere\n- WHERE YOU ARE (engine truth):\n    Your room: the backyard (you've been here 3 turns).\n"
            f"    With you: {with_you}.\n    EARSHOT: everyone else With you HEARS every word said here.\n")


def _frame(monkeypatch, user, board, with_you):
    monkeypatch.setattr("src.settings.game_build_enabled", lambda: True)

    async def status(user=None):
        return {"phase": "premiere", "pending": None}

    async def no_advance(**_kw):
        return None

    async def state(user=None, **kw):
        return dict(board)

    async def moment(m, user=None, **_kw):
        return {"systemPrompt": _engine_ctx(with_you)}

    monkeypatch.setattr(orwell_engine, "game_status", status)
    monkeypatch.setattr(orwell_engine, "advance_game", no_advance)
    monkeypatch.setattr(orwell_engine, "get_game_state", state)
    monkeypatch.setattr(orwell_engine, "get_moment_prompt", moment)
    preface = []
    _e, active, _f = _run(ch.apply_game_framing(preface, user, False, session_id="s-" + user, player_msg="cheers"))
    assert active is True
    return preface


def _reset(user):
    ch.clear_social_runway(user)
    ch._TURN_BRIEFING.pop(ch._runway_key(user), None)
    ch._LAST_BEAT_SIG.pop(ch._desync_key(user), None)
    ch._LAST_BRIEF_PRESENCE.pop(ch._desync_key(user), None)


def _soft(monkeypatch):
    seen = []
    monkeypatch.setattr(ch, "record_soft_failure", lambda cls, exc, corrected=None, **kw: seen.append((cls, corrected)))
    return seen


def test_a_sleeper_in_the_gathered_house_is_never_with_you(monkeypatch):
    """The asleep + present shape: the engine places the sleeper in the room and lists them asleep; the narrator's 'With you' must not name them."""
    user = "u1156a"
    _reset(user)
    seen = _soft(monkeypatch)
    preface = _frame(monkeypatch, user, _board(), "Houseguest A (lingering, 3 turns), Houseguest B (lingering, 3 turns)")
    blob = preface[0]["content"]
    assert "With you: Houseguest A (lingering, 3 turns)." in blob
    assert "Houseguest B (lingering" not in blob
    assert audit_briefing(preface, ch.turn_briefing(user)) == []
    assert ("briefing-conflict:asleep", "briefing:asleep-not-with-you") in seen
    assert not [s for s in seen if s[1] == "none:report-only"], seen
    _reset(user)


def test_a_sleeper_does_not_go_to_sleep_again_every_turn(monkeypatch):
    """The movement cue vs 'With you' shape, across two turns on the same board: the second turn has no movement to voice and no conflict at all."""
    user = "u1156b"
    _reset(user)
    seen = _soft(monkeypatch)
    wy = "Houseguest A (lingering, 3 turns), Houseguest B (lingering, 3 turns)"
    _frame(monkeypatch, user, _board(), wy)
    seen.clear()
    preface = _frame(monkeypatch, user, _board(), wy)
    blob = preface[0]["content"]
    assert "MOVEMENT IN THE ROOM" not in blob, blob
    assert audit_briefing(preface, ch.turn_briefing(user)) == []
    assert not [s for s in seen if s[1] == "none:report-only"], seen
    _reset(user)


def test_a_houseguest_who_falls_asleep_gets_one_exit_beat(monkeypatch):
    """Awake last turn, asleep now: one "gone to sleep" clause, and 'With you' agrees with it."""
    user = "u1156c"
    _reset(user)
    _soft(monkeypatch)
    _frame(monkeypatch, user, _board(asleep=()), "Houseguest A (a moment), Houseguest B (a moment)")
    preface = _frame(monkeypatch, user, _board(), "Houseguest A (a moment), Houseguest B (a moment)")
    blob = preface[0]["content"]
    assert "Houseguest B has gone to sleep" in blob and "With you: Houseguest A (a moment)." in blob
    assert audit_briefing(preface, ch.turn_briefing(user)) == []
    _reset(user)


def test_with_you_follows_the_briefing_when_the_reads_differ():
    """'With you' (a separate engine read) names someone the board does not place here and misses one it does: rebuilt from the briefing."""
    b = Briefing(location="backyard", present=("Houseguest A", "Houseguest C"), asleep=())
    out, reps = repair_presence(_engine_ctx("Houseguest A (lingering, 3 turns), Houseguest D (just arrived)"), b)
    assert "With you: Houseguest A (lingering, 3 turns), Houseguest C." in out
    assert [r["reason"] for r in reps] == ["with-you-from-briefing"]


def test_everyone_here_asleep_leaves_the_player_alone_and_the_earshot_line_drops_them():
    b = Briefing(location="backyard", present=("Houseguest B",), asleep=("Houseguest B",))
    ctx = _engine_ctx("Houseguest B (a moment)") + "    OUT OF EARSHOT (engine truth, the far end of this big room): Houseguest B. They can be seen.\n"
    out, reps = repair_presence(ctx, b)
    assert "With you: no one — you have this room to yourself." in out and "OUT OF EARSHOT" not in out
    assert {r["fact"] for r in reps} == {"asleep"}


def test_another_room_or_agreement_is_left_alone():
    b = Briefing(location="kitchen", present=("Houseguest A",), asleep=())
    ctx = _engine_ctx("Houseguest B (a moment)")
    assert repair_presence(ctx, b) == (ctx, [])  # the prompt names another room: the audit reports it, nothing is rewritten
    b2 = Briefing(location="backyard", present=("Houseguest A",), asleep=())
    ctx2 = _engine_ctx("Houseguest A (a moment)")
    assert repair_presence(ctx2, b2) == (ctx2, [])
    assert repair_presence(ctx2, None) == (ctx2, [])
