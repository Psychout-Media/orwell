"""ORW-1206: no state from a previous season reaches a new season.

Prod 2026-12-01 (chat 9faff772): a scene fold staged on season 1's last turn ("the player pulled <S1 name>
aside", with=['npc:11']) was kept across two restarts by belt_state_persist, survived the season reset (the fold
ledger had no season-reset listener), and settled on season 2's first game turn. `npc:11` exists in every season, so
the engine accepted it and wrote the season 1 name into 11 new houseguests' memories.

  (a) reset then play: a season 1 name in the old chat and in a staged fold reaches neither the new season's model
      context nor an engine write (listener path, durable settle-time path, restart path);
  (b) an engine write that names someone outside this season's house is refused, logged, and the model told why;
  (c) a portrait ref changes across seasons.
The S1 name below is a sentinel; nothing here is player chat."""
import asyncio
import json
from pathlib import Path

import pytest

from core import database as db
from core.models import ChatMessage, Session
from core.session_manager import SessionManager
from src import agent_loop as al
from src import fold_ledger as fl
from src import orwell_engine as oe

OLD = "Zephyrin Quillfeather"  # season 1 houseguest (sentinel)
NEW_CAST = ["Ada Brightwater", "Bo Kestrel"]


def _run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def _clean():
    fl.clear_all()
    yield
    fl.clear_all()


def _stage(owner, sid, content=f"The player pulled {OLD} aside for a one-on-one conversation.", anchor=None):
    fl.stage_pending_fold(owner, sid, content=content, with_ids=["npc:11"], kind="strategy", consequence=None,
                          felt_minutes=None, idempotency_key="k-1206")
    if anchor:
        fl.attach_row_anchor(owner, sid, anchor)


def _capture_record(monkeypatch):
    calls = []

    async def fake_record(content, **kw):
        calls.append(content)
        return {"recorded": True, "beatSeq": 2}

    monkeypatch.setattr(oe, "record_interaction", fake_record)
    from routes import chat_helpers
    chat_helpers._LAST_BEAT_SEQ["u1206"] = 1
    return calls


# ── (a) reset then play ─────────────────────────────────────────────────────────────────────────

def test_a_season_reset_drops_the_last_seasons_staged_fold(monkeypatch):
    calls = _capture_record(monkeypatch)
    _stage("u1206", "chat-1")
    _stage("other", "chat-9")  # another owner's fold is never touched
    oe._notify_season_reset("u1206")  # createCharacter / God-Mode reset fires exactly this
    assert not fl.has_pending_fold("u1206", "chat-1")
    assert fl.has_pending_fold("other", "chat-9")
    assert _run(al._settle_pending_fold("u1206", "chat-1")) is False
    assert calls == [], "a fold from the last season must never reach the engine"


def test_the_reset_clears_every_per_owner_store_in_the_fold_ledger():
    for name in fl.SEASON_STORES:
        assert hasattr(fl, name)
    fl._STAGED_THIS_TURN.add(("u1206", "c"))
    fl._BELT_DECLINED.add(("u1206", "c"))
    fl.note_scene_nobody("u1206")
    fl.note_walked_out("u1206", ["npc:2"])
    fl.forget_owner("u1206")
    assert ("u1206", "c") not in fl._STAGED_THIS_TURN and ("u1206", "c") not in fl._BELT_DECLINED
    assert "u1206" not in fl._SCENE_NOBODY and "u1206" not in fl._WALKED_OUT


