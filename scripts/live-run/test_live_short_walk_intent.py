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
