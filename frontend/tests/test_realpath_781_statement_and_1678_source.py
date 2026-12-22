"""REAL-PATH (ORW-781 #4514/#4524/#4526/#4538, ORW-1699 #4639, ORW-1678 #4495/#4540/#4556): the claim the player TELLS, the denial they give, and what they do about a source. The stubbed reading goes through the real
validator and disposer; the claim then rides the model's own `recordInteraction` (`do_record_interaction`, the real function) and the source rides `resolvePlayerMove`, each into a REAL engine whose boundary
(`requireShape`) must accept the exact shape the front end sends: a refusal there drops the claim silently. The engine's hidden effect is covered engine-side (tests/unit/clearYourName1699.test.ts,
readingSource1678.test.ts); this pins the front-end half the engine tests cannot. Roles only."""
import json

import pytest

pytestmark = pytest.mark.browser  # needs the BUILT engine (dist/main.js): runs in the fe-browser-tests lane, where a missing bundle is red, not a silent skip

import _realpath_reading as rp
from _realpath_reading import prop


@pytest.fixture(scope="module")
def base():
    yield from rp.boot_engine()


def _the_scene(p, to):
    """The model's own scene record (a stubbed model's tool call, the real `do_record_interaction`)."""
    import asyncio
    from src import tool_implementations as ti
    p.log.clear()
    res = asyncio.run(ti.do_record_interaction(json.dumps({"withIds": [to], "kind": "talk", "content": "the player said it"}), p.user))
    assert res.get("exit_code") == 0, res
    args, ans = p.sent("recordInteraction")[0]
    assert ans.get("eventId"), ans  # the engine accepted and recorded the scene
    return args


def test_a_claim_the_player_tells_as_fact_rides_the_scene_into_the_engine_which_accepts_it(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "sa").new_game()
    to, about, obj = p.present()[:3]
    st = {"to": to, "about": about, "kind": "going-after", "object": obj, "toldAsFact": True}
    p.turn("she is gunning for him, I heard it", [prop("talk", [to], statement=st)])
    p.call("noteMessage", {"messageId": "rp-st"})
    assert _the_scene(p, to)["statement"] == {"to": to, "about": about, "kind": "going-after", "object": obj}


def test_a_hedge_a_question_or_a_claim_told_to_someone_the_act_is_not_aimed_at_records_no_claim(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "sn").new_game()
    to, about, obj, third = p.present()[:4]
    for text, st in (("maybe she is after him?", {"to": to, "about": about, "kind": "going-after", "object": obj, "toldAsFact": False}),
                     ("tell him she is after him", {"to": third, "about": about, "kind": "going-after", "object": obj, "toldAsFact": True})):
        p.turn(text, [prop("talk", [to], statement=st)])
        assert "statement" not in _the_scene(p, to)


def test_a_denial_rides_the_scene_as_a_denial_to_the_one_who_was_spoken_to(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "dn").new_game()
    to = p.present()[2]
    p.turn("that is not true, I never said that", [prop("talk", [to], deniesClaim=True)])
    assert _the_scene(p, to)["statement"] == {"to": to, "denies": True}
    p.turn("I deny it to both of you", [prop("talk", [to, p.present()[3]], deniesClaim=True)])
    assert "statement" not in _the_scene(p, to), "a denial names one listener; two make it no denial"


def test_a_source_ask_and_a_source_answer_reach_the_engine_as_typed_reads_and_a_telling_is_no_ask(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "sc").new_game()
    teller, other = p.present()[2], p.present()[3]
    p.turn("where did you hear that?", [prop("source-ask", [teller], putAsQuestion=True)])
    p.resolve_move("where did you hear that?")
    args, ans = p.sent("resolvePlayerMove")[-1]
    assert args["source"] == {"kind": "ask", "who": [teller]} and "playerMove" in ans  # the engine answered it
    p.turn("it was her", [prop("source-answer", [other])])
    p.resolve_move("it was her")
    assert p.sent("resolvePlayerMove")[-1][0]["source"] == {"kind": "answer", "named": [other]}
    p.turn("I will not say who", [prop("source-answer", [other], declined=True)])
    p.resolve_move("I will not say who")
    assert p.sent("resolvePlayerMove")[-1][0]["source"] == {"kind": "answer", "named": [], "declined": True}  # a decline names no one
    p.turn("she told me you said it", [prop("source-ask", [teller])])  # not put as a question: a telling
    p.resolve_move("she told me you said it")
    assert p.sent("resolvePlayerMove")[-1][0]["source"] == {"kind": "none"}
