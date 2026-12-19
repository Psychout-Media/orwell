"""ORW-1306 (PR 2): the "writing" place-holder of a held game reply - source pins and the copy.

The browser behaviour (appears on `held`, one whole reply replaces it, every exit path clears it, both windows alike) is
`test_orw1306_held_writing_browser.py`. Here: the new code is chrome only (it never touches the reply or reasoning buffers or the reply container, so reasoning
can never reach the public bubble through it), it adds no `orwell:gamechanged` dispatcher, leaves the stall watchdog and the send outbox alone, is gated on
the game build, clears on every exit path of the splice, and its copy is diegetic (no machinery words). Roles only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(FRONTEND, "static", "js")


def _read(name):
    with open(os.path.join(JS, name), encoding="utf-8") as fh:
        return fh.read()


def _fn(src, name):
    """The source of one top-level function (from its signature to the next top-level `function`/`export` line)."""
    m = re.search(r"^(?:export )?function " + re.escape(name) + r"\b.*?(?=^(?:export |function |// ── |let |const ))", src, re.S | re.M)
    assert m, f"{name} not found"
    return m.group(0)


def _strip_comments(src):
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?<!:)//[^\n]*", "", src)


SPLICE = _read("chatWsSplice.js")
HELPER = _read("heldWriting.js")
NEW_SPLICE_FNS = ("_wsShowWriting", "_wsMountWriting", "_wsCancelPendingWriting", "_wsClearWriting")

# the reply/reasoning buffers and the reply container (chat.js names and the splice's round fields), and the render seam that writes them
_BODY = re.compile(r"roundReplyText|roundReasoningText|roundText|accumulated|\.reply\b|\.reasoning\b|contentDiv|stream-content|live-reply-content|"
                   r"_renderLiveStream|innerHTML|insertAdjacentHTML|processWithThinking|_reveal")


def test_the_new_code_never_touches_the_body_buffers():
    for name in NEW_SPLICE_FNS:
        body = _strip_comments(_fn(SPLICE, name))
        hits = _BODY.findall(body)
        assert not hits, f"{name} touches the reply/reasoning text or its container: {hits}"
    helper = _strip_comments(HELPER)
    assert not _BODY.findall(helper), f"heldWriting.js touches the reply/reasoning text or its container: {_BODY.findall(helper)}"
    assert "textContent = text" in helper and "innerHTML" not in helper, "the copy is set as text, never as markup"
    assert not re.search(r"^import ", HELPER, re.M), "heldWriting.js is dependency-free"


def test_the_markers_return_before_the_delta_branch_and_reasoning_leaves_the_label_up():
    i_held = SPLICE.index("if (d.type === 'held') { _wsShowWriting(); _onWsChatFrame._afterHeldEnd = false; return; }")
    i_end = SPLICE.index("if (d.type === 'held_end') { _wsCancelPendingWriting(); _onWsChatFrame._afterHeldEnd = true; return; }")  # PR 3: held_end also marks the next delta as the whole reply
    i_delta = SPLICE.index("if (typeof d.delta === 'string')")
    assert i_held < i_delta and i_end < i_delta
    # the reply delta that follows held_end replaces it where the spinner used to go (clearing on held_end itself would leave an empty bubble between the two frames)
    assert "if (!d.thinking && (round._writing || _wsWritingTimer)) _wsClearWriting(round);" in SPLICE, "only the reply itself (not a reasoning delta) replaces the place-holder"


def test_every_exit_path_clears_it():
    reset = _fn(SPLICE, "_wsResetRound")
    assert "_wsClearWriting(r)" in reset, "the round's release (end of run, Stop, resync, refused send, new run) clears it"
    assert "_wsClearWriting(prior)" in _fn(SPLICE, "_wsPinRound"), "a new turn ends any earlier wait"
    frame = _fn(SPLICE, "_onWsChatFrame")
    assert "if (d.error || (typeof d.status === 'number' && d.status >= 400)) _wsClearWriting(_wsRound);" in frame, "an error frame clears it"
    assert "clearHeldWriting(document.getElementById('chat-history'))" in frame[frame.index("if (d.done)"):], "the end of the run sweeps the transcript"
    clear = _fn(SPLICE, "_wsClearWriting")
    assert "_wsCancelPendingWriting();" in clear and "clearTimeout(_wsWritingTimer)" in _fn(SPLICE, "_wsCancelPendingWriting"), "a pending (replay-deferred) mount is cancelled too"
    assert "round._writing = null" in clear
    # the Stop and resync paths release through _wsResetRound
    stop = _read("chatStop.js")
    assert "_wsResetRound();" in stop[stop.index("export function _releaseStoppedRound"):]
    assert "_wsResetRound();" in _fn(SPLICE, "_onWsResync")
    # the observer's in-flight signal never adds a spinner beside it
    assert "if (round && round._writing && round._writing.isConnected) { round._waited = true; return; }" in _fn(SPLICE, "_onWsRunInFlight")


def test_game_build_only_and_no_new_dispatchers_or_watchdog():
    show = _fn(SPLICE, "_wsShowWriting")
    assert "hasAttribute('data-game-build')" in show, "only in the game build"
    for src, name in ((HELPER, "heldWriting.js"), ("".join(_fn(SPLICE, n) for n in NEW_SPLICE_FNS), "the splice's new functions")):
        assert "orwell:gamechanged" not in src and "dispatchEvent" not in src, f"{name} dispatches an event (g15: exactly one dispatcher)"
        assert "_startStallWatchdog" not in src, f"{name} touches the disabled stall watchdog"
        assert "outbox" not in src.lower() and "sessionStorage" not in src, f"{name} touches the send outbox"
        assert "OrwellWindow" not in src and "orwellWindow" not in src, f"{name} involves the window kit"


def test_the_style_uses_existing_tokens_respects_reduced_motion_and_no_important():
    with open(os.path.join(FRONTEND, "static", "style.css"), encoding="utf-8") as fh:
        css = fh.read()
    start = css.index("/* ORW-1306:")
    block = css[start:css.index("/* Nudge the Tidy button", start)]
    assert "!important" not in block
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", block), "no colour of its own: the bubble's ink"
    assert "color: inherit" in block
    anim = block.index("animation:")
    media = block.index("@media (prefers-reduced-motion: no-preference)")
    assert media < anim, "the dots only move inside prefers-reduced-motion: no-preference"


def _node(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_the_copy_is_diegetic_and_phase_aware():
    mod = os.path.join(JS, "orwellToolBeats.js").replace("\\", "/")
    out = json.loads(_node(
        f"import {{ narratorWaitCopy }} from 'file://{mod}';\n"
        "process.stdout.write(JSON.stringify({ started: narratorWaitCopy('writing', true), casting: narratorWaitCopy('writing', false) }));\n"))
    assert out["started"] == "The story is taking shape"
    assert out["casting"] == "The producers are writing it up"
    for v in out.values():
        assert not re.search(r"check|judg|held|hold|model|\bai\b|generat|token|process|load", v, re.I), f"machinery word in the copy: {v!r}"
    assert "producer" not in out["started"].lower(), "a started season does not read as pre-game"


def test_every_harness_settle_check_reads_the_place_holder_as_waiting():
    """The mirror-hud CI gate (and every playtest-harness settle check) decides "A has settled" from the last reply bubble's text: a spinner frame or a
    short stub is a place-holder, real reply text is not. The "writing" place-holder is static, long text with no spinner frames, so without this rule
    `waitSettled` called A settled ('stable') while its reply was still held, and the HUD parity lag (B's push vs A's settle) read seconds too long
    (#4657's mirror-parity (hud) red: A "settled" at +8.7 s, the push landed at +11.5 s with the reply). Every such check must treat it as waiting."""
    harness = os.path.join(os.path.dirname(FRONTEND), "docs", "audits", "playtest-harness")
    rule = re.compile(r"ph\s*[:=]\s*(.*?)/\^\(thinking\|still\|generating\)/i")
    checked = []
    for name in sorted(os.listdir(harness)):
        if not name.endswith(".mjs"):
            continue
        with open(os.path.join(harness, name), encoding="utf-8") as fh:
            src = fh.read()
        for m in rule.finditer(src):
            checked.append(name)
            assert "[data-held-writing]" in m.group(1), f"{name}: its settle check does not treat the 'writing' place-holder as a place-holder"
    assert "mirrorlib.mjs" in checked and "mirror_live_parity.mjs" in checked and "mirror_toolturn_parity.mjs" in checked, checked
