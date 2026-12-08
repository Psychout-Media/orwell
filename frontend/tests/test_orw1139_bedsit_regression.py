"""ORW-1139 acceptance: a houseguest the engine lists asleep is never also present, arriving or awake-with-the-player in the narrator's briefing.

Live shape (two turns of a premiere toast, three conflicts each: movement cue vs 'With you', asleep and present, 'With you' vs the present list): the engine's whole-house
`whereabouts.present` lists sleepers while `asleep` lists them too. The single snapshot (ORW-1156) removes it; this pins the whole shape with an invented cast. Roles only."""
import asyncio
import importlib

from routes import chat_helpers as ch
from routes.briefing_audit import audit_briefing

orwell_engine = importlib.import_module("src.orwell_engine")
CAST = ("Houseguest A", "Houseguest B", "Houseguest C", "Houseguest D")


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def _board(asleep):
    return {"started": True, "phase": "premiere", "moment": "premiere", "week": 1, "timeOfDay": "night", "dayNumber": 1, "clockLabel": "11:40pm, Day 1",
            "asleep": [{"name": n} for n in asleep],
            "whereabouts": {"room": "living-room", "present": [{"name": n} for n in CAST], "houseEvent": {"kind": "premiere-toast"}}}


def _ctx():
    return ("GAME CONTEXT:\n- Week: 1\n- Phase: premiere\n- WHERE YOU ARE (engine truth):\n    Your room: the living room (you've been here 3 turns).\n"
            "    With you: " + ", ".join(f"{n} (lingering, 3 turns)" for n in CAST) + ".\n    EARSHOT: everyone else With you HEARS every word said here.\n")


def _frame(monkeypatch, user, board):
    monkeypatch.setattr("src.settings.game_build_enabled", lambda: True)

    async def status(user=None):
        return {"phase": "premiere", "pending": None}

    async def no_advance(**_kw):
        return None

    async def state(user=None, **kw):
        return dict(board)

    async def moment(m, user=None, **_kw):
        return {"systemPrompt": _ctx()}

    monkeypatch.setattr(orwell_engine, "game_status", status)
    monkeypatch.setattr(orwell_engine, "advance_game", no_advance)
    monkeypatch.setattr(orwell_engine, "get_game_state", state)
    monkeypatch.setattr(orwell_engine, "get_moment_prompt", moment)
    preface = []
    _run(ch.apply_game_framing(preface, user, False, session_id="s-" + user, player_msg="cheers"))
    return preface


def test_two_sleepers_are_never_present_across_consecutive_toast_turns(monkeypatch):
    user = "u1139"
    ch.clear_social_runway(user)
    seen = []
    monkeypatch.setattr(ch, "record_soft_failure", lambda cls, exc, corrected=None, **kw: seen.append((cls, corrected)))
    for asleep in ((), ("Houseguest B",), ("Houseguest B", "Houseguest C")):
        seen.clear()
        preface = _frame(monkeypatch, user, _board(asleep))
        blob = preface[0]["content"]
        with_you = blob.split("With you:")[1].split("\n")[0]
        for sleeper in asleep:
            assert sleeper not in with_you, with_you
        assert audit_briefing(preface, ch.turn_briefing(user)) == []
        assert not [s for s in seen if s[1] == "none:report-only"], seen
    ch.clear_social_runway(user)
    ch._TURN_BRIEFING.pop(ch._runway_key(user), None)
    ch._LAST_BEAT_SIG.pop(ch._desync_key(user), None)
    ch._LAST_BRIEF_PRESENCE.pop(ch._desync_key(user), None)
