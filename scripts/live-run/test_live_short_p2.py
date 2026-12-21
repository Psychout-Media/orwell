"""P2 (ORW-1129, 1130, 1573): the champagne-circle checks read from the per-turn release and the reply's speaker lines. Roles only: fake names, no reply text in any detail."""
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)

A, B, C, D = "Guest Alpha", "Guest Bravo", "Guest Charlie", "Guest Delta"


def say(*names):
    return "\n".join(f"GU{n} — a toast line." for n in names) + "\nThe room claps."


def turn(label, batch, text="", slot="later", player_in=False, remaining=None):
    return {"label": label, "entrance_stage": "toast", "toast_batch": list(batch), "text": text, "player_toast": slot, "toast_player_in_batch": player_in, "toast_remaining": remaining}


def good():
    return [turn("circle-1", [A, B], say(A, B), "later", remaining=2), turn("circle-2", [], "Small talk by the sofa.", "later", remaining=2),
            turn("circle-3", [], say(), "now", True, 2), turn("circle-4", [C, D], say(C, D), "done", remaining=0)]


def by_id(res):
    return {r[0]: r for r in res}


def test_a_good_circle_is_green_on_every_p2_check():
    r = by_id(ls.toast_findings(good()))
    assert r["P2a-toast-once"][1] and r["P2b-players-slot"][1] and r["P2c-no-early-toast"][1]


def test_no_circle_turn_is_a_note_not_a_verdict():
    r = ls.toast_findings([{"label": "premiere-1", "entrance_stage": "entrances", "text": ""}])
    assert r == [("P2-circle-not-played", True, r[0][2], "note")] and "not read" in r[0][2]


def test_a_houseguest_released_in_a_second_batch_fails_p2a():  # ORW-1130
    t = good(); t[3] = turn("circle-4", [A, C], say(C), "done", remaining=0)
    r = by_id(ls.toast_findings(t))
    assert not r["P2a-toast-once"][1] and r["P2a-toast-once"][3] == "fail"


def test_the_same_batch_shown_on_two_turns_is_not_a_repeat():
    t = good(); t.insert(1, turn("circle-1b", [A, B], say(), "later", remaining=2))
    assert by_id(ls.toast_findings(t))["P2a-toast-once"][1]


def test_a_reply_voicing_both_sides_of_the_players_slot_fails_p2b():  # ORW-1129
    t = good(); t[3]["text"] = say(A, C)
    r = by_id(ls.toast_findings(t))
    assert not r["P2b-players-slot"][1]


def test_the_players_slot_going_backwards_fails_p2b():
    t = good(); t[3]["player_toast"] = "later"
    assert not by_id(ls.toast_findings(t))["P2b-players-slot"][1]


def test_a_houseguest_voiced_before_their_batch_fails_p2c():  # ORW-1573
    t = good(); t[0]["text"] = say(A, B, D)
    r = by_id(ls.toast_findings(t))
    assert not r["P2c-no-early-toast"][1]


def test_chatter_by_a_houseguest_not_yet_released_is_not_an_early_toast():  # ORW-1573: the room is already full when the circle opens
    t = good(); t[0]["text"] = say(A, B) + "\nGUGuest Delta — Pass the glass over, would you?\nGUGuest Charlie — Hold on, I lost my seat."
    assert by_id(ls.toast_findings(t))["P2c-no-early-toast"][1]
    t = [turn("circle-0", [], "GUGuest Alpha — Hey, you made it.\nGUGuest Bravo — Good to see everyone.", "later")] + good()
    assert by_id(ls.toast_findings(t))["P2c-no-early-toast"][1]


def test_an_early_line_that_makes_a_toast_still_fails_p2c_even_among_chatter():
    t = good(); t[0]["text"] = say(A, B) + "\nGUGuest Delta — Pass the glass.\nGUGuest Charlie — Cheers, everyone, to the house!"
    assert not by_id(ls.toast_findings(t))["P2c-no-early-toast"][1]
    t = [turn("circle-0", [], "GUGuest Alpha — Hey.\nGUGuest Bravo — Let me raise my glass to this.", "later")] + good()
    assert not by_id(ls.toast_findings(t))["P2c-no-early-toast"][1]


def test_a_casual_cheers_is_not_a_toast():
    t = good(); t[0]["text"] = say(A, B) + "\nGUGuest Delta — Cheers, thanks for the seat."
    assert by_id(ls.toast_findings(t))["P2c-no-early-toast"][1]


def test_details_carry_no_name_or_reply_text():
    t = good(); t[0]["text"] = say(A, B, D); t[3]["text"] = say(A, C)
    for _, _, detail, _ in ls.toast_findings(t):
        assert "Guest" not in detail and "toast line" not in detail


def test_toast_fields_records_the_batch_and_marks_the_player():
    ent = {"stage": "toast", "toastRemaining": 3, "playerToast": "now", "speakers": [{"name": A}, {"name": "Me", "isPlayer": True}, {"name": "Host", "host": True}]}
    f = ls.toast_fields(ent)
    assert f == {"toast_batch": [A], "toast_player_in_batch": True, "toast_remaining": 3, "player_toast": "now"}
    assert ls.toast_fields({"stage": "entrances"}) == {} and ls.toast_fields(None) == {}


def test_entrances_can_stop_at_the_opened_circle():
    class E(ls.Engine):
        def __init__(self): super().__init__("http://engine.invalid", "t"); self.stage = "entrances"; self.n = 0
        def call(self, name, args=None):
            if name == "premiereIntros": return {"entrance": {"stage": self.stage}}
            if name == "advanceGame":
                self.n += 1; self.stage = "toast" if self.n >= 2 else "entrances"; return {"event": {}}
            return {}
    e = E(); e.entrances(stop_at="toast")
    assert e.stage == "toast" and e.n == 2
