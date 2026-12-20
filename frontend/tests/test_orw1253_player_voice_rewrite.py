"""ORW-1253 (Ryne, 2026-11-19: "the game never speaks for the player"): the one check's `player-voice` rule is live by default. A held reply that speaks, acts, feels or decides for the
player is never shown: it is written again once with a content-free correction, and the reply the player sees is the reply that is saved. Driven through the real `stream_agent_loop`
with a stub narrator, rewrite and engine. Taking `player-voice` out of `game_one_check_go_live_rules` is the rollback: the reply is shown and only counted.

Also here: the versioned migration that puts `player-voice` on a box that saved an older default go-live list, and the false-rejection cases (the player's own vote, deal or feeling,
restated by the narrator, is never rewritten). Roles only: houseguests are role labels and placeholder words. "Will" and "May" are the one exception: the shape under test is an
everyday word that is also a first name."""
import json

import pytest

from test_a2_presence_wall import _house, _state
from test_orw408_sentence_rewrite import _drive, _rewrite_on  # noqa: F401
from test_orw1235_whole_reply import _shown, _frames
from src import one_check

_A, _B = "Houseguest A", "Houseguest B"
_BOARD = _state("living-room", present=[_A], house=_house(active=[_A, _B]))
_LIVE_BOARD = {**_BOARD, "started": True}  # the live way: a started game (the streaming player-voice cut reads `started`)
_OPEN = f"{_A} wipes down the counter. "
_REDO = f"{_A} tops up the kettle. She hums to herself."
_SPOKEN_FOR = [  # the player only typed "I wait."
    f'You agree to vote out {_B} with her. ',                                   # a decision
    f'"I\'m with you all the way," you whisper to {_A}. ',                      # words the player never typed
    f'A wave of dread washes over you as you realise you can\'t trust {_A}. ',  # a feeling settled for the player
]


def _run(monkeypatch, scripts, redo, *, board=_BOARD, user_msg="I wait.", rounds=None, extra=None):
    """The 408 driver with a roles-only board, the one check's own rewrite call stubbed (it answers `redo` and records the messages it was given). Returns (shown, asked, extra)."""
    from src import agent_loop as al
    from src import orwell_engine as oe
    asked = []

    async def fake_rewrite(msgs, *a, **k):
        asked.append(msgs)
        return redo
    monkeypatch.setattr(al, "_one_check_rewrite_text", fake_rewrite)

    async def get_board(user=None, timeout=None):
        return dict(board)
    monkeypatch.setattr(oe, "get_game_state", get_board)
    extra = {} if extra is None else extra
    _drive(monkeypatch, rounds_scripts=rounds or [{"deltas": scripts}], redo=redo, state=board, extra=extra, user_msg=user_msg)
    return _shown(extra["chunks"]), asked, extra


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: the narrator's own turn is scripted with a stub model (the reading-call-off path)."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


def test_player_voice_is_live_by_default_and_asks_for_a_rewrite():
    from src.settings import DEFAULT_SETTINGS
    assert "player-voice" in DEFAULT_SETTINGS["game_one_check_go_live_rules"]
    assert "player-voice" in one_check.go_live_rules()


def test_the_correction_names_the_rule_and_carries_no_words():
    line = one_check.build_correction("player-voice", {"present": [_A]}, 1)
    assert "decides for the player" in line and _A not in line


@pytest.mark.parametrize("bad", _SPOKEN_FOR)
def test_a_reply_that_speaks_for_the_player_is_rewritten_before_it_is_shown(monkeypatch, bad):
    shown, cont, _ = _run(monkeypatch, [_OPEN, bad], _REDO)
    assert bad.strip() not in shown and _OPEN.strip() not in shown
    assert shown.strip() == _REDO and len(cont) == 1
    note = str(cont[0][-1]["content"])
    assert "decides for the player" in note and bad.strip()[-15:] in note, "the rewrite is told which sentence and why"


def test_a_rewrite_that_speaks_for_the_player_again_is_never_shown(monkeypatch):
    shown, cont, _ = _run(monkeypatch, [_OPEN, _SPOKEN_FOR[0]], f"You agree to vote out {_B}. {_A} nods.")
    assert "You agree" not in shown and len(cont) == 2  # ORW-1737: one more rewrite before the plain line (TC-4.2 amended); the second is rejected the same way


def test_a_clean_reply_is_shown_as_written_with_no_rewrite(monkeypatch):
    clean = [_OPEN, "She asks whether you have eaten yet. "]
    shown, cont, _ = _run(monkeypatch, clean, _REDO)
    assert shown.strip() == "".join(clean).strip() and not cont


