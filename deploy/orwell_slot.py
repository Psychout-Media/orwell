#!/usr/bin/env python3
"""ORW-1475: the process a service unit runs so an update can replace its program without stopping the unit.

  orwell_slot.py engine   -- node dist/main.js
  orwell_slot.py frontend -- <venv python> orwell_serve.py app:app <uvicorn flags>

It runs one child (the live program) and, during an update, a second one beside it (the standby), and answers the switch driver (deploy/orwell_switch.py) on a unix
socket in the unit's runtime directory. The unit keeps its name: `systemctl restart|stop|status` act on it and on every child, exactly as before.

  engine    the unit's port is this process, which forwards to the live engine on a private loopback port. Both engines share the data directory; one OWNS the games
            (src/adapters/engine/EngineOwnership.ts) and the switch moves ownership and the forwarding together.
  frontend  the public listening socket moves from the old front end to the new one (frontend/src/fe_serve.py); nothing is forwarded.

If the live child exits without a successor having taken over, this process exits non-zero and systemd restarts the unit (what happened before it existed).
Standard library only. The admin secret stays in this process's environment; nothing here prints it or hands it out.
"""
import asyncio
import hashlib
import json
import logging
import os
import signal
import socket
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

log = logging.getLogger("orwell.slot")
NAMES = ("blue", "green")
CONTROL_NAME = "control.sock"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def probe_host(allowed: str) -> str:
    """The Host header a front end with ALLOWED_HOSTS pinned accepts (the same rule as update_probe_host in orwell-live-game.sh); "" when any Host is accepted."""
    wild = ""
    for h in allowed.replace('"', "").replace("'", "").replace(" ", "").split(","):
        if not h.startswith("["):
            h = h.split(":")[0]
        if not h or h == "*":
            continue
        if h.startswith("*."):
            wild = wild or h[2:]
            continue
        return h
    return f"probe.{wild}" if wild else ""


