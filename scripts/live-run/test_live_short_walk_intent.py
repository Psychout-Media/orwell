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