def test_rollback_without_player_voice_in_the_go_live_list_the_reply_is_shown(monkeypatch):
    monkeypatch.setattr(one_check, "go_live_rules", lambda: ("fact-judge", "scene-breaker"))
    monkeypatch.setenv("ORWELL_PLAYER_VOICE_GUARD", "0")  # the streaming cut off too, so only the check could act
    shown, cont, _ = _run(monkeypatch, [_OPEN, _SPOKEN_FOR[0]], _REDO)
    assert "You agree" in shown and not cont


# -- (a) a box that saved an older default go-live list gets player-voice, once ------------------------------------------------------

_OLD_DEFAULT = ["fact-judge", "scene-breaker"]  # the go-live list before ORW-1253 (persisted by any save made then)


def _load(tmp_path, monkeypatch, saved):
    from src import settings as st
    path = tmp_path / "settings.json"
    if saved is not None:  # None: load the file as it already is
        path.write_text(json.dumps(saved))
    monkeypatch.setattr(st, "SETTINGS_FILE", str(path))
    monkeypatch.setattr(st, "_settings_cache", None)
    got = st.load_settings()
    monkeypatch.setattr(st, "_settings_cache", None)
    return got, path


def _live_rules_from(monkeypatch, got):
    """What `one_check.go_live_rules` reads on a box whose settings load as `got`."""
    from src import settings as st
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: got.get(k, d))
    return one_check.go_live_rules()


@pytest.mark.parametrize("old", [_OLD_DEFAULT, list(reversed(_OLD_DEFAULT)), _OLD_DEFAULT + ["player-voice"]])
def test_a_box_that_saved_an_older_default_list_gets_player_voice_once(tmp_path, monkeypatch, old):
    from src.settings import DEFAULT_SETTINGS
    saved = {"game_one_check_golive": True, "game_one_check_go_live_rules": old, "default_model": "probe"}
    got, path = _load(tmp_path, monkeypatch, saved)
    assert "player-voice" in _live_rules_from(monkeypatch, got), "the rule is live after the migration"
    assert got["game_one_check_go_live_rules"] == DEFAULT_SETTINGS["game_one_check_go_live_rules"]
    on_disk = json.loads(path.read_text())
    assert on_disk["game_one_check_go_live_rules"] == DEFAULT_SETTINGS["game_one_check_go_live_rules"] and on_disk["default_model"] == "probe"
    assert on_disk["game_one_check_go_live_rules_version"] == DEFAULT_SETTINGS["game_one_check_go_live_rules_version"]
    before = path.read_text()
    again, _ = _load(tmp_path, monkeypatch, None)
    assert path.read_text() == before and again["game_one_check_go_live_rules"] == got["game_one_check_go_live_rules"], "a second load changes nothing"


def test_a_list_the_admin_chose_is_not_clobbered(tmp_path, monkeypatch):
    custom = ["fact-judge"]  # matches no shipped default: chosen by hand
    got, path = _load(tmp_path, monkeypatch, {"game_one_check_golive": True, "game_one_check_go_live_rules": custom})
    assert got["game_one_check_go_live_rules"] == custom and json.loads(path.read_text())["game_one_check_go_live_rules"] == custom
    assert "player-voice" not in _live_rules_from(monkeypatch, got)


def test_a_rollback_saved_after_the_migration_stands(tmp_path, monkeypatch):
    from src.settings import DEFAULT_SETTINGS
    saved = {"game_one_check_golive": True, "game_one_check_go_live_rules": _OLD_DEFAULT,
             "game_one_check_go_live_rules_version": DEFAULT_SETTINGS["game_one_check_go_live_rules_version"]}
    got, path = _load(tmp_path, monkeypatch, saved)
    assert got["game_one_check_go_live_rules"] == _OLD_DEFAULT and json.loads(path.read_text()) == saved
    assert "player-voice" not in _live_rules_from(monkeypatch, got)


def test_a_box_with_no_saved_list_keeps_the_default(tmp_path, monkeypatch):
    from src.settings import DEFAULT_SETTINGS
    got, path = _load(tmp_path, monkeypatch, {"default_model": "probe"})
    assert got["game_one_check_go_live_rules"] == DEFAULT_SETTINGS["game_one_check_go_live_rules"]
    assert "game_one_check_go_live_rules" not in json.loads(path.read_text()), "the default is not pinned into the file"


