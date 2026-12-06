"""ORW-1305 (TC-4.6, the part that ships now): the out-of-character scrubs stop matching ordinary words. "I'll call my mom tomorrow" (a houseguest), a houseguest named or called Fox / ABC / Bravo, an "assistant manager"
and "Season 2 of my life" all pass; a real leak ("I'll call the tool", "on Fox", "Season 25") is still cut. The Python stream scrub and the JS render scrub agree case for case. Roles only."""
import json
import os
import shutil
import subprocess

import pytest

from src import agent_loop

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_NODE = shutil.which("node")

KEPT = [
    "Alpha laughs. \"I'll call my mom tomorrow.\" Bravo nods.",
    "Bravo is an assistant manager at a bank.",
    "As an assistant manager, Alpha knows spreadsheets.",
    "Season 2 of my life was rough, Alpha says.",
    "The fox on the lawn does not move.",
    "\"Bravo!\" she shouts, easy as ABC.",
    "Let me use my hands for this.",
]
CUT = [
    "I'll call the tool now.",
    "Let me use the engine for this.",
    "I'll call recordInteraction next.",
    "They watched it on Fox last night.",
    "Fox News is on.",
    "Season 25 of the show was better.",
    "I should advance the game.",
]


@pytest.mark.parametrize("text", KEPT)
def test_python_stream_scrub_keeps_ordinary_text(text):
    assert agent_loop._scrub_game_leak(text, game=True) == text


@pytest.mark.parametrize("text", CUT)
def test_python_stream_scrub_still_cuts_a_real_leak(text):
    assert agent_loop._scrub_game_leak(text, game=True).strip() == ""


_PROGRAM = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const grab = (start, end) => { const i = src.indexOf(start); return src.slice(i, src.indexOf(end, i) + end.length); };
const words = grab('const _GAME_TOOL_WORDS = [', '];');
const nounVerbs = grab('const _MACHINERY_NOUN_VERBS = ', ';\n');
const asideRe = grab('const _MACHINERY_ASIDE_RE = new RegExp(', ");\n");
const hostDecl = grab('const _REAL_HOST_SURNAMES = [', '];');
const netDecl = grab('const _REAL_NETWORKS = [', '];');
const ctxDecl = grab('const _REAL_NETWORK_CONTEXT_RE = new RegExp(', ');');
const denyDecl = grab('const _REAL_WORLD_DENY_RE = new RegExp(', ');');
const fnI = src.indexOf('export function scrubRealWorldDeny(');
const fn = src.slice(fnI, src.indexOf('export function', fnI + 1)).replace('export function ', 'function ');
const cases = JSON.parse(process.argv[2]);
const run = new Function('cases', words + '\n' + nounVerbs + '\n' + asideRe + '\n' + hostDecl + '\n' + netDecl + '\n' + ctxDecl + '\n' + denyDecl + '\n' + fn + '\n' +
  "return cases.map((c) => { const parts = c.split(/(?<=[.!?\\n])/); const keptM = parts.filter((p) => !_MACHINERY_ASIDE_RE.test(p)).join(''); return scrubRealWorldDeny(keptM).trim() === c.trim(); });");
console.log(JSON.stringify(run(cases)));
"""


def _js_kept(cases):
    r = subprocess.run([_NODE, "-e", _PROGRAM, "--", os.path.join(FRONTEND, "static", "js", "markdown.js"), json.dumps(cases)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-400:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(_NODE is None, reason="node not available")
def test_js_render_scrub_agrees_with_python_case_for_case():
    got = _js_kept(KEPT + CUT)
    assert got == [True] * len(KEPT) + [False] * len(CUT), dict(zip(KEPT + CUT, got))
