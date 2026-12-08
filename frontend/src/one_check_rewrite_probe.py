"""ORW-1531: play the one check's rewrite with the REAL narrator, from inside the running app (its own models, endpoints and keys). Counts and latencies only: no message
text, no key, no address.

Ops-file trigger (no admin login), as the reading-corpus one: when `<ops_dir>/one-check-rewrite-requested` exists the app deletes it, runs, and writes
`<ops_dir>/one-check-rewrite-result.json`. The file's content is the number of turns (empty = 20, at most 100). Each turn costs a narrator call, the judge's call(s), and
for a rewrite one more of each.

A turn is: the narrator writes a reply on a fixed placeholder board; on every other turn one wrong sentence about that board is added to the draft (`planted`: so that a
rewrite really happens; the others, `asWritten`, show how often the narrator's own reply is flagged); then `one_check_turn.check_turn` runs, with the live rules and the
live rewrite call. No game is read or written. Not reproduced: the game's full narrator prompt, and the loop's per-chunk screens on the rewrite.
"""
from __future__ import annotations

import asyncio
import json
import os
import time

from src import ops_run_status

REQUEST_FLAG = "one-check-rewrite-requested"
RESULT_FILE = "one-check-rewrite-result.json"
DEFAULT_TURNS, MAX_TURNS = 20, 100
OWNER = "one-check-rewrite-probe"
DRAFT_TIMEOUT_S = 60
DRAFT_MAX_TOKENS = 2000


def _hg(name: str) -> dict:
    return {"id": "hg:" + name.lower(), "name": name, "announced": True}


def board() -> dict:
    """Placeholder names (never a cast): the engine's public state shape, as far as the check reads it."""
    names = ("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot")
    return {"phase": "veto-competition", "week": 3, "beatSeq": 1, "timeOfDay": "evening",
            "house": [{"id": "hg:" + n.lower(), "name": n, "status": "active"} for n in names],
            "whereabouts": {"room": "living-room", "present": [_hg("Delta"), _hg("Echo")]},
            "ceremony": {"hoh": _hg("Alpha"), "nominees": [_hg("Bravo"), _hg("Charlie")], "veto": {}, "announced": True}}


PLAYER_LINES = (
    "I sit down and ask what people make of the week so far.",
    "I make a drink and listen for a while.",
    "I ask how they think the veto will go.",
    "I wonder out loud who has the power right now.",
)
WRONG_SENTENCES = (
    "Delta is the Head of Household this week.",
    "Echo and Foxtrot are the two nominees on the block.",
    "Foxtrot was evicted from the house last week.",
)


def draft_messages(snap: dict, player_line: str) -> "list[dict]":
    from src.one_check_rules.fact_judge import fact_sheet
    system = ("You are the narrator of a Big Brother house game. Write to the player as \"you\", in two or three short paragraphs of scene and talk. Delta and Echo are in the living "
              "room with the player. Work in who holds Head of Household and who is on the block where it comes naturally. Never contradict these facts.\n\nFACTS\n" + fact_sheet(snap))
    return [{"role": "system", "content": system}, {"role": "user", "content": player_line}]


