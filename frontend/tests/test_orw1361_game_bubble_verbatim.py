"""ORW-1361 - in the game build the browser renders exactly what the server delivered.

Rules written for general chat (plain-text thinking fold, live thinking hold, reasoning-line scrub, restated-reply collapse,
machinery / real-world sentence scrubs, the scrubbed Copy/read-aloud cache) must not run on game narration. The same lines in
a non-game bubble behave as before; explicit think markup folds in both. All lines here are invented.
"""
import json
import os
import shutil
import subprocess

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_JS = os.path.join(FRONTEND, "static", "js")
HARNESS = os.path.join(FRONTEND, "tests", "js", "orw1361_game_verbatim_harness.mjs")
_NODE = shutil.which("node")

CASES = {
    "r21_you_walk": "They are huddled by the pool. You walk over and Dana looks up.\n\nYo, Kai says, grab a towel.",
    "r21_question": "The question hangs in the air.\n\nYes, Dana says at last, and looks away.",
    "r21_hear": "I can hear the dishwasher running from here.\n\nWhat Kai does next surprises you.",
    "r21_inline": "The question lands hard. Hey, Marcus says, you okay?",
    "r21_will": "I will not forget this, Dana whispers. Good luck out there.",
    "r23_looking": "Looking at Dana, you can tell she is lying.\n\nKai pours another coffee.",
    "r23_based": "Based on the way Dana avoids your eyes, she knows more than she says.",
    "r23_okay": "Okay, so here is the plan, Dana whispers. Keep your voice down.",
    "r23_ill": "I'll admit the pool looks inviting at this hour.\n\nDana waves you over.",
    "r23_now": "Now, I could tell you what Kai is thinking, but you would not believe me.\n\nHe shrugs.",
    "r23_app": "The app on Marcus's phone buzzes twice.\n\nHe silences it.",
    "r24_fox": "Dana turns on the Fox channel for background noise.",
    "r24_season": "Marcus says the finale is Season 2 all over again.",
    "r24_chen": "Mrs. Chen from next door waves at the camera.",
    "r25_restated": "@[Dana] You said you would vote with me and now you are telling me you changed your mind.\n\n@[Kai] I did not change my mind.\n\n@[Dana] You said you would vote with me and now you are telling me something else entirely, Kai.",
}
# a phrase from the LAST paragraph and one from the FIRST, per case: both must be on screen in the game build
MUST_SHOW = {
    "r21_you_walk": ["They are huddled by the pool", "grab a towel"],
    "r21_question": ["The question hangs in the air", "Dana says at last"],
    "r21_hear": ["dishwasher running", "What Kai does next"],
    "r21_inline": ["The question lands hard", "you okay"],
    "r21_will": ["I will not forget this", "Good luck out there"],
    "r23_looking": ["Looking at Dana", "Kai pours another coffee"],
    "r23_based": ["Based on the way Dana avoids your eyes"],
    "r23_okay": ["Okay, so here is the plan", "Keep your voice down"],
    "r23_ill": ["I'll admit the pool", "Dana waves you over"],
    "r23_now": ["Now, I could tell you", "He shrugs"],
    "r23_app": ["The app on Marcus", "He silences it"],
    "r24_fox": ["Fox channel"],
    "r24_season": ["Season 2 all over again"],
    "r24_chen": ["Mrs. Chen from next door"],
    "r25_restated": ["telling me something else entirely"],
}