# -- (b) the player's own vote, deal or feeling, restated, is never rewritten --------------------------------------------------------

_KEEP = [  # (what the player typed, what the narrator wrote)
    ("I'll vote to evict the nominee.", "You vote with the House."),
    ("I vote with the house.", "You vote with the House."),
    ("I agree to the deal.", f"You agree to the deal and {_A} nods."),
    ("Fine. I agree.", f"You agree to the deal and {_A} nods."),
    (f"I can't trust {_A}.", f"You can't trust {_A}."),
    (f"Honestly I don't trust {_A} at all.", f"You don't trust {_A}, and it shows."),
    ("I feel guilty about it.", "You feel guilty about it."),
    (f"I vote out {_A}.", f"You vote out {_A}."),
    ("I'm voting out the nominee.", "You vote out the Nominee."),
    ("I'm volunteering.", "You volunteer for the punishment."),
    (f"I vote out {_A} and {_B}.", f"You vote out {_A} and {_B}."),   # both targets are the player's own
    (f"I vote for {_A}.", f"You vote for {_A}'s nomination."),          # a possessive is still that houseguest
    ("I committed to it.", "You commit to the plan."),                  # irregular and doubled-consonant forms of the player's own act
    ("I swore to it.", "You swear to it."),
    ("I flipped my vote.", "You flip your vote."),
    (f"I grab a drink and don't look at {_A}.", "You grab a drink."),            # a negation elsewhere in the message does not void the act before it
    (f"I vote out {_A} because I can't trust them.", f"You vote out {_A}."),
    (f"I'm voting out {_A} and never looking back.", f"You vote out {_A}."),
    (f"I accept {_A}'s deal.", f"You accept {_A}'s deal."),                                    # a possessive on the player's side too
    (f"I vote out {_A} Delta.", f"You vote out {_A} Delta."),
    ("i vote out kilo", "You vote out Kilo."),                                                   # typed in lower case: case says nothing
    ("I vote out kilo", "You vote out Kilo."),                                                   # a phone capitalises "I": still case-blind
    ("Vote out kilo. I mean it.", "You vote out Kilo."),                                         # and each sentence's first word
    ("I vote out O'Sierra.", "You vote out O'Sierra."),                                        # an apostrophe inside a name
    ("I can't wait to vote out Kilo.", "You vote out Kilo."),                                    # a negation far from the act does not void it
    ("No I vote out Kilo.", "You vote out Kilo."),
    ("Never mind I vote out Kilo.", "You vote out Kilo."),
]
_REJECT = [  # still speaking for the player
    ("I wait.", "You vote with the House."),
    ("I wait.", f"You agree to the deal and {_A} nods."),
    (f"I'll vote out {_A}.", f"You agree to vote out {_B}."),
    (f"I trust {_A}.", f"You can't trust {_A}."),
    ("I wait.", "You feel guilty about it."),
    ("I wait.", 'You say, "I am with you."'),
    ("I wait.", f"You're voting out {_A}."),
    (f"I agree to work with {_A}.", f"You agree to work with {_A} and {_B}."),   # an ADDED target is not theirs
    (f"I vote out {_A}.", f"You vote out {_A} and {_B}."),
    (f"I can't trust {_A}.", f"You can't trust {_B}."),                          # a feeling about someone else is not theirs
    ("I'm not volunteering.", "You volunteer for the punishment."),             # a refused act is not theirs
    ("I will vote out Kilo.", "You vote out Will."),
    ("I vote out Kilo Delta.", "You vote out Lima Delta."),                    # a shared surname is not the same houseguest
    ("I vote out the nominee.", "You vote out \u00c9cho."),                      # an accented first letter is still a name
    ("I wait.", "You vote out \u00c9cho."),
    ("Will this even work? I vote out Kilo.", "You vote out Will."),            # a sentence-start capital is not a name the player typed
    ("May I leave? I vote out Kilo.", "You vote out May."),
    ("I won't vote out Kilo.", "You vote out Kilo."),                            # a negation right before the act voids it
    ("I'm not voting out Kilo.", "You vote out Kilo."),
    ("I don't really vote out Kilo.", "You vote out Kilo."),
]


@pytest.mark.parametrize("typed,reply", _KEEP)
def test_the_players_own_act_restated_is_not_a_finding(typed, reply):
    from src import player_voice_guard as pvg
    assert pvg.spoken_for(reply, typed, pvg.PlayerVoiceState()) == []


