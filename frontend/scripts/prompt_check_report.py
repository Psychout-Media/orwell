"""ORW-1476: run the prompt check over casting calls already recorded (llm-io.jsonl) and over a JSON list of photo prompts, with NO model call. Prints, per rule,
how many prompts hit before and after the repair. Reads files only; prints rule codes and counts, never a prompt's words.

    python scripts/prompt_check_report.py --llm-io data/llm-io.jsonl [--llm-io other.jsonl ...] [--prompts photo_prompts.json]

A call is a CASTING call when its first system message opens like a casting prompt (card writer, genesis, identity, photo brief, photo sheet); the same
call recorded in two files counts once (by a hash of its messages)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src import orwell_prompt_check as C  # noqa: E402

CASTING_OPENERS = ("You are a Big Brother CASTING PRODUCER", "You are a CASTING PRODUCER", "You are the CASTING DIRECTOR", "You are writing the persona bible",
                   "You write ONE photo brief", "You write the PHOTO SHEET", "You are a Big Brother CASTING PRODUCER assigning")


def casting_calls(paths):
    seen = set()
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                    msgs = (d.get("request") or {}).get("messages") or []
                except ValueError:
                    continue
                first = next((m.get("content") for m in msgs if m.get("role") == "system" and isinstance(m.get("content"), str)), "")
                if not first.startswith(CASTING_OPENERS):
                    continue
                key = (d.get("ts"), hashlib.sha256(json.dumps(msgs, sort_keys=True).encode()).hexdigest())
                if key in seen:
                    continue
                seen.add(key)
                yield msgs


def tally(items, check, repair):
    before, after, n = Counter(), Counter(), 0
    hit_before = hit_after = 0
    for it in items:
        n += 1
        hits = check(it)
        before.update(h.code for h in hits)
        hit_before += bool(hits)
        if hits:
            left = check(repair(it))
            after.update(h.code for h in left)
            hit_after += bool(left)
    return n, hit_before, hit_after, before, after


def show(title, res):
    n, hb, ha, before, after = res
    print(f"{title}: {n} prompts; with a contradiction before {hb}, after repair {ha}")
    for code in sorted(set(before) | set(after)):
        print(f"  {code}: before {before[code]}, after {after[code]}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm-io", action="append", default=[])
    ap.add_argument("--prompts", help="JSON list of {prompt: ...} photo prompts")
    a = ap.parse_args(argv)
    if a.llm_io:
        show("recorded casting calls", tally(casting_calls(a.llm_io), C.check_messages, C.repair_messages))
    if a.prompts:
        rows = json.load(open(a.prompts, encoding="utf-8"))
        show("photo prompts", tally((r["prompt"] for r in rows), C.check_text, C.repair_text))


if __name__ == "__main__":
    main()