def _render(tmp_path_factory, mode, cases):
    d = tmp_path_factory.mktemp("orw1361" + mode)
    for name in ("markdown", "markdown.js", "emojiShortcodes.js", "frameBatch.js"):
        src = os.path.join(STATIC_JS, name)
        if not os.path.exists(src):
            continue
        if os.path.isdir(src):
            shutil.copytree(src, d / name)
        else:
            shutil.copy(src, d / name)
    md = (d / "markdown.js").read_text(encoding="utf-8")
    md = md.replace("import uiModule from './ui.js';", "const uiModule = { esc: (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\"/g, '&quot;') };")
    (d / "markdown.js").write_text(md, encoding="utf-8")
    (d / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    p = subprocess.run([_NODE, HARNESS, str(d), mode, json.dumps(cases)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


LABELLED = "Thinking Process: The user is asking about Dana. I should check the vote tallies before replying.\n\nHey, Dana says, you made it."
# review T / R4-D13: ONE table, run through the server's save-time split AND the browser; what is shown must be what is stored
LABEL_TABLE = {
    "rev1": "Thinking: that is all Kai does lately. Yes, Dana says, I noticed.",
    "rev2": "Thinking:\nDana frowns at the pool.\nHey, Kai says.",
    "rev3": "Thinking Process: Dana is lying about the vote.\n\nHey, Dana says, you made it.",
    "orig_h1_1": LABELLED,
    "one_paragraph": "Thinking: Dana is lying about the vote and Kai knows it.",
    "blank_line_narration": "Thinking: Kai checks the tallies.\n\nThe kitchen is quiet. Dana pours coffee.",
    "label_mid_text": "Dana frowns. Thinking: the vote is close.\n\nHey, Kai says.",
    "lower_case": "thinking: plan the beat.\n\nhey, Kai says, you made it.",
    "process_lower": "thinking process: plan the beat.\n\nYes, Kai says, I noticed.",
    "narrator_line": "Thinking it over, Dana shrugs.\n\nHey, Kai says.",
    "list_after": "Thinking: plan.\n\n1. Dana nods\n\n- Kai waits",
    "quoted_reply": "Thinking: draft reply.\n\n1. maybe\n\n* \"Hey Dana, you made it here at last.\"",
    "empty_think": "Thinking:\n\nHey, Dana says, you made it.",
    "leading_space": "  Thinking: plan it.\n\nHey, Kai says, hello there.",
    "three_paras": "Thinking: first thought.\n\nsecond thought here.\n\nThe door opens and Dana walks in.",
}
EXTRA = {
    **{"lt_" + k: v for k, v in LABEL_TABLE.items()},
    "labelled": LABELLED,
    "labelled_short": "Thinking: Dana is lying about the vote.\n\nHey, Dana says, you made it.",
    "think_markup": "<think>Planning the beat.</think>Dana waves you over to the pool.",
    "raw_id": "npc:7 - Dana waves you over.",
    "tool_tail": "Dana waves you over.</parameter>",
}


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    if not _NODE:
        pytest.skip("node not available")
    return _render(tmp_path_factory, "game", {**CASES, **EXTRA})


@pytest.fixture(scope="module")
def chat(tmp_path_factory):
    if not _NODE:
        pytest.skip("node not available")
    return _render(tmp_path_factory, "chat", {**CASES, **EXTRA})


@pytest.mark.parametrize("case", sorted(CASES))
def test_game_bubble_shows_every_delivered_word(game, case):
    r = game["render"][case]
    for phrase in MUST_SHOW[case]:
        assert phrase in r["text"], (case, phrase, r)
    assert not r["folded"], (case, r)


@pytest.mark.parametrize("case", sorted(CASES))
def test_game_copy_cache_is_the_delivered_text(game, case):
    assert game["persist"][case] == CASES[case]


def test_game_restatement_watch_never_asks_for_a_collapse(game):
    assert game["watch"] is False


def test_explicit_think_markup_still_folds_in_both(game, chat):
    for r in (game, chat):
        got = r["render"]["think_markup"]
        assert "Dana waves you over to the pool" in got["text"]
        assert got["folded"] is True


def test_game_still_redacts_raw_ids_and_tool_markup(game):
    assert "npc:" not in game["render"]["raw_id"]["text"]
    assert "Dana waves you over" in game["render"]["raw_id"]["text"]
    assert "npc:" not in game["persist"]["raw_id"]
    assert "parameter" not in game["render"]["tool_tail"]["text"]
    assert "Dana waves you over" in game["render"]["tool_tail"]["text"]


@pytest.mark.parametrize("case", ["r21_you_walk", "r21_question", "r21_hear", "r21_inline", "r21_will"])
def test_ordinary_chat_still_folds_plain_text_thinking(chat, case):
    # a general chat bubble keeps the plain-text thinking detection exactly as before
    assert chat["render"][case]["folded"] is True, chat["render"][case]


def test_chat_cache_unchanged(chat):
    assert chat["persist"]["r23_looking"] == CASES["r23_looking"]


def _src(name):
    with open(os.path.join(STATIC_JS, name), encoding="utf-8") as f:
        return f.read()


def test_live_thinking_hold_is_skipped_in_the_game_build():
    chat_js = _src("chat.js")
    assert "!isGameBuild() && markdownModule.startsWithReasoningPrefix" not in chat_js
    assert "isGameBuild() ? markdownModule.startsWithReasoningLabel" in chat_js, \
        "only an explicit label holds in the game build"


# ---- review S (H1-1 / R4-D1): an explicit reasoning LABEL opening the text still folds in the game build ----------------

@pytest.mark.parametrize("case", ["labelled", "labelled_short"])
def test_game_folds_an_explicit_reasoning_label(game, case):
    r = game["render"][case]
    assert r["folded"] is True, r
    assert "you made it" in r["text"]
    # the Copy cache holds the reply only, as the server stores it
    assert "Dana is lying" not in game["persist"][case] and "tallies" not in game["persist"][case]


def test_label_rule_is_pinned_to_the_servers():
    import re
    js = _src("markdown.js")
    m = re.search(r"const _GAME_REASONING_LABEL_RE = /(.+?)/(\w*);", js)
    assert m, "markdown.js must define _GAME_REASONING_LABEL_RE"
    py_src = open(os.path.join(FRONTEND, "routes", "chat_helpers.py"), encoding="utf-8").read()
    pm = re.search(r"_GAME_REASONING_LABEL_RE = re\.compile\(r'(.+?)', re\.IGNORECASE\)", py_src)
    assert pm, "server _GAME_REASONING_LABEL_RE not found"
    # the server matches at the start (re.match); the JS anchors with ^: the rest of the pattern must be identical
    assert m.group(1) == "^" + pm.group(1)
    assert "i" in m.group(2)
    # and they agree on invented cases
    py = re.compile(pm.group(1), re.IGNORECASE)
    for t in ["Thinking: x", "  thinking process : x", "THINKING PROCESS: x", "The thinking: x", "Thinking about it, Dana frowns.",
              "They are thinking: nothing", "Thinking Process x"]:
        assert bool(py.match(t)) == bool(re.compile(m.group(1), re.IGNORECASE).match(t)), t
    assert py.match("Thinking Process: x") and not py.match("Thinking about it, Dana frowns.")


def test_live_hold_uses_the_label_rule_in_the_game_build():
    chat_js = _src("chat.js")
    assert "isGameBuild() ? markdownModule.startsWithReasoningLabel(_trimmedRT) : markdownModule.startsWithReasoningPrefix(_trimmedRT)" in chat_js


# ---- review S (R4-D7): Copy after a reload equals Copy live ----------------------------------------------------------

def test_reload_copy_text_goes_through_the_live_persistence_function():
    r = _src("chatRenderer.js")
    assert "wrap.dataset.raw = role === 'assistant' ? markdownModule.scrubMachineryForPersistence(text) : text;" in r


def _norm(t):
    return " ".join((t or "").split())


@pytest.mark.parametrize("case", sorted(LABEL_TABLE))
def test_label_fold_shows_exactly_what_the_server_stores(game, case):
    import sys
    if FRONTEND not in sys.path:
        sys.path.insert(0, FRONTEND)
    from routes.chat_helpers import clean_thinking_for_save
    text = LABEL_TABLE[case]
    stored, _md = clean_thinking_for_save(text, None, game=True)
    r = game["render"]["lt_" + case]
    assert _norm(r["shown"]) == _norm(stored), (case, r["shown"], stored)
    assert _norm(game["persist"]["lt_" + case]) == _norm(stored), (case, game["persist"]["lt_" + case], stored)
    # when the server keeps the text whole, nothing is folded in the browser
    if _norm(stored) == _norm(text):
        assert r["folded"] is False, (case, r)

def test_label_table_is_not_vacuous(game):
    folded = [k for k in LABEL_TABLE if game["render"]["lt_" + k]["folded"]]
    whole = [k for k in LABEL_TABLE if not game["render"]["lt_" + k]["folded"]]
    assert len(folded) >= 4 and len(whole) >= 4, (folded, whole)
