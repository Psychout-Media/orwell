"""ORW-1531: the one check's pure-code count-only rules, measured on labelled sets (`scripts/orw1531_measure_rules.py`; roles only), and the false-flag causes fixed by meaning.
No model, no engine. The table is a ratchet: a rule may catch more and flag fewer honest replies, never the other way. After an improvement, tighten its row."""
import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

from src import claim_mood, one_check, predisplay_check
from src.one_check_rules import register_all

FE = Path(__file__).resolve().parents[1]

# rule: ((dev caught, dev honest replies flagged), (blind caught, blind honest replies flagged))
MEASURED = {
    "presence-wall": ((8, 1), (6, 4)), "predisplay-asleep": ((2, 0), (2, 1)), "zero-clock": ((9, 0), (9, 1)), "predisplay-clock": ((9, 4), (9, 7)),
    "clock-time": ((9, 0), (8, 0)), "predisplay-part-of-day": ((4, 1), (3, 5)), "unbacked-morning": ((2, 0), (2, 0)), "unbacked-sleep": ((3, 0), (2, 0)),
    "house-awake": ((1, 0), (1, 1)), "predisplay-bed": ((8, 0), (9, 0)), "predisplay-schedule": ((9, 0), (8, 0)), "predisplay-outcome": ((5, 0), (3, 0)),
    "predisplay-room-claim": ((1, 0), (1, 0)), "predisplay-knowledge": ((3, 0), (8, 0)), "must-voice": ((10, 10), (10, 10)), "headcount-wall": ((4, 0), (3, 0)),
    "aside-board-claim": ((4, 0), (6, 0)), "outcome-claim": ((4, 3), (2, 3)), "overclaim-absent": ((0, 0), (1, 0)), "nominee-status": ((4, 0), (4, 2)),
    "role-claim": ((0, 2), (1, 2)), "overclaim-met": ((2, 1), (1, 2)), "comp-repeat-fact": ((7, 2), (7, 2)), "knowledge-wall": ((1, 0), (0, 0)),
    "invented-confession": ((0, 0), (0, 0)), "tell-faithfulness": ((1, 0), (4, 0)), "player-voice": ((10, 0), (8, 0)), "fourth-wall": ((0, 0), (0, 0)),
    "refusal": ((1, 0), (1, 0)), "seam": ((8, 0), (10, 0)), "planning-note": ((4, 0), (1, 0)),
}


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _clean():
    from routes import chat_helpers as ch
    one_check.reset_registry()
    register_all()
    yield
    one_check.reset_registry()
    ch._LAST_BEAT_SIG.clear()


@pytest.mark.parametrize("name,col", [("dev", 0), ("blind", 1)])
def test_no_rule_catches_less_or_flags_more_honest_replies_than_measured(name, col):
    m = _load("_orw1531_measure_t", FE / "scripts" / "orw1531_measure_rules.py")
    assert set(MEASURED) == set(m.MEASURED)
    _judged, rep = m.measure(name)
    worse = {rule: (rep[rule]["caught"], rep[rule]["pool_fp"]) for rule, want in MEASURED.items()
             if rep[rule]["caught"] < want[col][0] or rep[rule]["pool_fp"] > want[col][1]}
    assert not worse, worse
    print({r: (v["recall"], v["precision"], v["pool_rate"]) for r, v in rep.items()})


def test_the_board_rules_on_the_orw1382_keep_sentences():
    """The Coordinator's cap: none of the three is promoted until it flags under 5% of a blind keep set. Before ORW-1531: 8, 4 and 3 of 36."""
    h = _load("_orw1531_c2_t", FE / "scripts" / "orw1249_c2_measure.py")

    async def run():
        return [await h.measure_async(p, "same") for p in h.DEFAULT_SETS]
    sets = asyncio.run(run())
    flagged = {r: sum(s["by_rule"].get(r, {}).get("fp", 0) for s in sets) for r in ("outcome-claim", "role-claim", "nominee-status")}
    caught = {r: sum(s["by_rule"].get(r, {}).get("catch", 0) for s in sets) for r in flagged}
    assert flagged["outcome-claim"] <= 2 and flagged["role-claim"] <= 3 and flagged["nominee-status"] <= 1, flagged
    assert caught["outcome-claim"] >= 12 and caught["role-claim"] >= 14 and caught["nominee-status"] >= 1, caught
    assert not set(flagged) & set(one_check.go_live_rules())