def test_a_fold_anchored_above_the_season_start_never_settles_even_without_the_reset(monkeypatch):
    """The durable belt: the restart path restores the old fold AFTER the reset fired (or the reset ran with the
    services down, as the ops script does). The anchored row sits above the newest season_start row."""
    calls = _capture_record(monkeypatch)
    sm = SessionManager()
    sid = "orw1206-chat"
    sm.create_session(sid, "n", "http://x", "m", owner="u1206")
    sm.add_message(sid, ChatMessage("user", "s1 move", metadata={"phase": "game"}))
    sm.add_message(sid, ChatMessage("assistant", f"s1 scene with {OLD}", metadata={}))
    sm.add_message(sid, ChatMessage("user", "s2 casting", metadata={"phase": "casting", "season_start": True}))
    sm.add_message(sid, ChatMessage("assistant", "s2 producer", metadata={"phase": "casting"}))
    s = db.SessionLocal()
    try:
        ids = [r.id for r in s.query(db.ChatMessage).filter(db.ChatMessage.session_id == sid).order_by(db.ChatMessage.seq)]
    finally:
        s.close()
    _stage("u1206", sid, anchor=ids[1])  # staged on season 1's last reply
    assert fl.entry_in_current_season(sid, ids[1]) is False
    assert fl.entry_in_current_season(sid, ids[3]) is True
    assert _run(al._settle_pending_fold("u1206", sid)) is False
    assert calls == []
    assert not fl.has_pending_fold("u1206", sid), "dropped, never re-queued"

    _stage("u1206", sid, content="a real season 2 scene", anchor=ids[3])  # control: this season's fold still lands
    assert _run(al._settle_pending_fold("u1206", sid)) is True
    assert calls == ["a real season 2 scene"]


def test_model_context_is_the_current_season_by_default():
    hist = [
        ChatMessage("user", "s1 move", metadata={"phase": "game"}),
        ChatMessage("assistant", f"s1 scene with {OLD}", metadata={}),
        ChatMessage("user", "s2 first line", metadata={"season_start": True}),
        ChatMessage("assistant", "s2 scene", metadata={}),
    ]
    sess = Session(id="s", name="n", endpoint_url="http://x", model="m", history=hist)
    assert OLD not in json.dumps(sess.get_context_messages())
    assert OLD in json.dumps(sess.get_context_messages(current_season_only=False)), "control: the row is stored"


def test_the_pending_season_boundary_survives_a_restart(monkeypatch, tmp_path):
    from routes import chat_helpers as ch
    from src import belt_state_persist as bsp
    monkeypatch.setattr(bsp, "BELT_STATE_PATH", tmp_path / "belt.json")
    ch._PENDING_SEASON_BOUNDARY.discard("u1206")
    oe._notify_season_reset("u1206")
    assert "u1206" in json.loads((tmp_path / "belt.json").read_text())["season_boundary"]
    ch._PENDING_SEASON_BOUNDARY.clear()  # the restart
    assert bsp._restore_season_boundary(["u1206"]) == 1
    assert "u1206" in ch._PENDING_SEASON_BOUNDARY
    ch._PENDING_SEASON_BOUNDARY.discard("u1206")


def test_the_deferred_fold_queue_and_roster_caches_clear_on_reset():
    from routes import chat_helpers as ch
    from routes import orwell_routes as orr
    from src import orwell_comp_repeat as cr
    from src import scene_reconcile as sr
    ch._DEFERRED_FOLDS[ch._beat_seq_key("u1206")] = [{"desc": "s1"}]
    orr._remember_roster("u1206", [{"name": OLD}])
    sr._STREAK["u1206"] = {"names": {OLD}}
    cr._led("u1206")
    oe._notify_season_reset("u1206")
    assert ch._beat_seq_key("u1206") not in ch._DEFERRED_FOLDS
    assert orr._last_good_roster("u1206") is None
    assert "u1206" not in sr._STREAK and "u1206" not in cr._LEDGERS


# ── (b) the engine client refuses an unknown houseguest ──────────────────────────────────────────

@pytest.fixture
def _ledger(monkeypatch):
    from src import orwell_recent_seasons as rs
    monkeypatch.setattr(rs, "seasons_for", lambda user: [{"names": [OLD, "Bo Kestrel"]}, {"names": NEW_CAST}])
    reads = []

    async def fake_state(user=None):
        reads.append(user)
        return {"house": [{"id": "npc:1", "name": NEW_CAST[0]}, {"id": "npc:2", "name": NEW_CAST[1]}], "player": {"name": "Pat Player"}}

    monkeypatch.setattr(oe, "get_game_state", fake_state)
    sent = []

    async def fake_inner(name, args=None, user=None, timeout=None, quiet=False):
        sent.append(name)
        return {"eventId": "evt:mcp:1", "beatSeq": 3}

    monkeypatch.setattr(oe, "_call_inner", fake_inner)
    soft = []
    from src import log_rings
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda kind, exc, **kw: soft.append((kind, str(exc))))
    return {"reads": reads, "sent": sent, "soft": soft}


