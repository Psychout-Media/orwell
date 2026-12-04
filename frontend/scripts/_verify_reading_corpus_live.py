#!/usr/bin/env python3
"""ORW-1289: the corpus run (see src/reading_corpus_run.py). Prefer the admin route inside the running app (`POST /api/orwell/admin/reading-corpus`): the app has its model auth, a separate process may not.
Usage: cd frontend && python3 scripts/_verify_reading_corpus_live.py [--limit N]   (no key is read, passed or printed)."""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


async def main() -> int:
    from src.reading_corpus_run import run
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 0
    ev = await run(limit)
    print(json.dumps({k: v for k, v in ev.items() if k != "misses"}), f"misses={len(ev.get('misses', []))}")
    return 0 if ev.get("gatePass") else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
