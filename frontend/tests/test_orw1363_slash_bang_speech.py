"""ORW-1363 (class ORW-1359, row 19): in the game build only an EXACT keep-set command is captured by the slash/bang handler.

Everything else that starts with "/" or "!" is the player's speech and is sent. Real `slashCommands.js` source, run in node
with its imports and the DOM stubbed (no browser). Roles only; the lines are invented.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(_NODE is None, reason="node not available")

_HARNESS = r"""
const fs = require('fs');
let src = fs.readFileSync(process.argv[1], 'utf8');
const game = process.argv[2] === '1';
src = src.replace(/^import .*$/mg, '').replace(/^export default .*$/mg, '').replace(/^export \{[^}]*\};?$/mg, '')
         .replace(/^export (async function|function|const|let)/mg, '$1');
const stub = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => '' : stub()), apply: () => stub() });
function el() {
  const e = { children: [], dataset: {}, className: '', style: {}, attrs: {}, textContent: '', onclick: null,
    appendChild(c) { this.children.push(c); return c; }, querySelectorAll: () => [], querySelector: () => null,
    setAttribute(k, v) { this.attrs[k] = v; }, remove() {}, addEventListener() {} };
  let html = '';
  Object.defineProperty(e, 'innerHTML', { get: () => html, set: (v) => { html = v; e.textContent = String(v).replace(/<[^>]*>/g, ''); } });
  return e;
}
const doc = { body: { dataset: { gameBuild: game ? '1' : '0' } }, getElementById: () => el(), addEventListener() {}, createElement: () => el() };
const fetched = [], persisted = [], added = [];
const fetchStub = async (url, opts) => {
  if (opts && opts.body) persisted.push(JSON.parse(opts.body)); else fetched.push(String(url));
  return { ok: false, json: async () => ({}) };
};
const chatRenderer = { addMessage: (role, text) => { added.push([role, text]); }, hideWelcomeScreen() {} };
const uiModule = { esc: (s) => String(s), scrollHistory() {}, copyToClipboard() {} };
const sessionModule = { getCurrentSessionId: () => 'sid' };
const body = src + '\nreturn { isCommand, handleSlashCommand, GAME_SLASH_KEEP };';
const f = new Function('window', 'document', 'Storage', 'uiModule', 'sessionModule', 'modelsModule', 'chatRenderer', 'spinnerModule',
  'themeModule', 'workspaceModule', 'settingsModule', 'DEFAULT_KEYBINDS', 'isGameBuild', 'fetch', body);
const m = f({}, doc, stub(), uiModule, sessionModule, stub(), chatRenderer, stub(), stub(), stub(), stub(), {}, () => game, fetchStub);
(async () => {
  const lines = JSON.parse(process.argv[3]);
  const out = [];
  for (const line of lines) {
    fetched.length = 0; persisted.length = 0; added.length = 0;
    const isCmd = m.isCommand(line);
    const handled = await m.handleSlashCommand(line);
    out.push({ line, isCmd, handled, fetched: fetched.slice(), persisted: persisted.slice(), added: added.slice() });
  }
  console.log(JSON.stringify({ keep: [...m.GAME_SLASH_KEEP], out }));
})();
"""


def _run(game, lines):
    p = os.path.join(FRONTEND, "static", "js", "slashCommands.js")
    res = subprocess.run([_NODE, "-e", _HARNESS, p, "1" if game else "0", json.dumps(lines)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-1500:]
    return json.loads(res.stdout.strip().splitlines()[-1])


# Ten invented player lines that open with "/" or "!" (some a near miss of a command name, some a known non-game command,
# one an alias of a game easter egg, one a skill-looking word) and must be SENT as speech in the game build.
SPEECH = [
    "/me crosses her arms and says nothing",
    "!!! what? you never said that",
    "/ no way, she did not",
    "/whisper to the houseguest: I trust you",
    "!stop, please, everyone just breathe",
    "/halp me with this vote",          # a near miss of /help: the old fuzzy path answered it locally
    "/sh we should all talk first",     # a known command outside the keep-set
    "/say we stick together tonight",   # an alias of a keep-set easter egg
    "!important, nobody tell the others",
    "/r you ok? you look pale",
]


def test_ten_slash_and_bang_lines_are_sent_as_speech_in_the_game_build():
    res = _run(True, SPEECH)
    assert len(res["out"]) == 10
    for r in res["out"]:
        assert r["isCmd"] is False, r["line"]
        assert r["handled"] is False, r["line"]
        assert r["fetched"] == [] and r["persisted"] == [] and r["added"] == [], (r["line"], r)


def test_every_keep_set_command_is_still_captured_in_the_game_build():
    keep = _run(True, [])["keep"]
    assert {"chats", "help", "theme", "flip"} <= set(keep)
    lines = [f"/{k}" for k in keep] + [f"!{k}" for k in keep] + ["/HELP", "/flip now"]
    for r in _run(True, lines)["out"]:
        assert r["isCmd"] is True, r["line"]


def test_a_captured_command_says_it_was_a_command_and_not_said_to_the_house():
    r = _run(True, ["/flip"])["out"][0]
    assert r["handled"] is True
    assert ["user", "/flip"] in r["added"]
    rows = [(p["role"], p["content"], (p.get("metadata") or {}).get("source")) for p in r["persisted"]]
    assert ("user", "/flip", "slash") in rows  # still slash chatter, still out of the narrator's context
    notes = [c for role, c, src in rows if role == "assistant" and "not said to the house" in c]
    assert notes and "command" in notes[0].lower()


def test_ordinary_chat_is_unchanged_fuzzy_hint_and_command_capture():
    res = _run(False, ["/halp", "/zzqqxxww shrugs", "!halp"])
    halp, me, bang = res["out"]
    assert halp["isCmd"] is True and halp["handled"] is True  # "Did you mean" still answers a near miss
    assert any("Did you mean" in p["content"] for p in halp["persisted"])
    assert me["isCmd"] is True and me["handled"] is False and me["fetched"]  # an unknown word: skill lookup still tried, then falls through
    assert bang["isCmd"] is True and bang["handled"] is False  # unchanged: "!" never fuzzy-captured
    assert _run(False, ["/me shrugs"])["out"][0]["handled"] is True  # the ordinary-chat fuzzy capture of "/me" is the old behaviour, kept
    assert all("not said to the house" not in p["content"] for r in res["out"] for p in r["persisted"])


def test_the_composer_asks_isCommand_before_it_sends():
    src = open(os.path.join(FRONTEND, "static", "js", "chat.js"), encoding="utf-8").read()
    assert re.search(r"if \(!_headless && isCommand\(msg\.trim\(\)\)\) \{\s*const handled = await handleSlashCommand", src)
