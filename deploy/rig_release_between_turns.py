#!/usr/bin/env python3
"""deploy/rig_release_between_turns.py: the ORW-406 "done means" rig, release lands BETWEEN two turns.

A game is played one turn, the engine is restarted the way an update restarts it (graceful stop, start on the same save), and the rig checks what the player would feel:
  1. the gap: seconds from the stop to the first answered request (budget `--max-gap`, default 10: the page rides through up to about 10 s with no banner);
  2. nothing lost: the board is exactly as it was (beatSeq, day, phase, the pending decision);
  3. nothing doubled: the SAME message id sent again is refused as a duplicate and moves nothing (the at-most-once memory survived the swap: ORW-399);
  4. the first turn after the swap answers within `--max-first-turn` seconds (default 3) and moves the board by exactly one message.
It plays no model and spends nothing: only the engine's own tools.

Two modes:
  local (default)    spawns `node dist/main.js` (build first: `npm run build`) on a free port with a throwaway save dir, restarts it itself.
  against a box      set ORWELL_RIG_ENGINE_URL (the engine base URL), ORWELL_RIG_TOKEN (its player token) and ORWELL_RIG_RESTART_CMD (a shell command that performs the release, for example the updater
                     in its between-turns mode); nothing is spawned. Use a THROWAWAY game on the box.
The mid-turn half of the card ("requested mid-turn, it waits for the turn to finish") is the host updater's wait (deploy/orwell-live-game.sh) and needs the real box; this rig does not cover it.

Exit 0 and a final `RIG OK` line on success; any gap prints `FAIL: ...` and exits 1.
"""
import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Rig:
    def __init__(self, base: str, token: str):
        self.base = base.rstrip("/")
        self.token = token

    def call(self, name: str, args: dict | None = None, timeout: float = 30):
        req = urllib.request.Request(
            f"{self.base}/player/call", data=json.dumps({"name": name, "args": args or {}}).encode(),
            headers={"content-type": "application/json", **({"authorization": f"Bearer {self.token}"} if self.token else {})}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode()).get("result")

    def healthy(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.base}/health", timeout=2) as r:
                return r.status == 200
        except (urllib.error.URLError, OSError):
            return False


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def board(rig: Rig) -> dict:
    """The parts of the board a release must not move."""
    st = rig.call("gameStatus") or {}
    adv_free = {k: st.get(k) for k in ("phase", "dayNumber", "timeOfDay", "week", "pending")}
    return {"beatSeq": st.get("beatSeq"), **adv_free}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-gap", type=float, default=10.0)
    ap.add_argument("--max-first-turn", type=float, default=3.0)
    ap.add_argument("--turns-before", type=int, default=3, help="player messages played before the release")
    a = ap.parse_args()

    remote_url = os.environ.get("ORWELL_RIG_ENGINE_URL")
    token = os.environ.get("ORWELL_RIG_TOKEN", "rig-token")
    proc = None
    data_dir = None
    port = None

    def start_local() -> subprocess.Popen:
        env = {**os.environ, "ORWELL_ENGINE_PORT": str(port), "ORWELL_DATA_DIR": data_dir, "ORWELL_ENGINE_TOKEN": token, "ORWELL_EMBEDDINGS": ""}
        return subprocess.Popen(["node", os.path.join(ROOT, "dist", "main.js")], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wait_healthy(rig: Rig, limit: float = 60.0) -> float:
        t0 = time.monotonic()
        while time.monotonic() - t0 < limit:
            if rig.healthy():
                return time.monotonic()
            time.sleep(0.05)
        raise RuntimeError(f"the engine did not answer within {limit:.0f}s")

    try:
        if remote_url:
            rig = Rig(remote_url, token)
        else:
            if not os.path.exists(os.path.join(ROOT, "dist", "main.js")):
                print("FAIL: dist/main.js missing: run `npm run build` first")
                return 1
            data_dir = tempfile.mkdtemp(prefix="orwell-rig-")
            port = free_port()
            proc = start_local()
            rig = Rig(f"http://127.0.0.1:{port}", token)
            wait_healthy(rig)

        rig.call("createCharacter", {"playerName": "Rig", "seed": 7})
        for i in range(a.turns_before):
            r = rig.call("noteMessage", {"messageId": f"rig-before-{i}"})
            if not (r or {}).get("accepted"):
                print(f"FAIL: a first-time message was refused before the release: {r}")
                return 1
        before = board(rig)
        sent_id = "rig-last-before"
        first = rig.call("noteMessage", {"messageId": sent_id})
        before = board(rig)  # the board AFTER the last turn the player played
        print(f"before: {json.dumps(before, sort_keys=True)}")

        # the release
        t_stop = time.monotonic()
        if remote_url:
            cmd = os.environ.get("ORWELL_RIG_RESTART_CMD")
            if not cmd:
                print("FAIL: ORWELL_RIG_ENGINE_URL is set but ORWELL_RIG_RESTART_CMD is not")
                return 1
            subprocess.run(cmd, shell=True, check=True)
        else:
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=30)
            proc = start_local()
        t_up = wait_healthy(rig)
        gap = t_up - t_stop
        print(f"gap: {gap:.2f}s (budget {a.max_gap:.0f}s)")
        if gap > a.max_gap:
            print(f"FAIL: the engine was unreachable for {gap:.1f}s")
            return 1

        after = board(rig)
        print(f"after:  {json.dumps(after, sort_keys=True)}")
        if after != before:
            print("FAIL: the board moved across the release (a lost or replayed beat)")
            return 1

        dup = rig.call("noteMessage", {"messageId": sent_id}) or {}
        if dup.get("accepted") or board(rig) != before:
            print(f"FAIL: the same message id was applied twice after the release: {dup}")
            return 1
        print("duplicate: refused, board unmoved")

        t0 = time.monotonic()
        nxt = rig.call("noteMessage", {"messageId": "rig-first-after"}) or {}
        first_turn = time.monotonic() - t0
        print(f"first turn after: {first_turn:.2f}s (budget {a.max_first_turn:.0f}s)")
        if not nxt.get("accepted"):
            print(f"FAIL: the first message after the release was refused: {nxt}")
            return 1
        if first_turn > a.max_first_turn:
            print(f"FAIL: the first turn after the release took {first_turn:.1f}s")
            return 1
        moved = board(rig)
        if not isinstance(moved.get("beatSeq"), int) or moved["beatSeq"] != before["beatSeq"] + 1:
            print(f"FAIL: the first message after the release did not move the board by exactly one beat: {before.get('beatSeq')} -> {moved.get('beatSeq')}")
            return 1
        print("RIG OK")
        return 0
    except Exception as e:  # any transport gap is a rig failure, loudly
        print(f"FAIL: {type(e).__name__}: {e}")
        return 1
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if data_dir:
            shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
