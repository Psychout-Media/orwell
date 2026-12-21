"""ORW-1673 (kit player): the closed-set walk plays to stay in the game. Roles only; no engine, no model."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import live_short as ls


class Eng(ls.Engine):
    def __init__(self, pending):
        super().__init__("http://fake", "t")
        self.pending, self.sent, self.state = pending, [], {"phase": "hoh-competition", "week": 1}

    def call(self, name, args=None, timeout=90):
        if name == "getGameState":
            return self.state
        if name == "advanceGame":
            p, self.pending = self.pending, None
            self.state = {"phase": "veto-competition", "week": 1}
            return {"pending": p} if p else {"event": {"beat": "x"}}
        if name == "submitDecision":
            self.sent.append(args)
        return {}


def _play(pending):
    e = Eng(pending)
    e.play_pendings_until("veto-competition", "t", max_steps=5)
    return e.sent[0]


def test_veto_holder_on_the_block_saves_themselves():
    p = {"kind": "veto-decision", "by": {"id": "p1"}, "options": [{"id": "p1"}, {"id": "n2"}]}
    assert _play(p) == {"kind": "veto-decision", "use": True, "save": "p1"}


def test_veto_holder_not_on_the_block_leaves_it():
    p = {"kind": "veto-decision", "by": {"id": "p1"}, "options": [{"id": "n1"}, {"id": "n2"}]}
    assert _play(p) == {"kind": "veto-decision", "use": False}
    assert _play({"kind": "veto-decision", "by": {"id": "p1"}, "options": []}) == {"kind": "veto-decision", "use": False}


def test_secret_veto_is_played_and_comps_are_competed():
    assert _play({"kind": "secret-veto", "options": [{"id": "a"}, {"id": "b"}]})["use"] is True
    assert _play({"kind": "comp-intent", "options": []})["intent"] == "compete"


def _st(week, hoh, nominees, me="me", veto=None):
    return {"week": week, "phase": "x", "player": {"id": me}, "ceremony": {"hoh": {"id": hoh}, "nominees": [{"id": n} for n in nominees], "veto": veto or {}}}


def test_eviction_vote_goes_against_the_houseguest_who_targeted_the_player_and_spares_the_saver():
    e = Eng(None)
    e.note_standing(_st(1, "hoh1", ["me", "n1"]))  # hoh1 put the player up
    e.note_standing(_st(1, "hoh1", ["me", "n1"], veto={"holder": {"id": "saver"}, "decision": {"made": True, "used": True, "saved": {"id": "me"}}}))
    assert e.foes == {"hoh1": 1} and e.friends == {"saver": 1}  # a repeat read of the same week counts once
    assert e.rank_against(["saver", "other", "hoh1"]) == ["hoh1", "other", "saver"]
    assert e.rank_against(["a", "b"]) == ["a", "b"]  # no signal: engine order


def test_walk_votes_and_nominates_by_standing():
    def go(pending, setup):
        e = Eng(pending); setup(e); e.play_pendings_until("veto-competition", "t", max_steps=5); return e.sent[0]
    def setup(e): e.foes, e.friends = {"foe": 1}, {"fr": 1}
    opts = [{"id": "fr"}, {"id": "mid"}, {"id": "foe"}]
    assert go({"kind": "eviction-vote", "options": opts[::2]}, setup)["vote"] == "foe"
    assert go({"kind": "nominations", "options": opts}, setup)["choice"] == ["foe", "mid"]
    assert go({"kind": "tie-break", "options": opts[::2]}, setup)["vote"] == "foe"
    assert go({"kind": "eviction-vote", "options": [{"id": "x"}, {"id": "y"}]}, lambda e: None)["vote"] == "x"


def test_a_veto_holder_who_did_not_save_the_player_is_no_friend():
    e = Eng(None)
    e.note_standing(_st(2, "h", ["me", "n"], veto={"holder": {"id": "v"}, "decision": {"made": True, "used": False}}))
    assert e.friends == {}


def test_a_foe_who_later_saved_the_player_never_ranks_below_an_unknown_and_missing_week_records_nothing():
    e = Eng(None)
    e.foes, e.friends = {"both": 1, "foe": 2}, {"both": 1, "fr": 1}
    r = e.rank_against(["fr", "unk", "both", "foe"])
    assert r == ["foe", "both", "unk", "fr"]
    e2 = Eng(None)
    e2.note_standing({"player": {"id": "me"}, "ceremony": {"hoh": {"id": "h"}, "nominees": [{"id": "me"}]}})
    assert e2.foes == {}


def test_replacement_with_no_options_does_not_raise():
    assert _play({"kind": "replacement", "options": []})["replacement"] == "a"


def test_veto_saving_the_player_inside_the_last_advance_is_recorded():
    e = Eng({"kind": "veto-decision", "by": {"id": "v"}, "options": [{"id": "me"}]})
    saved = {"week": 1, "phase": "veto-competition", "player": {"id": "me"}, "ceremony": {"hoh": {"id": "h"}, "nominees": [], "veto": {"holder": {"id": "v"}, "decision": {"made": True, "used": True, "saved": {"id": "me"}}}}}
    orig = e.call
    def call(name, args=None, timeout=90):
        r = orig(name, args, timeout)
        if name == "submitDecision": e.state = saved
        return r
    e.call = call
    e.play_pendings_until("veto-competition", "t", max_steps=5)
    assert e.friends == {"v": 1}


def _ally_state(week=2, status="active", pending=None):
    return {"week": week, "phase": "x", "pending": pending, "player": {"id": "me"},
            "house": [{"id": "me", "name": "P", "status": "active"}, {"id": "a1", "name": "Ally One", "status": status}, {"id": "a2", "name": "Ally Two", "status": "active"}]}


def _ally_eng(left=40, frac=0.0, friends=None):
    e = Eng(None); e.friends = {"a1": 1, "a2": 2} if friends is None else friends
    e.sent_chat = []; e.ally_chat = lambda label, text: e.sent_chat.append((label, text))
    e.turns_left, e.spend_frac = (lambda: left), (lambda: frac)
    return e


def test_ally_chat_is_two_turns_a_week_toward_the_player_who_saved_them_most():
    e = _ally_eng(); st = _ally_state()
    e.chat_allies(st); e.chat_allies(st)
    assert [l for l, _ in e.sent_chat] == ["ally-w2-1", "ally-w2-2"] and all("Ally Two" in t for _, t in e.sent_chat)
    e.chat_allies(_ally_state(week=3)); assert len(e.sent_chat) == 4


def test_ally_chat_is_skipped_without_a_friend_a_hook_budget_or_a_free_active_player():
    for e, st in ((_ally_eng(friends={}), _ally_state()), (_ally_eng(left=12), _ally_state()), (_ally_eng(frac=0.7), _ally_state()),
                  (_ally_eng(friends={"a1": 1}), _ally_state(status="evicted")), (_ally_eng(), _ally_state(pending={"kind": "x"}))):
        e.chat_allies(st); assert e.sent_chat == []
    e = _ally_eng(); e.ally_chat = None; assert e.chat_allies(_ally_state()) is False and e.sent_chat == []
    e2 = _ally_eng(); st = _ally_state(); st["house"][0]["status"] = "evicted"; e2.chat_allies(st); assert e2.sent_chat == []


def test_ally_chat_stops_when_the_turn_budget_runs_low_mid_week():
    e = _ally_eng(); n = [14]
    e.turns_left = lambda: n[0]
    e.ally_chat = lambda label, text: (e.sent_chat.append(label), n.__setitem__(0, n[0] - 1))
    e.chat_allies(_ally_state()); e.chat_allies(_ally_state()); assert len(e.sent_chat) == 2
    e.chat_allies(_ally_state(week=3)); assert len(e.sent_chat) == 2  # 12 left = the floor


def test_the_walk_chats_with_an_ally_before_advancing_each_new_week():
    e = Eng(None); e.friends = {"a1": 1}; e.sent_chat = []
    e.ally_chat = lambda label, text: e.sent_chat.append(label)
    e.turns_left, e.spend_frac = (lambda: 40), (lambda: 0.0)
    e.state = _ally_state(); e.state["phase"] = "hoh-competition"
    e.play_pendings_until("veto-competition", "t", max_steps=5)
    assert e.sent_chat == ["ally-w2-1", "ally-w2-2"]
