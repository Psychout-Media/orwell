#!/usr/bin/env python3
"""ORW-1475: the update switch. Moves the live game from the running front end + engine (OLD) to the new pair (NEW, started in standby beside it) at the first gap between turns.

Standard library only. Run as root by the updater (it writes the turn hold into the root-owned run dir); the tests run it as the test user against a private run dir.

  python3 deploy/orwell_switch.py --config switch.json        # config keys below; secrets come from the environment, never the file

What it does, in order (any failure before the point of no return puts everything back and leaves the old pair serving):
  1. preflight: NEW front end is a standby that has not failed; NEW engine is not the owner; OLD engine is the owner.
  2. NEW engine catches up to the saves on disk (repeatable, read only).
  3. waits for a GAP: OLD front end has no turn (nor its after-reply work) in flight and no cast was written in the last `cast_active_seconds`. Players are NOT held while it waits.
  4. holds new turns (the turn-hold file; the page waits and re-sends, nothing is dropped), re-checks the gap, and goes back to 3 if a turn or cast slipped in.
  5. the freeze: OLD engine quiesces (running calls finish and save, then it stops owning); NEW engine adopts (final catch-up, takes ownership); the promote flag is written; NEW front end runs its
     start-up work, takes the public socket from OLD (no refused connection) and OLD retires; the hold lifts.
  6. if the promotion fails: NEW engine quiesces, OLD engine adopts the games back, the hold lifts, and OLD serves as before.
The report it prints (JSON) carries the gap wait, the freeze (hold on to hold off) in milliseconds, and each step's time.
Admin secrets: ORWELL_SWITCH_OLD_ADMIN_TOKEN / ORWELL_SWITCH_NEW_ADMIN_TOKEN (default: ORWELL_ENGINE_ADMIN_TOKEN).
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Optional


class SwitchError(RuntimeError):
    pass


def _call(method: str, url: str, token: str = "", timeout: float = 15.0) -> Dict[str, Any]:
    req = urllib.request.Request(url, method=method, headers=({"authorization": f"Bearer {token}"} if token else {}), data=(b"" if method == "POST" else None))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}")
        except Exception:
            body = {}
        raise SwitchError(f"{method} {url.split('?')[0]} -> HTTP {e.code} {body}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise SwitchError(f"{method} {url.split('?')[0]} failed: {e}") from None


def _write_atomic(path: str, text: str) -> None:
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _quiet(fe_state: Dict[str, Any], cast_active_s: float) -> bool:
    """The gap: no turn (or after-reply work) running and no cast written lately. An unreadable report is never "quiet"."""
    if fe_state.get("turnsInFlight") != 0:
        return False
    age = fe_state.get("castActivityAgeS")
    return age is None or age >= cast_active_s


def perform_switch(cfg: Dict[str, Any], *, now: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                   log: Callable[[str], None] = lambda m: print(m, file=sys.stderr, flush=True)) -> Dict[str, Any]:
    old_eng, new_eng = cfg["old"]["engine_url"].rstrip("/"), cfg["new"]["engine_url"].rstrip("/")
    old_fe, new_fe = cfg["old"]["fe_url"].rstrip("/"), cfg["new"]["fe_url"].rstrip("/")
    run_dir = cfg["run_dir"]
    inst = cfg["new"]["instance"]
    old_tok = os.environ.get("ORWELL_SWITCH_OLD_ADMIN_TOKEN") or os.environ.get("ORWELL_ENGINE_ADMIN_TOKEN", "")
    new_tok = os.environ.get("ORWELL_SWITCH_NEW_ADMIN_TOKEN") or os.environ.get("ORWELL_ENGINE_ADMIN_TOKEN", "")
    cast_s = float(cfg.get("cast_active_seconds", 120))
    gap_timeout = float(cfg.get("gap_timeout_s", 3600))
    poll = float(cfg.get("poll_s", 0.05))
    hold_s = int(cfg.get("hold_seconds", 30))
    retry_ms = int(cfg.get("retry_ms", 500))
    takeover_timeout = float(cfg.get("takeover_timeout_s", 20))
    hold_file = os.path.join(run_dir, "turns-hold")
    promote_flag = os.path.join(run_dir, f"promote-{inst}")
    rep: Dict[str, Any] = {"ok": False, "steps": {}}
    t0 = now()

    def step(name: str, t: float) -> None:
        rep["steps"][name] = round((now() - t) * 1000)

    # 1. preflight
    t = now()
    ns = _call("GET", f"{new_fe}/api/admin/fe-state")
    if not ns.get("standby") or ns.get("failed"):
        raise SwitchError(f"the new front end is not a healthy standby: {ns}")
    oe = _call("GET", f"{old_eng}/ops/state", old_tok)
    ne = _call("GET", f"{new_eng}/ops/state", new_tok)
    if not oe.get("isOwner"):
        raise SwitchError("the old engine does not own the games; refusing to switch")
    if ne.get("isOwner"):
        raise SwitchError("the new engine already owns the games; nothing to switch")
    step("preflight", t)
    # 2. catch-up (the heavy part of the new engine's work, done while the old pair still serves)
    t = now()
    _call("POST", f"{new_eng}/ops/catchup", new_tok, 120)
    step("catchup", t)
    # 3 + 4. wait for the gap, hold, re-check
    t_gap = now()
    holds = 0
    while True:
        if now() - t_gap > gap_timeout:
            raise SwitchError(f"no gap within {gap_timeout:.0f} s (a turn or a cast kept running); nothing was changed")
        if not _quiet(_call("GET", f"{old_fe}/api/admin/fe-state"), cast_s):
            sleep(poll)
            continue
        _write_atomic(hold_file, f"until={time.time() + hold_s:.3f}\nretry_ms={retry_ms}\n")
        t_hold = now()
        holds += 1
        if _quiet(_call("GET", f"{old_fe}/api/admin/fe-state"), cast_s):
            break
        try:
            os.unlink(hold_file)      # something slipped in between the check and the hold: let it through and wait again
        except FileNotFoundError:
            pass
    rep["gapWaitMs"], rep["holdAttempts"] = round((t_hold - t_gap) * 1000), holds
    # 5. the freeze
    owner = "old"
    try:
        t = now()
        q = _call("POST", f"{old_eng}/ops/quiesce", old_tok, 30)
        if not q.get("ok"):
            raise SwitchError(f"old engine would not quiesce: {q}")
        step("quiesce", t)
        t = now()
        a = _call("POST", f"{new_eng}/ops/adopt", new_tok, 60)
        if not a.get("ok"):
            raise SwitchError(f"new engine would not adopt: {a}")
        owner = "new"
        step("adopt", t)
        t = now()
        _write_atomic(promote_flag, "")
        end = now() + takeover_timeout
        while True:
            st = _call("GET", f"{new_fe}/api/admin/fe-state")
            if st.get("failed"):
                raise SwitchError(f"the new front end failed to start its work: {st['failed']}")
            if st.get("activated") and st.get("tookPublic"):
                break
            if now() > end:
                raise SwitchError("the new front end did not take the public port in time")
            sleep(0.02)
        step("promote", t)
    except Exception as exc:
        log(f"switch failed ({exc}); putting the old pair back")
        try:
            os.unlink(promote_flag)
        except FileNotFoundError:
            pass
        try:
            if owner == "new":
                _call("POST", f"{new_eng}/ops/quiesce", new_tok, 30)
                _call("POST", f"{old_eng}/ops/adopt", old_tok, 60)
            else:
                _call("POST", f"{old_eng}/ops/resume", old_tok, 15)
        finally:
            try:
                os.unlink(hold_file)
            except FileNotFoundError:
                pass
        rep["error"] = str(exc)
        raise SwitchError(str(exc)) from exc
    try:
        os.unlink(hold_file)
    except FileNotFoundError:
        pass
    rep["freezeMs"] = round((now() - t_hold) * 1000)
    rep["totalMs"] = round((now() - t0) * 1000)
    rep["ok"] = True
    return rep


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    with open(a.config, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    try:
        rep = perform_switch(cfg)
    except SwitchError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
