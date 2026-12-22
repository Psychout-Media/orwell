"""Shared harness for the reading-side REAL-PATH tests (the Auditor's 12-21 lesson: a hand-built engine hides the bugs).
A stubbed reading (the model is always stubbed) goes through the REAL `reading_call.validate`, `reading_turn.read_before_narrator` and `reading_dispose.dispose_before_narrator`,
over the REAL `orwell_engine` HTTP client, into a REAL engine process (dist/main.js; no browser and no front-end server). The assertion is made on the engine's own state or answer.
`LOG` wraps the real client (it only records, it fakes nothing). Each test plays its own owner, so one engine process serves a whole file. Roles only. Needs the built engine bundle (`npm run build`)."""
from __future__ import annotations

import asyncio
import itertools
import json
import os
import pathlib
import subprocess
import tempfile
import urllib.request

import pytest

from _ports import boot_server

_REPO = pathlib.Path(__file__).resolve().parents[2]
_DIST = _REPO / "dist" / "main.js"
_N = itertools.count(1)


def boot_engine():
    """Generator for a module-scoped fixture: yields the engine's base URL, stops the process afterwards."""
    if not _DIST.is_file():
        pytest.skip("engine bundle missing: run `npm run build` at the repo root")
    data = tempfile.mkdtemp(prefix="orwell-rp-engine-")

    def _spawn(port):
        log = f"/tmp/rp-engine-{port}.log"
        env = dict(os.environ, ORWELL_DATA_DIR=data, ORWELL_ENGINE_PORT=str(port))
        return subprocess.Popen(["node", str(_DIST)], cwd=str(_REPO), env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT), log

    proc, base = boot_server(_spawn, ready_path="/player/tools", budget_s=60)
    try:
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


class Player:
    """One owner's game on the shared engine process."""

    def __init__(self, base: str, monkeypatch, tag: str):
        from src import orwell_engine, reading_turn
        self.base, self.user, self.log = base, f"rp{tag}{next(_N)}", []
        monkeypatch.setattr(orwell_engine, "ENGINE_URL", base)
        for k in ("ORWELL_ENGINE_TOKEN", "BBAI_ENGINE_TOKEN", "ORWELL_FLAGS_OFF"):
            monkeypatch.delenv(k, raising=False)
        monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
        monkeypatch.setenv("ORWELL_READING_CALL", "1")
        reading_turn.clear()
        real = orwell_engine._call
        log = self.log

        async def _spy(name, args=None, user=None, timeout=None, *, quiet=False):
            res = await real(name, args, user=user, timeout=timeout, quiet=quiet)
            log.append((name, args, res))
            return res

        monkeypatch.setattr(orwell_engine, "_call", _spy)
        self._cmid = 0

    def call(self, name: str, args: dict | None = None) -> dict:
        req = urllib.request.Request(self.base + "/player/call", data=json.dumps({"name": name, "args": args or {}}).encode(), method="POST",
                                     headers={"content-type": "application/json", "X-Orwell-User": self.user})
        with urllib.request.urlopen(req, timeout=60) as r:
            body = json.loads(r.read() or b"{}")
        assert "result" in body, f"{name} -> {body}"
        return body["result"]

    def new_game(self, seed: int = 1) -> "Player":
        """A started season, past the premiere's staged entrances and toast (until they end the whole house is one gathering and the bedrooms are locked)."""
        self.call("createCharacter", {"playerName": "P", "seed": seed})
        self.call("noteMessage", {"messageId": "rp-open"})
        for i in range(400):
            entrance = (self.call("premiereIntros") or {}).get("entrance")
            if not entrance or entrance.get("stage") == "done":
                break
            self.call("noteMessage", {"messageId": f"rp-wait-{i}"})
            self.call("advanceGame")
        return self

    def present(self) -> list:
        return [h["id"] for h in self.call("whereabouts").get("present") or []]

    def room(self) -> str:
        return self.call("whereabouts")["room"]

    def sent(self, tool: str) -> list:
        """(args, the engine's answer) of every call to `tool` the front end made."""
        return [(a, r) for n, a, r in self.log if n == tool]

    def turn(self, text: str, proposals: list, *, previous_reply: str | None = None) -> bool:
        """One player message: the stubbed model's reply (the proposals) is validated by the real `reading_call` and disposed by the real `reading_dispose` into the real engine.
        Returns the dispose verdict (True: the reading owned the act; False: the old paths would run next)."""
        from src import reading_call as rc, reading_dispose, reading_turn

        async def _model(**_kw):
            return [{"name": rc.TOOL_NAME, "arguments": {"proposals": proposals}}]

        self._cmid += 1
        self.cmid = f"{self.user}-{self._cmid}"
        reading_turn.start_turn(self.user)
        self.log.clear()
        return asyncio.run(reading_dispose.dispose_before_narrator(text, self.user, self.cmid, sess=None, previous_reply=previous_reply, call=_model))

    def resolve_move(self, text: str) -> dict:
        """The old pre-narrator slot every message still passes (`resolvePlayerMove` under this message's own key): where the turn's typed meeting call and source read ride."""
        from src import orwell_engine
        return asyncio.run(orwell_engine.resolve_player_move(text, f"move:{self.cmid}", user=self.user))


def prop(kind: str, ids=(), room=None, **kw) -> dict:
    """One proposal exactly as the model's tool call carries it (validated by the real `reading_call.validate`)."""
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, "words": "the player's words", "pressed": [], **kw}