def test_the_engine_client_refuses_a_write_naming_a_former_houseguest(_ledger):
    from src import orwell_roster_guard as rg
    with pytest.raises(rg.UnknownHouseguestError) as ei:
        _run(oe.record_interaction(f"The player pulled {OLD} aside for a one-on-one conversation.", with_ids=["npc:1"], user="u1206"))
    assert OLD in str(ei.value) and "current roster" in str(ei.value)
    assert "recordInteraction" not in _ledger["sent"], "refused before it reached the engine"
    assert _ledger["soft"] and _ledger["soft"][0][0] == "roster-guard:unknown-houseguest"


def test_a_first_name_alone_is_refused_too_but_not_at_a_sentence_start(_ledger):
    from src import orwell_roster_guard as rg
    with pytest.raises(rg.UnknownHouseguestError):
        _run(oe.surface_information("You hear that Zephyrin was talking about you.", "overheard", user="u1206"))
    assert rg.unknown_names(["Zephyrin. That word again."], [OLD], NEW_CAST) == []


def test_current_houseguests_and_returners_pass_and_a_plain_text_pays_no_roster_read(_ledger):
    _run(oe.record_interaction("You talk by the pool until the lights go down.", with_ids=["npc:1"], user="u1206"))
    assert _ledger["reads"] == [], "no remembered name in the text: no roster read"
    _run(oe.record_interaction("You and Ada Brightwater talk by the pool.", with_ids=["npc:1"], user="u1206"))
    _run(oe.record_interaction("Bo Kestrel is back for another season.", with_ids=["npc:2"], user="u1206"))
    assert _ledger["sent"].count("recordInteraction") == 3, "current houseguests and a returner are on this season's roster"


def test_the_model_gets_a_corrective_tool_result(_ledger):
    from src import tool_implementations as ti
    out = _run(ti.do_record_interaction(json.dumps({"content": f"I pulled {OLD} aside.", "withIds": ["npc:1"]}), owner="u1206"))
    assert out["exit_code"] == 1 and "not in this season's house" in out["error"]


def test_a_settle_that_names_a_former_houseguest_is_dropped_not_requeued(_ledger, monkeypatch):
    from routes import chat_helpers
    chat_helpers._LAST_BEAT_SEQ["u1206"] = 1
    _stage("u1206", "chat-2")
    assert _run(al._settle_pending_fold("u1206", "chat-2")) is False
    assert not fl.has_pending_fold("u1206", "chat-2")


def test_every_guarded_write_has_a_text_reader():
    from src import orwell_roster_guard as rg
    for m in rg.GUARDED:
        assert rg._texts(m, {"content": "x", "text": "x", "fact": {"content": "x"}, "lines": ["x"]}) == ["x"], m


# ── (c) portraits ───────────────────────────────────────────────────────────────────────────────

def test_a_shown_portrait_ref_changes_across_seasons(monkeypatch, tmp_path):
    from src import orwell_portraits as op
    monkeypatch.setattr(op, "user_portrait_dir", lambda user: tmp_path / "p")
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "manifest.json").write_text(json.dumps({"npc_3": {"file": "npc_3.png", "name": OLD}}))  # season 1's face in slot npc_3
    r1 = op._shown_ref("u1206", "npc:3")
    assert r1.startswith("/api/orwell/portrait/npc_3?v=")
    assert op._shown_ref("u1206", "npc:3") == r1, "stable within a season"
    op._rotate_if_new_cast([{"houseguestId": "npc:3", "name": NEW_CAST[0]}], "u1206")  # season 2's npc:3 is someone else
    r2 = op._shown_ref("u1206", "npc:3")
    assert r2 != r1


def test_no_bare_unversioned_portrait_ref_is_minted():
    src = (Path(__file__).resolve().parents[1] / "src" / "orwell_portraits.py").read_text()
    assert 'newly_shown.append((str(hid), f"/api/orwell/portrait/' not in src, "an image-shown beat records the versioned ref"
    assert src.count("_shown_ref(user, hid)") == 4