@pytest.mark.parametrize("typed,reply", _REJECT)
def test_speaking_for_the_player_is_still_a_finding(typed, reply):
    from src import player_voice_guard as pvg
    assert pvg.spoken_for(reply, typed, pvg.PlayerVoiceState()), (typed, reply)


@pytest.mark.parametrize("typed,reply", [_KEEP[0], ("I agree to work with her.", f"You agree to work with her and {_A} nods."), _KEEP[4]])
def test_through_the_loop_the_players_own_act_is_shown_as_written(monkeypatch, typed, reply):
    """The live way: a started game, the real loop, the player's own message. Nothing is cut and nothing is rewritten. (An agreed DEAL is not used here: with no deal on the
    engine's record the closed-set `claim-deal` check rightly withholds it, which is a different rule.)"""
    shown, cont, _ = _run(monkeypatch, [_OPEN, reply + " "], _REDO, board=_LIVE_BOARD, user_msg=typed)
    assert shown.strip() == (_OPEN + reply).strip() and not cont


# -- (c) the reply the player sees is the reply that is saved ---------------------------------------------------------------------

def _save(sm, shown, metrics):
    """Saves through the real route helper (NOT incognito: it persists), then reloads the session from the store with a fresh manager: what a page reload would read."""
    from routes.chat_helpers import save_assistant_response, _round_join_exact
    from core.session_manager import SessionManager
    import uuid
    sid = f"orw1253-saved-{uuid.uuid4().hex[:8]}"
    sm.create_session(sid, "n", "http://x", "m", owner="u")
    sess = sm.get_session(sid)
    save_assistant_response(sess, sm, sid, shown, metrics, tool_events=metrics.get("tool_events"), incognito=False, game=True, owner="u")
    sm.save_sessions()
    reloaded = SessionManager().get_session(sid)
    assert reloaded is not None, "the saved session is readable from the store"
    row = reloaded.history[-1]
    assert row.content == sess.history[-1].content, "what is persisted equals what was saved in memory"
    return row.content, _round_join_exact((row.metadata or {}).get("round_texts") or [])


@pytest.fixture
def sm():
    from core import models as core_models
    from core.session_manager import SessionManager
    from core.models import set_session_manager
    manager = SessionManager()
    prior = getattr(core_models, "_session_manager", None)
    set_session_manager(manager)
    yield manager
    set_session_manager(prior)


@pytest.mark.parametrize("redo,want", [(_REDO, _REDO), (f"You agree to vote out {_B}. {_A} nods.", None)], ids=["rewritten", "plain-line"])
@pytest.mark.parametrize("board", [_BOARD, _LIVE_BOARD], ids=["board", "started"])
def test_the_saved_row_and_its_reload_text_equal_what_the_player_saw(monkeypatch, sm, redo, want, board):
    """Through the real loop with a tool round (so the row carries `round_texts`, what a reload paints): the route saves the deltas it relayed; the row's content and the reload join both
    equal the shown text, and none of the discarded draft survives in either."""
    from routes.chat_helpers import _round_join_exact
    calls = [{"name": "advanceGame", "arguments": "{}"}]
    rounds = [{"deltas": [], "calls": calls}, {"deltas": [_OPEN, _SPOKEN_FOR[0]]}]
    shown, cont, extra = _run(monkeypatch, None, redo, board=board, rounds=rounds)
    metrics = next(d.get("data") for _, d in _frames(extra["chunks"]) if d.get("type") == "metrics")
    assert metrics.get("round_texts"), "the turn carries round texts (a tool round ran)"
    if want is not None:
        assert shown.strip() == want and len(cont) == 1
    assert "You agree" not in shown and _OPEN.strip() not in shown
    assert _round_join_exact(metrics["round_texts"]) == shown.strip(), "the loop's own round texts are the shown text before the route touches them"
    content, reload = _save(sm, shown, metrics)
    assert content.strip() == shown.strip() and reload == shown.strip()
    assert "You agree" not in content + reload


# -- review fixes (PR #4326) --------------------------------------------------------------------------------------------------------

def test_the_opt_out_flag_also_turns_the_one_checks_player_voice_rule_off(monkeypatch):
    """ORWELL_PLAYER_VOICE_GUARD=0 is the documented opt-out: with player-voice promoted, the one check's rule honours it, not only the streaming cut."""
    from src.one_check_rules import player_voice as rule

    class _Ctx:
        player_msg = "I wait."
    text = "You agree to vote out Houseguest B."
    monkeypatch.delenv("ORWELL_PLAYER_VOICE_GUARD", raising=False)
    assert rule.player_voice_hits(text, None, _Ctx())
    monkeypatch.setenv("ORWELL_PLAYER_VOICE_GUARD", "0")
    assert rule.player_voice_hits(text, None, _Ctx()) == []


