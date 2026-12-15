#!/usr/bin/env python3
"""ORW-1475: the update switch. Moves the live game from the running engine + front end to a new pair, started beside them, at the first gap between turns.

  orwell_switch.py check  [--engine-sock S --fe-sock S]       are both units running the slot process and ready?
  orwell_switch.py switch --scope both|frontend [...]         do it; prints a JSON report; exit 0 done, 1 not done (the old pair keeps serving)

Run as root by orwell-update.sh (it writes the turn hold into the root-owned run dir). The units' slot processes (deploy/orwell_slot.py) start and stop the programs and
hold the secrets; this file only orders the steps. Standard library only.

  1. refuses before touching anything: a unit that is not ready, changed settings, too little memory for a second pair, or a save format / database change that needs a stop.
  2. starts the new engine (standby, reads the saves, writes nothing) and the new front end (standby, none of the once-only start-up work), and waits for both to be healthy.
  3. waits for a gap: no turn or its after-reply work, no background step, no cast written lately. Players are not held while it waits.
  4. holds new turns (the page waits and re-sends), re-checks, then: engine ownership moves and the new front end is promoted.
  5. checks the new pair by USE, while the old one is still there: the new engine plays a throwaway game and the new front end plays one turn (no model call). Only
     then does the new front end take the public socket and the hold lift. A failed or silent check hands back to the old pair (within about a minute).
  Any failure puts the old pair back; the caller then falls back to a restart.
"""
import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from typing import Any, Dict, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from orwell_slot import http_json, probe_host  # noqa: E402

ENGINE_SOCK = "/run/orwell-engine/control.sock"
FE_SOCK = "/run/orwell-frontend/control.sock"


class SwitchError(RuntimeError):
    pass


