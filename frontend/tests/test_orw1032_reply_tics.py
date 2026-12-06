"""ORW-1032 (a): a deterministic count of the short phrases the shown replies reuse. Invented text only; no model, no prompt change."""
import importlib

rt = importlib.import_module("src.reply_tics")


def test_a_phrase_reused_across_replies_is_counted_once_per_reply():
    replies = ["The first one says it flat, says it flat again."] + ["She says it flat and walks off."] * 3 + ["Reply %d is about something else entirely." % i for i in range(6)]
    got = rt.repeated_phrases(replies, 3)
    top = next(r for r in got if r["phrase"] == "says it flat")
    assert top["replies"] == 4 and top["share"] == round(4 / 10, 3)   # the first reply says it twice and still counts once


def test_glue_only_phrases_and_rare_phrases_are_not_reported():
    replies = ["and then he was in the kitchen"] * 6 + ["a lone phrase appears once"]
    got = {r["phrase"] for r in rt.repeated_phrases(replies, 3)}
    assert "and then he" not in got
    assert "lone phrase appears" not in got
    assert "in the kitchen" in got       # "kitchen" is content, so this window is a finding


def test_a_repeated_sentence_gives_one_row_per_window_and_the_top_cap_holds():
    replies = ["he keeps his arms crossed tight"] * 5
    got = rt.repeated_phrases(replies, 3)
    assert {r["phrase"] for r in got} == {"he keeps his", "keeps his arms", "his arms crossed", "arms crossed tight"}
    assert all(r["replies"] == 5 and r["share"] == 1.0 for r in got)
    assert len(rt.repeated_phrases(["w%d x%d y%d z" % (i, i, i) for i in range(1)] * 5, 3, top=1)) == 1


def test_empty_and_odd_input_is_safe_and_the_report_has_both_windows():
    assert rt.repeated_phrases([], 3) == [] and rt.repeated_phrases([None, 5, "  "], 3) == []
    r = rt.tic_report(["says it flat"] * 5)
    assert r["replies"] == 5 and r["threeWord"][0]["phrase"] == "says it flat" and r["fourWord"] == []


def test_the_admin_status_carries_the_section():
    import inspect
    from routes import admin_health_routes as ah
    assert '"replyTics": _reply_tics_section(user)' in inspect.getsource(ah)
    assert ah._reply_tics_section("nobody-here") is None or isinstance(ah._reply_tics_section("nobody-here"), dict)