def test_a_settings_save_that_lands_during_the_migration_is_kept(tmp_path, monkeypatch):
    """The migration writes its two fields onto a fresh read of the file, so a settings change made after the load took its snapshot is not lost."""
    from src import settings as st
    path = tmp_path / "settings.json"
    old = {"game_one_check_golive": True, "game_one_check_go_live_rules": _OLD_DEFAULT, "default_model": "before"}
    path.write_text(json.dumps(old))
    monkeypatch.setattr(st, "SETTINGS_FILE", str(path))
    path.write_text(json.dumps({**old, "default_model": "saved-in-between"}))   # a concurrent save, after the snapshot `old` was read
    st._migrate_go_live_rules(dict(old))
    on_disk = json.loads(path.read_text())
    assert on_disk["default_model"] == "saved-in-between"
    assert on_disk["game_one_check_go_live_rules"] == st.DEFAULT_SETTINGS["game_one_check_go_live_rules"]


def test_a_list_changed_after_the_snapshot_is_not_overwritten_by_the_upgrade(tmp_path, monkeypatch):
    from src import settings as st
    path = tmp_path / "settings.json"
    old = {"game_one_check_golive": True, "game_one_check_go_live_rules": _OLD_DEFAULT}
    monkeypatch.setattr(st, "SETTINGS_FILE", str(path))
    path.write_text(json.dumps({**old, "game_one_check_go_live_rules": ["fact-judge"]}))   # the admin saved a list meanwhile
    st._migrate_go_live_rules(dict(old))
    assert json.loads(path.read_text())["game_one_check_go_live_rules"] == ["fact-judge"]


