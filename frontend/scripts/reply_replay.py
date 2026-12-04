#!/usr/bin/env python3
"""ORW-1366: replay the narrator's recorded text through CURRENT main's delivery path, per stage. READ-ONLY; AGGREGATES ONLY.

For each narrator call (data/llm-io.jsonl, same join as reply_loss_report.py) in a window, the model's text (think blocks removed) goes through this checkout's code:

  * stream   the live game stream path, delta by delta: the per-delta port in tests/_chunk_invariance.py, which CALLS the production helpers (leak and planning scrubs, refusal and
             fourth-wall screens, recital strip, asides, the speaker-turn seam, persisted round text, wellformed). The reply is split into word-sized deltas; it is also replayed
             whole, in 7-character and in 40-character pieces, and a call whose result depends on the split is counted (chunkDependent).
  * save     the stored text: the rounds the player was shown, joined, through `clean_thinking_for_save(game=True)` (the save's think and reasoning split).
  * reload   what a reload paints: the stored per-round texts through `_reconcile_round_texts` (the check at save) and `_round_join_exact`.
  * render   the browser: static/js/markdown.js `processWithThinking` in node, game build, tags removed. Skipped (renderRan false) when node is not on PATH.

Per stage it counts replies and characters lost (sentences of the stage's input missing from its output, as reply_loss_report.py measures), and, for the stream stage, the
characters the cut ledger names per rule; what no ledger line names is `unexplained`.

NOT REPLAYED: the rules that read the game board at that moment (scene breaker, outcome guard, presence and headcount walls, comp-repeat, role claim, zero-clock, chyron rail,
knowledge wall, confession and player-voice guards) and the one check with its rewrite. The trace does not keep the board, so they pass text through here. With --db the report
also compares, per reply, the model text with what was STORED on the build that ran then: text lost then and kept by this replay is counted under `boardRulesOrOneCheckNotReplayable`
(it was cut by something this replay does not run, or by a rule main has since changed). It is NOT evidence that main fixed it.

It prints ONE JSON line of counts and character totals. It NEVER prints, logs or writes any message text, name or id. The pipeline code runs against a fresh, empty scratch data
directory (ORWELL_DATA_DIR_FE, DATABASE_URL, the working directory), so it never reads or writes the box's settings, keys or stores; app.db is opened read-only (sqlite URI mode=ro); logging is switched off.

  python3 frontend/scripts/reply_replay.py --llm-io data/llm-io.jsonl [--db data/app.db] [--since 2026-12-01T00:00] [--until ...] [--limit N]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WORD = re.compile(r"[0-9a-z]+(?:'[0-9a-z]+)*")


def words(text: str) -> str:
    """The text as a lowercased run of words: what a reader sees once markdown is rendered. Emphasis markers, the spaces
    the tag strip leaves before punctuation and other punctuation drop out; every word stays."""
    return " " + " ".join(_WORD.findall((text or "").lower().replace("\u2019", "'"))) + " "


def lost_rendered(rl, model_texts, rendered: str) -> "tuple[int, int]":
    """(chars of the model's sentences whose words are missing from the rendered text, chars of those kept only once markup is
    ignored). The stored text is markdown and the rendered text is not, so `*a word*` -> `a word` is no loss."""
    have_exact, have_words = rl.norm(rendered), words(rendered)
    lost = markup = 0
    for s in rl.sentences("\n".join(model_texts)):
        if s in have_exact:
            continue
        w = words(s)
        if w.strip() and w in have_words:
            markup += len(s)
        else:
            lost += len(s)
    return lost, markup


SPLITS = ("words", "whole", "c7", "c40")
NOT_REPLAYED = ("scene-breaker", "outcome-guard", "presence-wall", "headcount-wall", "comp-repeat", "role-claim", "zero-clock", "chyron-rail", "knowledge-wall",
                "confession-guard", "player-voice", "one-check")

_NODE_RENDER = r"""
import { register } from 'node:module';
register('data:text/javascript,' + encodeURIComponent("export async function resolve(s, c, n) { if (/\\/ui\\.js$/.test(s)) return { url: 'data:text/javascript,export default {}', shortCircuit: true }; return n(s, c); }"));
const el = () => ({ classList: { contains: () => false, add() {}, remove() {} }, hasAttribute: (a) => a === 'data-game-build', setAttribute() {}, appendChild() {}, addEventListener() {},
  style: {}, querySelector: () => null, querySelectorAll: () => [] });
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.window = { location: { origin: 'http://localhost' }, addEventListener() {} };
globalThis.document = { body: el(), head: el(), documentElement: el(), createElement: () => ({ ...el(), innerHTML: '', content: { childNodes: [] } }), getElementById: () => null,
  addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
const m = await import(process.argv[2]);
let buf = '';
process.stdin.setEncoding('utf8');
for await (const c of process.stdin) buf += c;
const ent = { '&amp;': '&', '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#39;': "'", '&#x27;': "'", '&nbsp;': ' ' };
const out = JSON.parse(buf).map((t) => {
  try {
    return String(m.processWithThinking(t) || '').replace(/<[^>]*>/g, ' ').replace(/&(?:amp|lt|gt|quot|#39|#x27|nbsp);/g, (e) => ent[e]);
  } catch (e) { return null; }
});
process.stdout.write(JSON.stringify(out));
"""


def _load_report_helpers():
    import importlib.util
    spec = importlib.util.spec_from_file_location("reply_loss_report", os.path.join(FRONTEND, "scripts", "reply_loss_report.py"))
    rl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rl)
    return rl


def _isolate():
    """Point the app's data directory at an empty scratch dir BEFORE any app module is imported, and switch logging off (the cut ledger logs rule names; nothing here may print a line)."""
    scratch = tempfile.mkdtemp(prefix="reply-replay-")
    os.environ["ORWELL_DATA_DIR_FE"] = scratch
    os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(scratch, "app.db")  # the app's ORM database (default ./data/app.db, RELATIVE): never the box's
    os.environ["DATA_DIR"] = scratch
    os.chdir(scratch)  # any other relative "data/..." path the app's modules use lands in the scratch dir too
    import logging
    logging.disable(logging.CRITICAL)
    for p in (FRONTEND, os.path.join(FRONTEND, "tests")):
        if p not in sys.path:
            sys.path.insert(0, p)
    return scratch


def split(text: str, how: str) -> list:
    import re
    if how == "whole":
        return [text]
    if how == "words":
        return re.findall(r"\S+\s*|\s+", text)
    n = int(how[1:])
    return [text[i:i + n] for i in range(0, len(text), n)]


class Replayer:
    def __init__(self, render: bool = True):
        import _chunk_invariance as ci  # the per-delta port of the live loop (ORW-1366 / ORW-1370); it calls the production helpers
        from routes import chat_helpers as ch
        from src import guard_cuts
        from src import agent_loop as al
        self.ci, self.ch, self.gc = ci, ch, guard_cuts
        # The live loop passes the turn's owner to the two scrubs, so their cuts reach the ledger; the port passes none. Here they record under no owner (memory only, never logged).
        for name in ("_scrub_game_leak", "_scrub_inline_planning_leak"):
            real = getattr(al, name)
            if not getattr(real, "_replay_wrapped", False):
                def wrapped(*a, _real=real, **k):
                    k.setdefault("record_owner", None)
                    return _real(*a, **k)
                wrapped._replay_wrapped = True
                setattr(al, name, wrapped)
        self.node = shutil.which("node") if render else None

    def _ledger(self) -> dict:
        return {g: v["chars"] for g, v in self.gc.snapshot().items()}

    def stream(self, text: str):
        """(shown, stored round, {rule: chars} the ledger named, chunk dependent?) for one narrator call."""
        before = self._ledger()
        shown, stored = self.ci.run_round(split(text, "words"))
        after = self._ledger()
        named = {g: after[g] - before.get(g, 0) for g in after if after[g] - before.get(g, 0) > 0}
        dep = False
        for how in SPLITS[1:]:
            s2, r2 = self.ci.run_round(split(text, how))
            if " ".join(s2.split()) != " ".join(shown.split()) or " ".join(r2.split()) != " ".join(stored.split()):
                dep = True
        self.gc.take_turn_cuts(None)
        return shown, stored, named, dep

    def save(self, shown: str) -> str:
        content, _md = self.ch.clean_thinking_for_save(shown, {}, game=True)
        return content or ""

    def reload(self, content: str, rounds: list) -> "tuple[str, bool]":
        md = {"round_texts": list(rounds), "tool_events": [{}]}
        mismatch = self.ch._round_join_norm(rounds) != " ".join((content or "").split())
        self.ch._reconcile_round_texts(md, content, None)
        return self.ch._round_join_exact(md["round_texts"]), mismatch

    def render(self, texts: list):
        if not self.node or not texts:
            return None
        with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False) as f:
            f.write(_NODE_RENDER)
            prog = f.name
        try:
            p = subprocess.run([self.node, prog, os.path.join(FRONTEND, "static", "js", "markdown.js")], input=json.dumps(texts), capture_output=True, text=True, timeout=600)
            if p.returncode != 0:
                return None
            return json.loads(p.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        finally:
            os.unlink(prog)


def _stage():
    return {"replies": 0, "charsLost": 0}


def _add(stage: dict, n: int) -> None:
    if n > 0:
        stage["replies"] += 1
        stage["charsLost"] += n


def replay(llm_io: str, db: str | None = None, since: str | None = None, until: str | None = None, limit: int | None = None, render: bool = True) -> dict:
    rl = _load_report_helpers()
    llm_io, db = os.path.abspath(llm_io), (os.path.abspath(db) if db else None)
    cwd = os.getcwd()
    scratch = _isolate()
    try:
        return _replay(rl, Replayer(render=render), llm_io, db, since, until, limit)
    finally:
        os.chdir(cwd)
        shutil.rmtree(scratch, ignore_errors=True)


def _replay(rl, rp, llm_io, db, since, until, limit) -> dict:
    out = {"replies": 0, "narratorCalls": 0, "chunkDependentCalls": 0, "renderRan": False, "storedVsReloadMismatch": 0,
           "stages": {"stream": {**_stage(), "ledgerCharsByRule": {}, "charsUnexplained": 0, "repliesUnexplained": 0},
                      "save": _stage(), "reload": _stage(), "render": {**_stage(), "markupOnlyChars": 0}},
           "endToEnd": _stage(), "notReplayed": list(NOT_REPLAYED), "join": {}}
    if db:
        items, stored_then = [], []
        for r in rl.iter_replies(db, llm_io, since, until, out["join"]):
            if r["model"]:
                items.append(r["model"])
                stored_then.append(r["stored"])
        out["buildThen"] = {"repliesLosingText": 0, "charsLost": 0, "boardRulesOrOneCheckNotReplayable": 0, "repliesNotReplayable": 0,
                            "lostOnMainReplayNotThen": 0, "repliesLostOnMainReplayNotThen": 0, "label": "lost on the build then, kept by this replay: board rules or the one check, not replayable (never 'fixed')"}
    else:
        calls = rl.load_model_calls(llm_io, rl._ms(since), rl._ms(until), out["join"])
        items = [[t] for own in sorted(calls) for _ts, t in calls[own]]
        stored_then = None
    if limit:
        items = items[:limit]
        stored_then = stored_then[:limit] if stored_then is not None else None
    finals = []
    for k, model in enumerate(items):
        out["replies"] += 1
        shown_rounds, stored_rounds = [], []
        st = out["stages"]["stream"]
        lost_stream = named_total = 0
        for text in model:
            out["narratorCalls"] += 1
            shown, stored, named, dep = rp.stream(text)
            out["chunkDependentCalls"] += int(dep)
            shown_rounds.append(shown.strip())
            stored_rounds.append(stored)
            lost_stream += rl.lost_chars([text], shown)
            for g, n in named.items():
                st["ledgerCharsByRule"][g] = st["ledgerCharsByRule"].get(g, 0) + n
                named_total += n
        _add(st, lost_stream)
        if lost_stream > named_total:
            st["charsUnexplained"] += lost_stream - named_total
            st["repliesUnexplained"] += 1
        shown_reply = "\n\n".join(s for s in shown_rounds if s)
        content = rp.save(shown_reply)
        _add(out["stages"]["save"], rl.lost_chars([shown_reply], content))
        reloaded, mismatch = rp.reload(content, stored_rounds)
        out["storedVsReloadMismatch"] += int(mismatch)
        _add(out["stages"]["reload"], rl.lost_chars([content], reloaded))
        finals.append((model, content))
    rendered = rp.render([c for _m, c in finals])
    out["renderRan"] = rendered is not None
    for k, (model, content) in enumerate(finals):
        final = content
        if rendered is not None and rendered[k] is not None:
            lost, markup = lost_rendered(rl, [content], rendered[k])
            _add(out["stages"]["render"], lost)
            out["stages"]["render"]["markupOnlyChars"] += markup
            final = rendered[k]
        main_lost = lost_rendered(rl, model, final)[0]
        _add(out["endToEnd"], main_lost)
        if stored_then is not None:
            bt = out["buildThen"]
            then_lost = rl.sentences("\n".join(model))
            # the stored text then is markdown, the final text on main is rendered: compare words, so markup alone is never a loss
            have_then, have_main = words(stored_then[k]), words(final)
            kept_then = [words(s) in have_then for s in then_lost]
            kept_main = [words(s) in have_main for s in then_lost]
            lt = sum(len(s) for s, t in zip(then_lost, kept_then) if not t)
            if lt:
                bt["repliesLosingText"] += 1
                bt["charsLost"] += lt
            nr = sum(len(s) for s, t, m in zip(then_lost, kept_then, kept_main) if not t and m)
            if nr:
                bt["repliesNotReplayable"] += 1
                bt["boardRulesOrOneCheckNotReplayable"] += nr
            ln = sum(len(s) for s, t, m in zip(then_lost, kept_then, kept_main) if t and not m)
            if ln:
                bt["repliesLostOnMainReplayNotThen"] += 1
                bt["lostOnMainReplayNotThen"] += ln
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--llm-io", required=True)
    ap.add_argument("--db")
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args(argv)
    res = replay(a.llm_io, a.db, a.since, a.until, a.limit, render=not a.no_render)
    sys.stdout.write("REPLYREPLAY " + json.dumps(res, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