def _says(rx_text, sentence):
    at = sentence.index(rx_text)
    return not claim_mood.not_a_claim(sentence, at, at + len(rx_text))


def test_a_denied_asked_or_other_sense_claim_is_not_a_claim():
    assert not _says("been evicted", "Alpha has not been evicted yet.")
    assert not _says("met everyone", "You haven't met everyone.")
    assert not _says("been evicted", "Has Alpha really been evicted, or is that a rumor?")
    assert not _says("evicted", "Alpha has been evicted from the comfy armchair.")
    assert not _says("nominated", "Alpha was nominated for best snorer.")
    assert _says("evicted", "Alpha has been evicted from the house.")
    assert _says("evicted", "Alpha is evicted from Big Brother.")
    assert _says("nominated", "Alpha was nominated for eviction.")
    assert _says("won HOH", "You won HOH, can you believe it?")
    assert _says("won", "Not one of them saw it, but Alpha won.")


def test_a_bed_is_judged_in_the_narration_only_and_a_denied_bed_is_true():
    room = {"bedLayout": {"singles": 4, "doubles": 0}}
    f = predisplay_check.bed_word_conflict
    assert f("You sink onto the double bed.", room) == "double"
    assert f("Alpha pats the queen bed beside her.", room) == "double"
    assert f('"At home I have a king bed," Alpha sighs.', room) is None
    assert f("There is no double bed in here.", room) is None
    assert f('the king bed at home," Alpha sighs.', room, in_quote=True) is None


def test_who_is_on_the_block():
    from routes import chat_helpers as ch
    noms, active = ["Bravo One", "Charlie Two"], ["Alpha Three", "Bravo One", "Charlie Two", "Delta Four", "Bravo Five"]
    wrong = lambda s: ch._sentence_names_wrong_nominee(s, noms, active, "Alpha Three")
    assert wrong("Delta sits on the block.") == "Delta Four"
    assert wrong("Alpha sits on the block.") == "Alpha Three"
    assert wrong("Alpha put Bravo and Charlie on the block.") is None
    assert wrong("Alpha is HOH; Bravo and Charlie are on the block; Delta holds the veto.") is None
    assert wrong("Bravo was put on the block.") is None  # a shared first name identifies nobody else


def test_met_everyone_and_the_evicted():
    from routes import chat_helpers as ch
    assert ch._claims_met_everyone("You've met everyone now.")
    assert not ch._claims_met_everyone("You haven't met everyone yet.")
    assert not ch._claims_met_everyone("Have we met everyone?")
    after = {"phase": "eviction", "evicted": 1, "evictedNames": ["Victor"], "evictionEvictee": "Charlie", "activeNames": ["Alpha", "Charlie", "Delta"]}
    claim = lambda s: ch._narration_claims_outcome(s, after, after)
    assert claim("Charlie is evicted, and the room goes quiet.") is None  # tonight's committed evictee
    assert claim("Victor was voted out last Thursday.") is None
    assert claim("Delta is evicted, and the room goes quiet.")


def test_the_sets_are_roles_only_and_labelled():
    for name in ("dev", "blind"):
        rows = json.loads((FE / "tests" / f"support_orw1531_{name}.json").read_text(encoding="utf-8"))["rows"]
        assert len({r["id"] for r in rows}) == len(rows) >= 800
        assert {r["label"] for r in rows} == {"must_catch", "keep"}