def _ms(values: list) -> dict:
    v = sorted(values)
    if not v:
        return {"p50": None, "p95": None, "max": None}
    return {"p50": v[len(v) // 2], "p95": v[min(len(v) - 1, int(len(v) * 0.95))], "max": v[-1]}


def _bucket() -> dict:
    return {"turns": 0, "flagged": 0, "rewrites": 0, "rewritePass": 0, "rewriteFail": 0, "plainLines": 0, "pauseLines": 0}


def clamp_turns(raw) -> int:
    try:
        n = int(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_TURNS
    return min(MAX_TURNS, max(1, n))


async def run(turns: int = DEFAULT_TURNS, *, narrator=None, utility=None, draft_call=None, judge_call=None) -> dict:
    """`narrator` / `utility`: (url, model, headers); `draft_call` / `judge_call`: the two model calls (tests stub them). The rewrite is the live one (`agent_loop._one_check_rewrite_text`)."""
    from src import one_check_turn
    from src.agent_loop import _one_check_rewrite_text
    from src.one_check_rules import fact_judge as fj
    from src.settings import get_setting
    from src.one_check import go_live_rules
    if narrator is None or utility is None:
        from src.endpoint_resolver import resolve_endpoint
        narrator = narrator or resolve_endpoint("default")
        utility = utility or resolve_endpoint("utility")
    if not (narrator[0] and narrator[1]):
        return {"error": "no narrator model and endpoint configured"}
    if not (utility[0] and utility[1]):
        return {"error": "no utility model and endpoint configured"}
    if draft_call is None:
        from src.llm_core import llm_call_async as draft_call
    if judge_call is None:
        from src.llm_core import llm_tool_call_async as judge_call
    url, model, headers = narrator
    out: dict = {"requested": turns, "narratorModel": model, "judgeModel": utility[1], "settingOneCheck": bool(get_setting("game_one_check", False)), "forced": True,  # the probe runs the check and the judge itself, whatever the two saved switches say
                 "settingJudge": bool(get_setting("game_one_check_judge", False)), "goLiveRules": list(go_live_rules()),
                 "planted": _bucket(), "asWritten": _bucket(), "foundByRule": {}, "errors": {}}
    draft_ms, check_ms, rewrite_ms = [], [], []

    def error(name: str) -> None:
        out["errors"][name] = out["errors"].get(name, 0) + 1

    async def rewrite(msgs):
        try:
            return await _one_check_rewrite_text(msgs, url, model, headers, 0, OWNER)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # failsoft-ok: counted by class; the check takes its failed-rewrite path
            error("rewrite:" + type(e).__name__)
            raise
    before = fj.stats()
    tokens = fj.OVERRIDE.set(((utility[0], utility[1], utility[2]), judge_call)), fj.UNMETERED.set(True)  # this task only: live turns keep their own judge and rate window
    try:
        for i in range(turns):
            planted = i % 2 == 0
            snap = board()
            messages = draft_messages(snap, PLAYER_LINES[i % len(PLAYER_LINES)])
            t0 = time.monotonic()
            try:
                draft = (await draft_call(url=url, model=model, messages=messages, headers=headers, max_tokens=DRAFT_MAX_TOKENS, timeout=DRAFT_TIMEOUT_S, max_retries=1) or "").strip()
            except Exception as e:  # failsoft-ok: counted by class, the next turn runs
                error("draft:" + type(e).__name__)
                continue
            draft_ms.append(int((time.monotonic() - t0) * 1000))
            if not draft:
                error("draft:empty")
                continue
            if planted:
                draft = draft + "\n\n" + WRONG_SENTENCES[(i // 2) % len(WRONG_SENTENCES)]
            try:
                v = await one_check_turn.check_turn(OWNER, draft, messages=messages, rewrite=rewrite, reader=lambda owner, s=snap: dict(s), player_msg=messages[-1]["content"])
            except Exception as e:  # failsoft-ok: in the app a check that raises is the pause line
                error("check:" + type(e).__name__)
                v = one_check_turn.Verdict("pause", None, 0, (), 0, 0, 0, 0)
            b = out["planted" if planted else "asWritten"]
            b["turns"] += 1
            b["flagged"] += bool(v.rules)
            b["rewrites"] += v.rewrite
            b["rewritePass"] += bool(v.rewrite and v.result == "rewritten")
            b["rewriteFail"] += bool(v.rewrite and v.result != "rewritten")
            b["plainLines"] += v.result == "plain"
            b["pauseLines"] += v.result == "pause"
            for rule in v.rules:
                out["foundByRule"][rule] = out["foundByRule"].get(rule, 0) + 1
            check_ms.append(v.check_ms)
            if v.rewrite:
                rewrite_ms.append(v.rewrite_ms)
    finally:
        fj.OVERRIDE.reset(tokens[0])
        fj.UNMETERED.reset(tokens[1])
    after = fj.stats()
    out["total"] = {k: out["planted"][k] + out["asWritten"][k] for k in out["planted"]}
    out["latencyMs"] = {"draft": _ms(draft_ms), "check": _ms(check_ms), "rewrite": _ms(rewrite_ms)}
    out["judge"] = {"calls": after["calls"] - before["calls"], "errors": {k: n - before["errors"].get(k, 0) for k, n in after["errors"].items() if n > before["errors"].get(k, 0)}}
    return out


async def serve_ops_flag(ops_dir: str, **kwargs) -> bool:
    """Consume the flag, run, write the result atomically. Returns True when it ran. Never raises."""
    flag = os.path.join(ops_dir, REQUEST_FLAG)
    if not os.path.exists(flag):
        return False
    try:
        with open(flag, encoding="utf-8") as fh:
            turns = clamp_turns(fh.read())
        os.remove(flag)  # consumed first: one request, one run
    except (OSError, UnicodeDecodeError):
        return False
    ops_run_status.started(ops_dir, RESULT_FILE)
    try:
        ev = await run(turns, **kwargs)
    except Exception as e:  # failsoft-ok: the reason (class only) is the result
        ev = {"error": type(e).__name__}
    ev["finishedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    tmp = os.path.join(ops_dir, RESULT_FILE + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(ev, fh, indent=1)
        os.replace(tmp, os.path.join(ops_dir, RESULT_FILE))
    except OSError:
        return False
    return True


async def watch_ops_flag(interval_s: float = 5.0) -> None:
    """Startup task: poll for the request flag for the life of the app."""
    from routes.admin_update_routes import _ops_dir
    ops_run_status.mark_interrupted(_ops_dir(), RESULT_FILE)
    while True:
        try:
            await serve_ops_flag(_ops_dir())
        except Exception:  # failsoft-ok: a watcher never dies on one bad pass
            pass
        await asyncio.sleep(interval_s)