def http_json(method: str, url: str, token: str = "", host: str = "", timeout: float = 10.0) -> Dict[str, Any]:
    headers = {}
    if token:
        headers["authorization"] = f"Bearer {token}"
    if host:
        headers["host"] = host
    req = urllib.request.Request(url, method=method, headers=headers, data=(b"" if method == "POST" else None))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {url.split('?')[0]} -> HTTP {e.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise RuntimeError(f"{method} {url.split('?')[0]} failed: {type(e).__name__}") from None


async def ahttp(method: str, url: str, token: str = "", host: str = "", timeout: float = 10.0) -> Dict[str, Any]:
    return await asyncio.to_thread(http_json, method, url, token, host, timeout)


def tree_rss_kb(pid: int) -> int:
    """Resident memory of `pid` and its descendants (what a second copy of it will roughly cost)."""
    children: Dict[int, List[int]] = {}
    rss: Dict[int, int] = {}
    try:
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            try:
                with open(f"/proc/{name}/status", encoding="utf-8") as fh:
                    fields = dict(line.split(":", 1) for line in fh if ":" in line)
                p = int(name)
                children.setdefault(int(fields["PPid"]), []).append(p)
                rss[p] = int(fields.get("VmRSS", "0 kB").split()[0])
            except (OSError, KeyError, ValueError):
                continue
    except OSError:
        return 0
    total, todo = 0, [pid]
    while todo:
        p = todo.pop()
        total += rss.get(p, 0)
        todo.extend(children.get(p, []))
    return total


def fingerprint(paths: List[str]) -> str:
    """What this process was started from. A change means a switch would run the new program with the OLD settings, so the update restarts instead."""
    h = hashlib.sha256()
    for p in paths:
        files = [os.path.join(p, n) for n in sorted(os.listdir(p))] if os.path.isdir(p) else [p]
        for f in files:
            h.update(f.encode())
            try:
                with open(f, "rb") as fh:
                    h.update(fh.read())
            except OSError:
                h.update(b"<unreadable>")
    return h.hexdigest()


class Child:
    def __init__(self, name: str, proc: "asyncio.subprocess.Process", port: int) -> None:
        self.name, self.proc, self.port = name, proc, port

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def alive(self) -> bool:
        return self.proc.returncode is None


class Slot:
    """What both roles share: the children, the control socket, stopping."""

    role = ""

    def __init__(self, argv: List[str], env: Dict[str, str], runtime_dir: str) -> None:
        self.argv, self.env, self.rt = argv, env, runtime_dir
        self.active: Optional[Child] = None
        self.standby: Optional[Child] = None
        self.stopping = False
        self.done: "asyncio.Future[int]" = asyncio.get_running_loop().create_future()
        self.lock = asyncio.Lock()
        self.ready_s = float(env.get("ORWELL_SLOT_READY_SECONDS") or 180)
        watched = [os.path.abspath(__file__)] + [p for p in (env.get("ORWELL_SLOT_WATCH") or "").split(":") if p]
        self.watched, self.started_from = watched, fingerprint(watched)

    def next_name(self) -> str:
        return NAMES[1] if self.active and self.active.name == NAMES[0] else NAMES[0]

    async def spawn(self, name: str, port: int, extra_env: Dict[str, str], extra_argv: List[str]) -> Child:
        proc = await asyncio.create_subprocess_exec(*self.argv, *extra_argv, env={**self.env, **extra_env})
        child = Child(name, proc, port)
        asyncio.get_running_loop().create_task(self._watch(child))
        log.info("[%s] started %s (pid %s)", self.role, name, proc.pid)
        return child

    async def _watch(self, child: Child) -> None:
        rc = await child.proc.wait()
        self.child_gone(child)
        if self.stopping:
            return
        if child is self.standby:
            self.standby = None
            log.warning("[%s] the standby %s exited (%s)", self.role, child.name, rc)
        elif child is self.active:
            if self.successor_took_over():
                self.active, self.standby = self.standby, None
                return
            log.error("[%s] the live process %s exited (%s): stopping the unit so it is restarted", self.role, child.name, rc)
            await self.stop(exit_code=1)

    def successor_took_over(self) -> bool:
        return False

    def child_gone(self, child: Child) -> None:
        pass

    async def end(self, child: Optional[Child], grace: float = 25.0) -> None:
        if child is None or not child.alive:
            return
        try:
            child.proc.terminate()
            await asyncio.wait_for(child.proc.wait(), grace)
        except ProcessLookupError:
            return
        except asyncio.TimeoutError:
            log.warning("[%s] %s did not stop in %.0f s: killing it", self.role, child.name, grace)
            child.proc.kill()
            await child.proc.wait()

    async def stop(self, exit_code: int = 0) -> None:
        if self.stopping:
            return
        self.stopping = True
        await asyncio.gather(self.end(self.standby), self.end(self.active))
        if not self.done.done():
            self.done.set_result(exit_code)

    async def wait_until(self, child: Child, probe, what: str) -> Dict[str, Any]:
        loop = asyncio.get_running_loop()
        end = loop.time() + self.ready_s
        last = ""
        while loop.time() < end:
            if not child.alive:
                raise RuntimeError(f"{child.name} exited ({child.proc.returncode}) before it was {what}")
            try:
                got = await probe(child)
                if got is not None:
                    return got
            except RuntimeError as exc:
                last = str(exc)
            await asyncio.sleep(0.2)
        raise RuntimeError(f"{child.name} was not {what} within {self.ready_s:.0f} s ({last})")

    def status(self) -> Dict[str, Any]:
        def one(c: Optional[Child]) -> Optional[Dict[str, Any]]:
            return None if c is None else {"name": c.name, "pid": c.proc.pid, "port": c.port, "alive": c.alive}
        return {
            "ok": True, "role": self.role, "active": one(self.active), "standby": one(self.standby), "ready": bool(self.active and self.active.alive),
            "stale": fingerprint(self.watched) != self.started_from, "rssKb": tree_rss_kb(self.active.proc.pid) if self.active else 0,
        }

    async def command(self, cmd: str) -> Dict[str, Any]:
        if cmd == "status":
            return self.status()
        fn = getattr(self, "cmd_" + cmd.replace("-", "_"), None)
        if fn is None:
            return {"ok": False, "error": "unknown command"}
        async with self.lock:
            try:
                return {"ok": True, **(await fn() or {})}
            except Exception as exc:  # the driver reads the error and puts things back
                log.warning("[%s] %s failed: %s", self.role, cmd, exc)
                return {"ok": False, "error": str(exc)[:300]}

    async def _serve_control(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await reader.readline()
            if line:
                writer.write((json.dumps(await self.command(str(json.loads(line).get("cmd", "")))) + "\n").encode())
                await writer.drain()
        except (ValueError, ConnectionError, OSError):
            pass
        finally:
            writer.close()

    async def run(self) -> int:
        path = os.path.join(self.rt, CONTROL_NAME)
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        control = await asyncio.start_unix_server(self._serve_control, path=path)
        os.chmod(path, 0o600)
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda: loop.create_task(self.stop()))
        starter = loop.create_task(self.start())
        starter.add_done_callback(lambda t: None if t.cancelled() or not t.exception() else loop.create_task(self._start_failed(t.exception())))
        try:
            return await self.done
        finally:
            control.close()

    async def _start_failed(self, exc: BaseException) -> None:
        log.error("[%s] could not start: %s", self.role, exc)
        await self.stop(exit_code=1)

    async def start(self) -> None:
        raise NotImplementedError


class EngineSlot(Slot):
    role = "engine"

    def __init__(self, argv: List[str], env: Dict[str, str], runtime_dir: str) -> None:
        super().__init__(argv, env, runtime_dir)
        self.host = env.get("ORWELL_ENGINE_HOST") or env.get("BBAI_ENGINE_HOST") or "127.0.0.1"
        self.port = 8765
        for key in ("ORWELL_ENGINE_PORT", "BBAI_ENGINE_PORT", "ORWELL_PORT", "BBAI_PORT"):   # src/main.ts reads them in this order
            if env.get(key) is not None:
                raw = env[key].strip()
                self.port = int(raw) if raw.isdigit() and 0 < int(raw) < 65536 else 8765
                break
        player, admin = env.get("ORWELL_ENGINE_TOKEN") or env.get("BBAI_ENGINE_TOKEN") or "", env.get("ORWELL_ENGINE_ADMIN_TOKEN") or ""
        self.token = admin or player
        # The SQLite save store has no owner guard, and /ops is disabled when only the player secret is set: such an install restarts to update.
        self.switchable = (env.get("ORWELL_STORE") or "").strip().lower() != "sqlite" and not (player and not admin)
        self.owner_file = os.path.join(runtime_dir, "engine-owner.json")
        self.previous: Optional[Child] = None
        self.front: Optional[asyncio.AbstractServer] = None

    def _env_for(self, name: str, port: int, standby: bool) -> Dict[str, str]:
        out = {"ORWELL_ENGINE_PORT": str(port), "ORWELL_ENGINE_HOST": "127.0.0.1"}
        if self.switchable:
            out.update({"ORWELL_ENGINE_SLOT": name, "ORWELL_ENGINE_OWNER_FILE": self.owner_file, "ORWELL_ENGINE_STANDBY": "1" if standby else "0"})
        return out

    async def _healthy(self, child: Child) -> Optional[Dict[str, Any]]:
        h = await ahttp("GET", f"{child.url}/health", timeout=3)
        return h if h.get("ok") else None

    async def start(self) -> None:
        try:
            os.unlink(self.owner_file)   # nothing else is running: a record left by an earlier run would leave the new engine refusing every game
        except FileNotFoundError:
            pass
        port = free_port()
        self.active = await self.spawn(NAMES[0], port, self._env_for(NAMES[0], port, False), [])
        await self.wait_until(self.active, self._healthy, "healthy")
        # Listen only now: while the engine boots, a caller gets "connection refused" (which the front end waits out), as it always did.
        self.front = await asyncio.start_server(self._forward, self.host, self.port)
        log.info("[engine] serving %s:%s", self.host, self.port)

    async def _forward(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        target = self.active
        if target is None:
            writer.close()
            return
        try:
            up_r, up_w = await asyncio.open_connection("127.0.0.1", target.port)
        except OSError:
            writer.close()
            return

        async def pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
            try:
                while True:
                    data = await src.read(65536)
                    if not data:
                        break
                    dst.write(data)
                    await dst.drain()
            except (ConnectionError, OSError):
                pass
            finally:
                dst.close()
        await asyncio.gather(pipe(reader, up_w), pipe(up_r, writer))

    async def stop(self, exit_code: int = 0) -> None:
        if self.stopping:
            return
        self.stopping = True
        # keep forwarding while the engine drains (it answers "restarting, retry"); close the port once it is gone
        await asyncio.gather(self.end(self.standby), self.end(self.previous), self.end(self.active))
        if self.front:
            self.front.close()
        if not self.done.done():
            self.done.set_result(exit_code)

    async def _op(self, child: Child, name: str, timeout: float = 60) -> Dict[str, Any]:
        out = await ahttp("POST", f"{child.url}/ops/{name}", self.token, timeout=timeout)
        if not out.get("ok"):
            raise RuntimeError(f"engine {name} refused: {out.get('reason') or out.get('error') or 'not ok'}")
        return out

    async def cmd_standby(self) -> Dict[str, Any]:
        if not self.switchable:
            raise RuntimeError("this install's engine settings do not allow two engines (sqlite store, or no admin secret)")
        if self.standby or self.previous or not self.active:
            raise RuntimeError("a switch is already under way")
        name, port = self.next_name(), free_port()
        self.standby = child = await self.spawn(name, port, self._env_for(name, port, True), [])

        async def warm(c: Child) -> Optional[Dict[str, Any]]:
            h = await self._healthy(c)
            return h if h and h.get("warmed", True) else None
        try:
            health = await self.wait_until(child, warm, "healthy and warm")
            state = await ahttp("GET", f"{child.url}/ops/state", self.token)
            if state.get("isOwner"):
                raise RuntimeError("the standby engine says it owns the games")
        except Exception:
            self.standby = None
            await self.end(child, 5)
            raise
        return {"name": name, "port": port, "embeddings": health.get("embeddings")}

    async def cmd_catchup(self) -> Dict[str, Any]:
        if not self.standby:
            raise RuntimeError("no standby")
        await self._op(self.standby, "catchup", 120)
        return {}

    async def cmd_switch(self) -> Dict[str, Any]:
        """Ownership and the forwarding move together. On any failure the live engine owns and serves as before."""
        old, new = self.active, self.standby
        if not old or not new or not new.alive:
            raise RuntimeError("no standby")
        try:
            await self._op(old, "quiesce", 30)
            await self._op(new, "adopt")
        except Exception:
            await self._give_back(old, new)
            raise
        self.previous, self.active, self.standby = old, new, None
        return {}

    async def _give_back(self, old: Child, new: Child) -> None:
        """Make `old` the owner again, whatever state the two are in."""
        try:
            await ahttp("POST", f"{new.url}/ops/quiesce", self.token, timeout=30)
        except RuntimeError:
            pass
        out = await ahttp("POST", f"{old.url}/ops/resume", self.token)   # works while the record still names the old engine
        if not out.get("ok"):
            await self._op(old, "adopt")

    async def cmd_back(self) -> Dict[str, Any]:
        old, new = self.previous, self.active
        if not old or not old.alive or not new:
            raise RuntimeError("there is no earlier engine to go back to")
        await self._give_back(old, new)
        self.active, self.previous = old, None
        await self.end(new, 10)
        return {}

    async def cmd_health(self) -> Dict[str, Any]:
        """The engine that now owns the games plays a throwaway game in memory and checks it can write the data directory."""
        if not self.previous or not self.active:
            raise RuntimeError("no switched engine to check")
        out = await ahttp("POST", f"{self.active.url}/ops/selftest", self.token, timeout=20)
        if not out.get("ok"):
            raise RuntimeError(f"the new engine failed its own check: {out.get('reason') or out.get('error') or 'not ok'}")
        return {}

    async def cmd_commit(self) -> Dict[str, Any]:
        old, self.previous = self.previous, None
        await self.end(old)
        return {}

    async def cmd_abort(self) -> Dict[str, Any]:
        if self.previous:
            return await self.cmd_back()
        child, self.standby = self.standby, None
        await self.end(child, 10)
        return {}

    def status(self) -> Dict[str, Any]:
        out = super().status()
        out.update({"switchable": self.switchable, "ready": out["ready"] and self.front is not None, "switched": self.previous is not None})
        return out


class FrontendSlot(Slot):
    role = "frontend"

    def __init__(self, argv: List[str], env: Dict[str, str], runtime_dir: str) -> None:
        super().__init__(argv, env, runtime_dir)
        self.handover = os.path.join(runtime_dir, "handover")
        self.host_header = probe_host(env.get("ALLOWED_HOSTS") or "")
        self.run_dir = env.get("ORWELL_RUN_DIR") or "/run/orwell"
        data = env.get("ORWELL_INFLIGHT_DIR") or env.get("ORWELL_DATA_DIR_FE") or os.path.join(os.getcwd(), "data")
        self.inflight_dir = data
        self.public_host = env.get("ORWELL_BIND_HOST") or "127.0.0.1"
        self.public_port = env.get("ORWELL_PORT") or "8080"

    def _env_for(self, name: str, port: int, standby: bool) -> Dict[str, str]:
        return {"ORWELL_FE_INSTANCE": name, "ORWELL_FE_HANDOVER_DIR": self.handover, "ORWELL_FE_STANDBY": "1" if standby else "0",
                "ORWELL_FE_SERVE_GATE": "1" if standby else "0",   # a standby takes the public port only after its health turn
                "ORWELL_FE_CONTROL_PORT": str(port), "ORWELL_RUN_DIR": self.run_dir}

    def _clear_counts(self, *names: str) -> None:
        for name in names:
            try:
                os.unlink(os.path.join(self.inflight_dir, "turns-in-flight" + (f".{name}" if name else "")))
            except OSError:
                pass

    def child_gone(self, child: Child) -> None:
        self._clear_counts(child.name)   # a dead process has no turn in flight

    async def _state(self, child: Child) -> Dict[str, Any]:
        return await ahttp("GET", f"{child.url}/api/admin/fe-state", host=self.host_header, timeout=5)

    async def start(self) -> None:
        os.makedirs(self.handover, mode=0o700, exist_ok=True)
        self._clear_counts("", *NAMES)
        port = free_port()
        self.active = await self.spawn(NAMES[0], port, self._env_for(NAMES[0], port, False), ["--host", self.public_host, "--port", self.public_port])

    def successor_took_over(self) -> bool:
        """True when the standby holds the public socket (the launcher writes its name in `live` once it accepts there)."""
        if not self.standby or not self.standby.alive:
            return False
        try:
            with open(os.path.join(self.handover, "live"), encoding="utf-8") as fh:
                return fh.read().strip() == self.standby.name
        except OSError:
            return False

    async def cmd_standby(self) -> Dict[str, Any]:
        if self.standby or not self.active:
            raise RuntimeError("a switch is already under way")
        name, port = self.next_name(), free_port()
        self.standby = child = await self.spawn(name, port, self._env_for(name, port, True), ["--host", "127.0.0.1", "--port", str(port)])

        async def waiting(c: Child) -> Optional[Dict[str, Any]]:
            s = await self._state(c)
            return s if s.get("standby") and not s.get("failed") else None
        try:
            await self.wait_until(child, waiting, "a healthy standby")
            health = await ahttp("GET", f"{child.url}/api/orwell/health", host=self.host_header, timeout=15)
            if not health.get("engine"):
                raise RuntimeError("the standby front end cannot reach the engine")
        except Exception:
            self.standby = None
            await self.end(child, 5)
            raise
        return {"name": name, "port": port}

    async def cmd_health(self) -> Dict[str, Any]:
        """One model-free turn on the promoted standby, before it is given the public port."""
        if not self.standby or not self.standby.alive:
            raise RuntimeError("no standby")
        out = await ahttp("POST", f"{self.standby.url}/api/admin/fe-state/health-turn", host=self.host_header, timeout=50)
        if not out.get("ok"):
            raise RuntimeError(f"the new front end failed its health turn: {out.get('reason') or 'not ok'}")
        return {}

    async def cmd_commit(self) -> Dict[str, Any]:
        """The new front end holds the public socket: the old one finishes what it has and exits."""
        if self.standby is None:
            return {}   # the watcher already moved it up
        if not self.successor_took_over():
            raise RuntimeError("the standby does not hold the public socket")
        old, self.active, self.standby = self.active, self.standby, None
        asyncio.get_running_loop().create_task(self.end(old, 40) if old else asyncio.sleep(0))
        return {}

    async def cmd_abort(self) -> Dict[str, Any]:
        """Drop the standby, unless it already holds the public socket (then it IS the front end: say so)."""
        if self.standby is None:
            return {"committed": False}
        if self.successor_took_over():
            await self.cmd_commit()
            return {"committed": True}
        child, self.standby = self.standby, None
        await self.end(child, 10)
        return {"committed": False}


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 3 or argv[0] not in ("engine", "frontend") or argv[1] != "--":
        print("usage: orwell_slot.py engine|frontend -- <program> [args...]", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    env = dict(os.environ)
    rt = env.get("ORWELL_SLOT_DIR") or (env.get("RUNTIME_DIRECTORY") or "").split(":")[0]
    if not rt:
        print("orwell_slot: no runtime directory (RuntimeDirectory= in the unit, or ORWELL_SLOT_DIR)", file=sys.stderr)
        return 2
    os.makedirs(rt, mode=0o700, exist_ok=True)

    async def run() -> int:
        cls = EngineSlot if argv[0] == "engine" else FrontendSlot
        return await cls(argv[2:], env, rt).run()
    return asyncio.run(run())


if __name__ == "__main__":
    sys.exit(main())
