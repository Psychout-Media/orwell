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


EXTRA = {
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
    assert "!isGameBuild() && markdownModule.startsWithReasoningPrefix(_trimmedRT)" in chat_js, \
        "the plain-text 'thinking in progress' hold must not run in the game build"