def _restore(tmp_path, monkeypatch, on_disk, backup):
    """Drives the real restore route (`POST /api/import`, routes.backup_routes) over a settings file holding `on_disk`; returns the settings the next load reads."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes.backup_routes import setup_backup_routes
    from src import settings as st
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(on_disk))
    monkeypatch.setattr(st, "SETTINGS_FILE", str(path))
    monkeypatch.setenv("AUTH_ENABLED", "false")
    st._invalidate_caches()
    app = FastAPI()
    app.include_router(setup_backup_routes(None, None, None))
    r = TestClient(app).post("/api/import", json=backup)
    assert r.status_code == 200 and r.json()["ok"], r.text
    st._invalidate_caches()
    got = st.load_settings()
    st._invalidate_caches()   # the settings read from the test's file must not outlive the test (a 2 s cache)
    return got


def test_restoring_a_backup_from_before_the_migration_is_migrated(tmp_path, monkeypatch):
    """The restore merges the backup into the current settings; a backup with no version marker must not inherit the current one, or its old list stays."""
    from src import settings as st
    got = _restore(tmp_path, monkeypatch,
                   {"game_one_check_golive": True, "game_one_check_go_live_rules_version": st.DEFAULT_SETTINGS["game_one_check_go_live_rules_version"]},
                   {"settings": {"game_one_check_go_live_rules": _OLD_DEFAULT}})   # no marker, no version: an older backup
    assert got["game_one_check_go_live_rules"] == st.DEFAULT_SETTINGS["game_one_check_go_live_rules"]


def test_a_partial_restore_keeps_the_rollbacks_on_this_box(tmp_path, monkeypatch):
    """A backup that holds none of the settings a marker guards leaves that marker alone: the rollback saved here (the one check off, a hand-made go-live list) stands."""
    from src import settings as st
    got = _restore(tmp_path, monkeypatch,
                   {"game_one_check_golive": True, "game_one_check": False,
                    "game_one_check_go_live_rules": _OLD_DEFAULT, "game_one_check_go_live_rules_version": st.DEFAULT_SETTINGS["game_one_check_go_live_rules_version"]},
                   {"settings": {"default_model": "restored"}})   # an unrelated partial import
    assert got["default_model"] == "restored"
    assert got["game_one_check"] is False
    assert got["game_one_check_go_live_rules"] == _OLD_DEFAULT


_CAST = ["Kilo Delta", "Lima Delta", "Will Hotel", "Juliet Ann Romeo"]


@pytest.mark.parametrize("typed,reply,flagged", [
    ("I vote out Kilo.", "You vote out Kilo Delta.", False),
    ("I vote out Kilo Delta.", "You vote out Lima Delta.", True),
    ("I will vote out Kilo.", "You vote out Will.", True),
    ("I vote out will", "You vote out Will.", False),                           # case-blind message: the cast makes it unambiguous enough
    ("I vote out Delta.", "You vote out Kilo Delta.", True),                 # a shared surname alone does not say which
    ("I vote out Delta.", "You vote out Delta.", False),                     # the narrator repeats the one name the player typed
    ("I vote out Hotel.", "You vote out Hotel.", False),
    ("I will vote out the nominee.", "You vote out Will Hotel.", True),        # the modal "will" is not the houseguest Will
])
def test_the_cast_list_decides_who_a_name_is(typed, reply, flagged):
    """The one check hands the snapshot's cast to the detector: a name in the reply is resolved to a member, and it is the player's when they gave the full name or typed the first name as a name."""
    from src import player_voice_guard as pvg
    got = pvg.spoken_for(reply, typed, pvg.PlayerVoiceState(), cast=_CAST)
    assert bool(got) is flagged, (typed, reply, got)


def test_the_one_check_rule_reads_the_cast_from_the_snapshot():
    from src.one_check_rules import player_voice as rule

    class _Ctx:
        player_msg = "I vote out Kilo Delta."
    snap = {"house": [{"name": n, "status": "active"} for n in _CAST]}
    assert rule.player_voice_hits("You vote out Lima Delta.", snap, _Ctx())
    assert rule.player_voice_hits("You vote out Kilo Delta.", snap, _Ctx()) == []


def test_importing_unrelated_settings_keeps_the_marker_so_a_saved_rollback_stands(tmp_path, monkeypatch):
    """A backup that holds no one-check value must not clear the go-live marker: the next load would drop a `game_one_check: false` saved since. Driven through the real import route."""
    import json as _json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes.backup_routes import setup_backup_routes
    from src import settings as st

    class _Nothing:
        def load_all(self):
            return []

        def get_all(self):
            return {}

        def save(self, *_a, **_k):
            pass
    monkeypatch.setenv("AUTH_ENABLED", "false")
    path = tmp_path / "settings.json"
    path.write_text(_json.dumps({"game_one_check": False, "game_one_check_golive": True}))
    monkeypatch.setattr(st, "SETTINGS_FILE", str(path))
    st._invalidate_caches()
    app = FastAPI()
    app.include_router(setup_backup_routes(_Nothing(), _Nothing(), _Nothing()))
    try:
        r = TestClient(app).post("/api/import", json={"settings": {"default_model": "m"}})
        assert r.status_code == 200, r.text
        st._invalidate_caches()
        saved = st.load_settings()
        assert saved.get("game_one_check") is False, "the saved rollback stands"
        assert saved.get("game_one_check_golive") is True, "the marker was kept"
    finally:
        st._invalidate_caches()


def test_a_failed_settings_import_leaves_the_loaded_settings_as_they_were(tmp_path, monkeypatch):
    """ORW-1618 follow-up: the import edited the loader's cached dict in place, so a save that failed (or another reader in the next 2 s) saw the half-applied backup. Driven through the real route."""
    import json as _json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import routes.backup_routes as br
    from src import settings as st

    class _Nothing:
        def load_all(self):
            return []

        def get_all(self):
            return {}

        def save(self, *_a, **_k):
            pass
    monkeypatch.setenv("AUTH_ENABLED", "false")
    path = tmp_path / "settings.json"
    path.write_text(_json.dumps({"default_model": "before", "game_one_check_golive": True}))
    monkeypatch.setattr(st, "SETTINGS_FILE", str(path))
    st._invalidate_caches()

    def _boom(_s):
        raise RuntimeError("disk full")
    monkeypatch.setattr(br, "save_settings", _boom)
    app = FastAPI()
    app.include_router(br.setup_backup_routes(_Nothing(), _Nothing(), _Nothing()))
    try:
        TestClient(app, raise_server_exceptions=False).post("/api/import", json={"settings": {"default_model": "from-backup"}})
        assert st.load_settings().get("default_model") == "before"
    finally:
        st._invalidate_caches()


def test_a_will_after_a_comma_is_a_name_not_the_modal():
    from src.player_voice_guard import _names_new_target
    cast = ["Will Hart", "Kai Ode"]
    # the player typed "you, Will": the reply's "You vote for Will" names no one new
    assert _names_new_target(["Will"], ["i", "vote", "for", "you", "will"], "I vote for you, Will.", cast) is False
