"""ORW-1720: the casting hand-off turn's held part is saved as it was delivered.

The hand-off turn (ORW-1351) starts unheld: the casting rounds before the finalize stream live, one bubble each. When createCharacter starts the season the hold arms, and
every round after it is held and delivered as ONE block. ORW-1718 saved a fully held reply as delivered, but left this turn per round, so a move-in with prose in two
held rounds was one block live and two bubbles after the settle and on every reload. Now the loop notes the round where the hold armed (`held_from_round`, admin-only
like `held_round_texts`), and the save collapses only the rounds from there on into the delivered block; the rounds before it stay exactly as they streamed.
Stubbed model, roles only, invented lines."""
import importlib
import json

import pytest

from routes import chat_helpers
from src import guard_cuts
from test_orw408_sentence_rewrite import _drive

al = importlib.import_module("src.agent_loop")
pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]
_OWNER = "orw1720"

_FINAL = json.dumps({"started": True})
BEFORE = "Welcome to the interview. You are all set. "
MOVE_A = "The doors swing open. The hall is bright. "
MOVE_B = "Everyone cheers. A bag hits the floor."
FINALIZE = [{"name": "createCharacter", "arguments": "{}"}]
LOOK = [{"name": "advanceGame", "arguments": "{}"}]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch, tmp_path):
    from src import orwell_sync_ledger as led
    monkeypatch.setattr(led, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    guard_cuts.reset_for_tests()
    led.clear(_OWNER)
    yield
    guard_cuts.reset_for_tests()


class _Sess:
    model = "m"
    endpoint_url = "u"

    def __init__(self):
        self.history = []

    def add_message(self, m):
        self.history.append(m)


class _SM:
    def save_sessions(self):
        pass


def _metrics(chunks):
    for c in chunks:
        if c.startswith("data: {"):
            d = json.loads(c[6:])
            if d.get("type") == "metrics":
                return d["data"]
    raise AssertionError("no metrics")


def _deltas(chunks):
    return [json.loads(c[6:])["delta"] for c in chunks if c.startswith("data: {") and "delta" in json.loads(c[6:]) and not json.loads(c[6:]).get("thinking")]


def _turn(monkeypatch, rounds, *, hold_off=False):
    """Drive the real loop as a casting turn that finalizes, then save it the way the route does (the received deltas joined as the content, the metrics as the
    metadata, `game=True` because the turn is framed). Returns (saved row, the prose deltas the client received)."""
    extra = {"exec_output": _FINAL}
    if hold_off:
        from src import settings as st
        real = st.get_setting
        monkeypatch.setattr(st, "get_setting", lambda k, d=None: False if k == "game_hold_until_checked" else real(k, d))
    emitted, *_ = _drive(monkeypatch, rounds_scripts=rounds, extra=extra, game_mode="casting", owner=_OWNER)
    deltas = _deltas(extra["chunks"])
    sess = _Sess()
    chat_helpers.save_assistant_response(sess, _SM(), "s1720", emitted, _metrics(extra["chunks"]), game=True, incognito=True, owner=_OWNER, phase="casting")
    assert len(sess.history) == 1, "one row per turn, as before"
    return sess.history[0], deltas


def _bubbles(md):
    """What a reload paints: one bubble per non-empty round text (chatRenderer.addMessage / chatReconcile._expectedVisibleBubbleCount)."""
    return [t.strip() for t in (md.get("round_texts") or []) if (t or "").strip()]


THREE = [{"deltas": [BEFORE], "calls": FINALIZE}, {"deltas": [MOVE_A], "calls": LOOK}, {"deltas": [MOVE_B]}]


def test_the_held_move_in_is_one_bubble_and_the_casting_round_before_it_stays(monkeypatch):
    row, deltas = _turn(monkeypatch, THREE)
    held = [d for d in deltas if "doors" in d or "cheers" in d]
    assert len(held) == 1 and "doors" in held[0] and "cheers" in held[0], f"precondition: the hold delivered the move-in as ONE delta, got {deltas!r}"
    assert deltas[0].strip().startswith("Welcome"), "precondition: the casting round streamed live"
    md = row.metadata
    assert _bubbles(md) == [BEFORE.strip(), held[0].strip()], (
        f"a reload paints the casting round as streamed and the held move-in as the one block delivered, got {md.get('round_texts')!r}")
    assert md["round_texts"][0].strip() == BEFORE.strip(), "the round before the arm is untouched"
    assert chat_helpers._round_join_norm(md["round_texts"]) == " ".join(row.content.split()), "the rounds still join to the stored text"


def test_the_arm_round_and_the_split_are_kept_admin_only(monkeypatch):
    row, _d = _turn(monkeypatch, THREE)
    md = row.metadata
    assert md.get("held_from_round") == 1, f"the round where the hold armed is recorded: {md.get('held_from_round')!r}"
    split = md.get("held_round_texts")
    assert isinstance(split, list) and [t.strip() for t in split if t.strip()] == [BEFORE.strip(), MOVE_A.strip(), MOVE_B.strip()], f"the per-round split is kept: {split!r}"
    assert len(split) == len(md["round_texts"]), "same number of rounds: a tool event's round number still indexes both"
    from core.models import public_metadata
    shown = public_metadata(dict(md))
    assert "held_round_texts" not in shown and "held_from_round" not in shown, "no player-facing reader carries the split or the arm round"
    assert "held_from_round" not in public_metadata({"held_from_round": 0, "tool_events": []}), "never client-writable"
    assert "held_reply" not in md, "the loop's note to the save is never stored"


def test_one_held_prose_round_is_unchanged(monkeypatch):
    row, _d = _turn(monkeypatch, [{"deltas": [BEFORE], "calls": FINALIZE}, {"deltas": [MOVE_A + MOVE_B]}])
    md = row.metadata
    assert "held_round_texts" not in md, "one held prose round is one bubble already: nothing to collapse"
    assert _bubbles(md) == [BEFORE.strip(), (MOVE_A + MOVE_B).strip()]


def test_hold_off_saves_the_hand_off_per_round_as_before(monkeypatch):
    row, deltas = _turn(monkeypatch, THREE, hold_off=True)
    md = row.metadata
    assert "held_round_texts" not in md and "held_from_round" not in md and "held_reply" not in md
    assert _bubbles(md) == [BEFORE.strip(), MOVE_A.strip(), MOVE_B.strip()], f"one round text per round, as today: {md.get('round_texts')!r}"


def test_save_collapses_only_the_rounds_from_the_arm_on():
    events = [{"round": 1, "tool": "createCharacter", "exit_code": 0, "output": "{}"}, {"round": 2, "tool": "advanceGame", "exit_code": 0, "output": "{}"}]
    rounds = ["Casting one.", "Casting two.", "Move one.", "Move two.", ""]
    content = "Casting one.\n\nCasting two.\n\nMove one.\n\nMove two."
    sess = _Sess()
    chat_helpers.save_assistant_response(sess, _SM(), "s", content, {"round_texts": list(rounds), "tool_events": events, "held_reply": True, "held_from_round": 2},
                                         game=True, incognito=True, owner=_OWNER)
    md = sess.history[0].metadata
    assert md["round_texts"] == ["Casting one.", "Casting two.", "", "Move one.\n\nMove two.", ""], md["round_texts"]
    assert md["held_round_texts"] == rounds and md["held_from_round"] == 2
    # Two unheld casting rounds before the arm and ONE held prose round: nothing to collapse, the rounds stay as they are.
    sess2 = _Sess()
    chat_helpers.save_assistant_response(sess2, _SM(), "s", "Casting one.\n\nCasting two.\n\nMove one.",
                                         {"round_texts": ["Casting one.", "Casting two.", "Move one."], "tool_events": events, "held_reply": True, "held_from_round": 2},
                                         game=True, incognito=True, owner=_OWNER)
    md2 = sess2.history[0].metadata
    assert md2["round_texts"] == ["Casting one.", "Casting two.", "Move one."] and "held_round_texts" not in md2


def test_the_forced_finalize_records_the_arm_round_too(monkeypatch):
    """The front end's own finalize (the casting stall belt: a ready, finalizable interview and a player who asks to move in) arms the hold at its own site; the
    rounds after it are collapsed the same way."""
    from src import tool_implementations as ti

    async def fake_create(args, owner=None, **kw):
        return {"output": _FINAL, "exit_code": 0}
    monkeypatch.setattr(ti, "do_create_character", fake_create)
    extra = {"exec_output": "{}"}
    rounds = [{"deltas": [BEFORE]}, {"deltas": [MOVE_A], "calls": LOOK}, {"deltas": [MOVE_B]}]
    emitted, *_ = _drive(monkeypatch, rounds_scripts=rounds, extra=extra, game_mode="casting", owner=_OWNER, user_msg="I'm ready, put me in the house.",
                         engine_state={"started": False, "casting": {"ready": True, "finalizable": True}})
    md_in = _metrics(extra["chunks"])
    assert md_in.get("held_from_round") == 1, f"the forced finalize armed the hold after the first round: {md_in.get('held_from_round')!r} (casting_finalized={md_in.get('casting_finalized')!r})"
    sess = _Sess()
    chat_helpers.save_assistant_response(sess, _SM(), "s1720", emitted, md_in, game=True, incognito=True, owner=_OWNER, phase="casting")
    md = sess.history[0].metadata
    held = [d for d in _deltas(extra["chunks"]) if "doors" in d or "cheers" in d]
    assert len(held) == 1 and _bubbles(md) == [BEFORE.strip(), held[0].strip()], f"{held!r} {md.get('round_texts')!r}"