def ask(sock_path: str, cmd: str, timeout: float = 240.0) -> Dict[str, Any]:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(sock_path)
        s.sendall((json.dumps({"cmd": cmd}) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            got = s.recv(65536)
            if not got:
                break
            buf += got
        out = json.loads(buf)
    except (OSError, ValueError) as exc:
        raise SwitchError(f"{os.path.basename(os.path.dirname(sock_path))} did not answer '{cmd}': {type(exc).__name__}") from None
    finally:
        s.close()
    if not out.get("ok"):
        raise SwitchError(f"{cmd}: {out.get('error', 'refused')}")
    return out


def mem_available_kb(path: str = "/proc/meminfo") -> Optional[int]:
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return None


def needs_stop(app_dir: str, from_sha: str) -> Optional[str]:
    """Why this change cannot run beside the old build (a changed save format or a destructive database change), or None. An unreadable history is a reason."""
    def git(*args: str) -> str:
        r = subprocess.run(["git", "-C", app_dir, *args], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise SwitchError(f"cannot compare with the running commit ({args[0]} failed)")
        return r.stdout

    def snapshot_version(rev: str) -> str:
        m = re.search(r"SNAPSHOT_VERSION\s*=\s*(\d+)", git("show", f"{rev}:src/engine/sessionSnapshot.ts"))
        return m.group(1) if m else "?"

    try:
        if not from_sha:
            return "the commit the services are running is not recorded"
        old, new = snapshot_version(from_sha), snapshot_version("HEAD")
        if old != new:
            return f"the save format changes (version {old} to {new})"
        diff = git("diff", from_sha, "HEAD", "--", "frontend/core/database.py")
        if re.search(r"(?im)^\+(?!\+\+).*\b(DROP\s+(TABLE|COLUMN)|RENAME\s+(TO|COLUMN)|drop_all|drop_column)\b", diff):
            return "the database change drops or renames something the running build still reads"
    except (SwitchError, OSError, subprocess.SubprocessError) as exc:
        return str(exc)
    return None


def _write_atomic(path: str, text: str) -> None:
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(tmp, 0o644)   # the front end reads it as another user
    os.replace(tmp, path)


def _remove(path: str) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def quiet(state: Dict[str, Any], cast_active_s: float) -> bool:
    """The gap. An unreadable report is never quiet."""
    if state.get("turnsInFlight") != 0 or state.get("jobs") != 0:
        return False
    age = state.get("castActivityAgeS")
    return age is None or age >= cast_active_s


def ready(engine_sock: str, fe_sock: str) -> Dict[str, Dict[str, Any]]:
    out = {"engine": ask(engine_sock, "status", 10), "frontend": ask(fe_sock, "status", 10)}
    for name, st in out.items():
        if not st.get("ready"):
            raise SwitchError(f"the {name} is not ready")
        if st.get("standby") or st.get("switched"):
            raise SwitchError(f"the {name} is already in the middle of a switch")
    return out


def watch_first_turn(url: str, host: str, seconds: float, poll: float, *, sleep=time.sleep, now=time.monotonic) -> str:
    """ORW-1475: after the takeover, wait for the new front end's first real turn. "passed" it went through, "failed" the turn's generator raised (a fault in this build)
    or the front end stopped answering, "no-turn" nobody played within the time (nothing to judge: the pre-takeover checks stand)."""
    end, silent = now() + seconds, 0
    while now() < end:
        try:
            st = http_json("GET", f"{url}/api/admin/fe-state", host=host, timeout=5)
            silent = 0
        except (RuntimeError, OSError):
            st, silent = {}, silent + 1
            if silent >= 5:
                return "failed"
        first = (st.get("modelTurns") or {}).get("firstOutcome")
        if first == "ok":
            return "passed"
        if first == "failed":
            return "failed"
        sleep(max(poll, 0.5))
    return "no-turn"


def perform_switch(a: argparse.Namespace, *, sleep=time.sleep, now=time.monotonic, log=lambda m: print(f"    switch: {m}", file=sys.stderr, flush=True)) -> Dict[str, Any]:
    engine = a.scope == "both"
    host = probe_host(a.allowed_hosts or "")
    hold = os.path.join(a.run_dir, "turns-hold")
    report: Dict[str, Any] = {"ok": False, "scope": a.scope}

    units = ready(a.engine_sock, a.fe_sock)
    for name, st in units.items():
        if st.get("stale") and (engine or name == "frontend"):   # a front-end-only change leaves the engine as it runs
            raise SwitchError(f"the {name} unit's settings or slot program changed since it started: only a restart applies them")
    if engine and not units["engine"].get("switchable"):
        raise SwitchError("this install's engine settings do not allow two engines")
    if a.from_sha is not None:
        why = needs_stop(a.app_dir, a.from_sha)
        if why:
            raise SwitchError(f"this update needs a stop: {why}")
    second = units["frontend"]["rssKb"] + (units["engine"]["rssKb"] if engine else 0)
    need = int(second * 1.25) + a.spare_mb * 1024
    free = mem_available_kb(a.meminfo)
    if free is None or free < need:
        raise SwitchError(f"not enough free memory for a second pair ({(free or 0) // 1024} MB free, about {need // 1024} MB needed)")
    old_fe = f"http://127.0.0.1:{units['frontend']['active']['port']}"

    def state(url: str, flush: bool = False) -> Dict[str, Any]:
        return http_json("GET", f"{url}/api/admin/fe-state" + ("?flush=1" if flush else ""), host=host, timeout=5)

    started = {"engine": False, "frontend": False}
    promote = serve = new_fe = ""
    switched = False
    try:
        t = now()
        if engine:
            started["engine"] = True
            ask(a.engine_sock, "standby")
        started["frontend"] = True
        new = ask(a.fe_sock, "standby")
        new_fe = f"http://127.0.0.1:{new['port']}"
        promote = os.path.join(a.run_dir, f"promote-{new['name']}")
        serve = os.path.join(a.run_dir, f"serve-{new['name']}")
        _remove(promote)   # the standby must not find a flag left from an earlier run: both are written only at the switch
        _remove(serve)
        if engine:
            ask(a.engine_sock, "catchup")
        report["startMs"] = round((now() - t) * 1000)

        t_gap, held_at = now(), 0.0
        while True:
            if now() - t_gap > a.gap_timeout:
                raise SwitchError(f"no gap between turns within {a.gap_timeout:.0f} s")
            if not quiet(state(old_fe), a.cast_active):
                sleep(a.poll)
                continue
            _write_atomic(hold, f"until={time.time() + a.hold_seconds:.3f}\nretry_ms={a.retry_ms}\n")
            held_at = now()
            sleep(a.settle)   # a turn admitted in the same instant is counted by now
            if quiet(state(old_fe), a.cast_active):
                break
            _remove(hold)     # something slipped in: let it through and wait again
        report["gapWaitMs"] = round((held_at - t_gap) * 1000)

        state(old_fe, flush=True)
        if engine:
            ask(a.engine_sock, "switch", 120)
            switched = True
        def wait_for(key: str, why: str) -> None:
            end = now() + a.takeover_timeout
            while True:
                try:
                    st = state(new_fe)
                except RuntimeError:
                    st = {}
                if st.get("failed"):
                    raise SwitchError(f"the new front end failed to start its work: {st['failed']}")
                if st.get(key):
                    return
                if now() > end:
                    raise SwitchError(why)
                sleep(0.02)

        _write_atomic(promote, "")
        wait_for("activated", "the new front end did not start its work in time")
        t_check = now()
        if engine:
            ask(a.engine_sock, "health", 30)
        ask(a.fe_sock, "health", 60)
        report["checkMs"] = round((now() - t_check) * 1000)
        _write_atomic(serve, "")
        wait_for("tookPublic", "the new front end did not take the public port in time")
        ask(a.fe_sock, "commit", 30)
    except BaseException as exc:
        log(f"failed ({exc}); putting the old pair back")
        took_over = False
        if started["frontend"]:
            try:
                took_over = bool(ask(a.fe_sock, "abort", 60).get("committed"))
            except SwitchError as e2:
                log(str(e2))
        if started["engine"] and not took_over:
            try:
                ask(a.engine_sock, "abort", 120)   # goes back first when ownership had already moved
            except SwitchError as e2:
                log(str(e2))
        _remove(hold)
        for flag in (promote, serve):
            if flag:
                _remove(flag)
        if not took_over:
            raise SwitchError(str(exc)) from exc
        log("the new front end already holds the public port: finishing the switch")
        switched = engine

    # the new pair is serving
    _remove(hold)
    report["freezeMs"] = round((now() - held_at) * 1000)
    _remove(promote)
    _remove(serve)
    if switched:
        try:
            ask(a.engine_sock, "commit", 60)
        except SwitchError as exc:
            log(f"the old engine could not be stopped ({exc}); a later restart clears it")
    report["ok"] = True
    if a.watch_seconds > 0 and new_fe:
        report["watch"] = watch_first_turn(new_fe, host, a.watch_seconds, a.poll, sleep=sleep, now=now)
        if report["watch"] == "failed":
            log("the new build's first real turn failed: the caller puts the previous build back")
    return report


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="ORW-1475 in-place update switch")
    ap.add_argument("what", choices=("check", "switch"))
    ap.add_argument("--engine-sock", default=ENGINE_SOCK)
    ap.add_argument("--fe-sock", default=FE_SOCK)
    ap.add_argument("--scope", choices=("both", "frontend"), default="both")
    ap.add_argument("--run-dir", default=os.environ.get("ORWELL_RUN_DIR") or "/run/orwell")
    ap.add_argument("--app-dir", default="/opt/orwell")
    ap.add_argument("--from-sha", default=None, help="the commit the services run; given, a save format or destructive database change refuses the switch")
    ap.add_argument("--allowed-hosts", default=os.environ.get("ALLOWED_HOSTS", ""))
    ap.add_argument("--cast-active", type=float, default=120.0)
    ap.add_argument("--gap-timeout", type=float, default=1800.0)
    ap.add_argument("--hold-seconds", type=float, default=150.0)
    ap.add_argument("--retry-ms", type=int, default=500)
    ap.add_argument("--settle", type=float, default=0.2)
    ap.add_argument("--poll", type=float, default=0.1)
    ap.add_argument("--takeover-timeout", type=float, default=30.0)
    ap.add_argument("--watch-seconds", type=float, default=0.0, help="after the switch, watch the new front end's first real turn this long; 0 = off")
    ap.add_argument("--spare-mb", type=int, default=512)
    ap.add_argument("--meminfo", default="/proc/meminfo")
    return ap


def main(argv: Optional[list] = None) -> int:
    a = parser().parse_args(argv)

    def stop(signum, _frame):
        raise SwitchError(f"stopped by signal {signum}")
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, stop)
    try:
        if a.what == "check":
            units = ready(a.engine_sock, a.fe_sock)
            # the processes are there; do they answer?
            if not http_json("GET", f"http://127.0.0.1:{units['engine']['active']['port']}/health", timeout=5).get("ok"):
                raise SwitchError("the engine does not answer")
            http_json("GET", f"http://127.0.0.1:{units['frontend']['active']['port']}/api/admin/fe-state", host=probe_host(a.allowed_hosts or ""), timeout=5)
            print(json.dumps({"ok": True, **{n: {k: st.get(k) for k in ("active", "stale", "switchable", "rssKb") if k in st} for n, st in units.items()}}))
            return 0
        report = perform_switch(a)
        print(json.dumps(report))
        return 4 if report.get("watch") == "failed" else 0   # 4: switched, then the first real turn failed (the updater rolls back)
    except (SwitchError, RuntimeError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
