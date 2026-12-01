"""ORW-1337 + ORW-1212: casting in the background, stage 2. Everything the move-in needs is done during the casting
interview (Kevin 2026-12-01), resumable across a restart through the ORW-1205 warm ledger.

* ORW-1212: the producer persona, the NPC habits and the house culture are made during the interview and held in a
  pre-game buffer (the engine refuses `recordNpcTraits` / `recordHouseCulture` without a live house, and the casting
  voice must not change mid-interview); season start adopts them with no model call.
* ORW-1337 option 6: the authoring concurrency is a setting (the measured trial), and the cap is honoured.
* ORW-1337 option 9: the photo-sheet de-duplication walks the cards as they land, with the batch walk's result.
* ORW-1337 option 12: a face still being shot shows a "developing" state in the cast wall.

Roles only: every account, card and reply here is an invented probe; no test calls a live model."""
import asyncio
import importlib
import json
import os
import shutil
import subprocess

import pytest

from test_orw1205_casting_survives_restart import (  # noqa: F401 - `world` is a fixture used below
    USER, P, L, E, _run, _until, _restart, _warm, _Authoring, world)

A = importlib.import_module("src.orwell_cast_authoring")
try:
    B = importlib.import_module("src.orwell_pregame_buffer")
except ModuleNotFoundError:  # before ORW-1212: every buffer test below fails on its own (shown in the PR)
    B = None
W = importlib.import_module("src.orwell_npc_minds_words")
PA = importlib.import_module("src.orwell_producer_authoring")
S = importlib.import_module("src.stage_events")


# ── a fake model that answers the three season-start prompts and counts every call ─────────────────────────────────

class _Model:
    def __init__(self, hold_traits_after=None):
        self.calls = {"producer": 0, "traits": 0, "culture": 0}
        self.hold_traits_after = hold_traits_after
        self.release = asyncio.Event()
        self.hold_producer = False

    async def __call__(self, messages, *a, **k):
        system = messages[0]["content"] if isinstance(messages, list) else str(messages)
        if "persona bible" in system:
            self.calls["producer"] += 1
            if self.hold_producer:
                await self.release.wait()
            return json.dumps({"archetype": "a patient former stage manager",
                               "backstory": "Ran backstage crews for touring plays before a friend pulled them into a casting office."})
        if "house culture" in system:
            self.calls["culture"] += 1
            return json.dumps({"spots": [{"room": "kitchen", "nickname": "the counter"}], "rituals": [],
                               "runningJoke": "the toaster that never pops"})
        self.calls["traits"] += 1
        if self.hold_traits_after is not None and self.calls["traits"] > self.hold_traits_after:
            await self.release.wait()
        return json.dumps({"habits": ["early-riser", "gym-rat"], "aimHint": "reach-jury", "aimWhy": "steady and patient"})


@pytest.fixture
def buffered(world, monkeypatch):
    monkeypatch.setenv("ORWELL_PREGAME_BUFFER", "1")
    model = _Model()

    async def _resolve(user):
        return model
    monkeypatch.setattr(B, "_resolve", _resolve)
    B.reset(None)
    yield world, model
    B.reset(None)


def _held():
    return L.pregame(USER)


def _all_buffered(eng):
    p = _held()
    return bool(p.get("producer")) and len(p.get("traits") or {}) == len(eng.npcs) and bool(p.get("culture"))


def _season_start_engine(monkeypatch, eng, live_model=None):
    """The engine at season start: the live cast is the warmed one; every write is recorded. `live_model` is what the
    season-start resolver returns (it must not be called when the buffer covers everything)."""
    writes = {"producer": [], "traits": [], "culture": []}

    async def _rp(overlay, user=None):
        writes["producer"].append(overlay)
        return {"accepted": True, "fields": sorted(overlay)}

    async def _rt(req, user=None):
        writes["traits"].append(req)
        return {"accepted": len(req.get("traits") or []), "rejected": 0}

    async def _rc(req, user=None):
        writes["culture"].append(req)
        return {"accepted": True}
    monkeypatch.setattr(E, "record_producer_profile", _rp)
    monkeypatch.setattr(E, "record_npc_traits", _rt)
    monkeypatch.setattr(E, "record_house_culture", _rc)

    async def _pc(owner):
        return {"started": True, "total": len(eng.npcs), "unarrivedCount": 0,
                "house": [eng.card(h) for h in eng.npcs]}
    monkeypatch.setattr(A, "pipeline_cast_for", _pc)

    async def _live(owner, **k):
        return live_model
    monkeypatch.setattr(A, "_resolve_llm_fn", _live)
    return writes


# ── ORW-1212: made during the interview, adopted at season start with no model call ───────────────────────────────

def test_the_producer_habits_and_culture_are_buffered_during_the_interview_and_adopted_at_season_start(buffered, monkeypatch):
    (eng, calls), model = buffered
    _warm(eng, _Authoring(eng))
    assert _until(lambda: _all_buffered(eng))
    assert model.calls == {"producer": 1, "traits": len(eng.npcs), "culture": 1}
    assert not {"persona", "habits"} & set(P.cast_progress(USER)["readiness"]["pending"])

    live = _Model()
    writes = _season_start_engine(monkeypatch, eng, live_model=live)
    prod = _run(PA.run_authoring(USER))       # what createCharacter's season-start kickoff runs
    words = _run(W.run_words(USER))
    assert prod.get("adopted") is True and prod.get("accepted")
    assert writes["producer"] == [_held_producer_overlay()]
    assert len(writes["traits"]) == 1 and sorted(t["id"] for t in writes["traits"][0]["traits"]) == sorted(eng.npcs)
    assert writes["culture"] and writes["culture"][0]["runningJoke"] == "the toaster that never pops"
    assert words["traits"]["adopted"] == len(eng.npcs) and words["culture"].get("adopted") is True
    assert live.calls == {"producer": 0, "traits": 0, "culture": 0}, "season start must make no model call"
    # adopted once, never twice
    assert not _held().get("producer") and not _held().get("traits") and not _held().get("culture")


def _held_producer_overlay():
    return {"archetype": "a patient former stage manager",
            "backstory": "Ran backstage crews for touring plays before a friend pulled them into a casting office."}


def test_the_casting_voice_does_not_change_mid_interview(buffered, monkeypatch):
    """The producer overlay is held, never written to the engine while the player is still being interviewed."""
    (eng, calls), model = buffered
    wrote = []

    async def _rp(overlay, user=None):
        wrote.append(overlay)
        return {"accepted": True}
    monkeypatch.setattr(E, "record_producer_profile", _rp)
    _warm(eng, _Authoring(eng))
    assert _until(lambda: _all_buffered(eng))
    assert wrote == []


def test_a_changed_card_is_authored_live_and_the_rest_adopted(buffered, monkeypatch):
    (eng, calls), model = buffered
    _warm(eng, _Authoring(eng))
    assert _until(lambda: _all_buffered(eng))
    changed = sorted(eng.npcs)[0]
    real_card = eng.card

    def _card(hid):
        c = real_card(hid)
        if hid == changed:
            c["vocation"] = "repaired at season start"  # a coherence repair after the habits were made
        return c
    monkeypatch.setattr(eng, "card", _card)
    live = _Model()
    writes = _season_start_engine(monkeypatch, eng, live_model=live)
    _run(W.run_words(USER))
    assert live.calls["traits"] == 1 and live.calls["culture"] == 0
    adopted_ids = [t["id"] for t in writes["traits"][0]["traits"]]
    assert changed not in adopted_ids and len(adopted_ids) == len(eng.npcs) - 1


# ── resume after a restart mid-buffer: only the missing calls are made ─────────────────────────────────────────────

def test_a_restart_mid_buffer_resumes_only_the_missing_items(buffered, monkeypatch):
    (eng, calls), model = buffered
    model.hold_traits_after = 2   # two houseguests' habits land, then the process dies
    _warm(eng, _Authoring(eng))
    assert _until(lambda: len(_held().get("traits") or {}) == 2 and bool(_held().get("producer")))
    first_two = dict(_held()["traits"])
    _restart()   # the process dies: every task and in-memory latch is gone, the ledger file stays
    B.reset(None)

    model2 = _Model()

    async def _resolve(user):
        return model2
    monkeypatch.setattr(B, "_resolve", _resolve)
    _warm(eng, _Authoring(eng))   # the page reload's prewarm call resumes the warm
    assert _until(lambda: _all_buffered(eng))
    assert model2.calls == {"producer": 0, "traits": len(eng.npcs) - 2, "culture": 1}
    for hid, v in first_two.items():
        assert _held()["traits"][hid] == v


def test_season_start_waits_for_a_running_buffer_instead_of_paying_twice(buffered, monkeypatch):
    (eng, calls), model = buffered
    model.hold_traits_after = 1
    _warm(eng, _Authoring(eng))
    assert _until(lambda: len(_held().get("traits") or {}) == 1)
    live = _Model()
    writes = _season_start_engine(monkeypatch, eng, live_model=live)

    async def _start_then_release():
        t = asyncio.ensure_future(W.run_words(USER))
        await asyncio.sleep(0.05)
        model.release.set()
        return await t
    _run(_start_then_release())
    assert model.calls["traits"] == len(eng.npcs) and live.calls["traits"] == 0
    assert len(writes["traits"][0]["traits"]) == len(eng.npcs)


# ── readiness lists the new stages ─────────────────────────────────────────────────────────────────────────────────

def test_readiness_lists_the_persona_and_habits_stages(buffered):
    (eng, calls), model = buffered
    model.hold_producer = True
    model.hold_traits_after = 0
    _warm(eng, _Authoring(eng))
    assert _until(lambda: P.cast_progress(USER)["readiness"]["stage"] in ("persona", "habits"))
    r = P.cast_progress(USER)["readiness"]
    assert "persona" in r["pending"] and "habits" in r["pending"]
    assert r["stage"] == "persona" and (r["done"], r["total"]) == (0, 1)
    assert S.cast_stage({"phase": "ready", "total": 4, "faces": 4, "readiness": r})["label"] == "Briefing your producer"
    model.release.set()
    assert _until(lambda: P.cast_progress(USER)["readiness"]["stage"] == "ready")
    assert "persona" in P.READINESS_STAGES and "habits" in P.READINESS_STAGES
    hs = S.cast_stage({"phase": "faces", "total": 4, "readiness": {"stage": "habits", "done": 2, "total": 5, "pending": ["habits"]}})
    assert hs["stage"] == "habits" and (hs["n"], hs["of"]) == (2, 5)


def test_the_buffer_is_off_by_switch(world, monkeypatch):
    (eng, calls) = world
    monkeypatch.setenv("ORWELL_PREGAME_BUFFER", "0")
    _warm(eng, _Authoring(eng))
    assert _until(lambda: P.cast_progress(USER)["readiness"]["stage"] == "ready")
    assert _held() == {}


# ── ORW-1337 option 6: the concurrency is a setting and the cap is honoured ────────────────────────────────────────

_FULL = {
    "name": "Dana Reyes",
    "biography": "A blunt welder from Detroit who came up the hard way. Friends call her loyal to a fault.",
    "vocation": "welder",
    "physicalCharacteristics": {
        "heightBuild": "stocky and powerful", "skinTone": "warm tan complexion", "hair": "a close-cropped fade",
        "facialFeatures": "a square jaw", "distinguishingMark": "a wrist tattoo", "ageLook": "settled, thirties",
        "style": "sturdy workwear",
    },
    "secrets": ["is in real financial trouble", "recognized another houseguest from before"],
    "trueGoals": ["reach the end quietly", "build one secret final two"],
    "weakness": "is too loyal once committed",
}


def _max_in_flight(monkeypatch, setting, n_cards=9):
    import src.settings as st_mod
    real = st_mod.get_setting
    monkeypatch.setattr(st_mod, "get_setting", lambda k, d=None: setting if k == "cast_author_concurrency" else real(k, d))
    state = {"now": 0, "max": 0}

    async def llm_fn(messages, *a, **k):
        state["now"] += 1
        state["max"] = max(state["max"], state["now"])
        await asyncio.sleep(0.02)
        state["now"] -= 1
        return json.dumps(_FULL)

    async def write_fn(profile):
        return {"accepted": True}

    async def look_write(h, fields):
        return {"accepted": True}
    cast = [{"id": f"npc:{i}", "name": chr(65 + i)} for i in range(n_cards)]
    _run(A.author_cast(cast, llm_fn, write_fn, look_write_fn=look_write))
    return state["max"]


def test_the_authoring_concurrency_is_a_setting_and_the_cap_is_honoured(monkeypatch):
    assert A.author_concurrency() == 4  # the measured default
    assert _max_in_flight(monkeypatch, 3) == 3
    assert _max_in_flight(monkeypatch, 5) == 5
    assert _max_in_flight(monkeypatch, 99) <= A._AUTHOR_CONCURRENCY_MAX


# ── ORW-1337 option 9: the de-duplication walks the cards as they land, with the batch walk's result ──────────────

def _cards():
    pieces = ["a red bomber jacket", "a red bomber jacket", "a grey hoodie", "a grey hoodie", "a red bomber jacket"]
    return {f"npc_{i}": {"id": f"npc_{i}", "physicalCharacteristics": {"wardrobe": [p, "jeans"]}}
            for i, p in enumerate(pieces, start=1)}


def _fake_writer(monkeypatch, log):
    async def _wps(card, taken, llm_fn):
        log.append(("write", card["id"], tuple(taken["mainPieces"])))
        return {"wardrobe": [f"a new piece for {card['id']}", "jeans"]}, []
    monkeypatch.setattr(A, "write_photo_sheet", _wps)


def test_the_incremental_walk_matches_the_batch_walk_in_any_landing_order(monkeypatch):
    batch_log, inc_log = [], []
    _fake_writer(monkeypatch, batch_log)
    batch_cards = _cards()
    batch_writes = []

    async def _bw(h, f):
        batch_writes.append((h, f["wardrobe"][0]))
        return {"accepted": True}
    _run(A.dedupe_photo_sheets(list(batch_cards.values()), None, _bw))

    _fake_writer(monkeypatch, inc_log)
    cards = _cards()
    inc_writes = []

    async def _iw(h, f):
        inc_writes.append((h, f["wardrobe"][0]))
        return {"accepted": True}
    walk = A.IncrementalDedupe(list(cards), cards, None, _iw)

    async def _land():
        for hid in ["npc_3", "npc_1", "npc_5", "npc_2", "npc_4"]:
            await walk.land(hid)
    _run(_land())
    assert walk.done and inc_writes == batch_writes and inc_log == batch_log
    assert {h: c["physicalCharacteristics"] for h, c in cards.items()} == \
        {h: c["physicalCharacteristics"] for h, c in batch_cards.items()}
    assert walk.rewritten == len(batch_writes) == 3


def test_the_walk_checks_a_card_as_soon_as_every_card_before_it_landed(monkeypatch):
    log = []
    _fake_writer(monkeypatch, log)
    cards = _cards()
    walk = A.IncrementalDedupe(list(cards), cards, None, lambda h, f: _accepted())

    async def _land():
        await walk.land("npc_1")
        await walk.land("npc_2")
        early = list(walk.walked)
        await walk.land("npc_4")          # npc_3 is still being authored: npc_4 waits for it
        mid = list(walk.walked)
        await walk.land("npc_3")
        return early, mid
    early, mid = _run(_land())
    assert early == ["npc_1", "npc_2"] and mid == ["npc_1", "npc_2"]
    assert ("write", "npc_2", ("a red bomber jacket",)) in log   # npc_2 was rewritten before the last card landed
    assert walk.walked == ["npc_1", "npc_2", "npc_3", "npc_4"] and not walk.done


async def _accepted():
    return {"accepted": True}


def test_author_cast_runs_the_de_duplication_before_the_last_card_lands(monkeypatch):
    """Inside a real authoring run: the walk rewrites an early offender while a later card's call is still in flight."""
    log = []
    _fake_writer(monkeypatch, log)
    gate = {"last_released": False}
    order = []

    async def llm_fn(messages, *a, **k):
        body = json.dumps(messages)
        if "Ninthcard" in body and not gate["last_released"]:   # npc_9's own authoring call (the name is only in its prompt)
            for _ in range(200):
                if any(e[1] == "npc_2" for e in log):
                    break
                await asyncio.sleep(0.01)
            order.append(("npc_9 answered", bool(any(e[1] == "npc_2" for e in log))))
            gate["last_released"] = True
        prof = json.loads(json.dumps(_FULL))
        prof["physicalCharacteristics"]["wardrobe"] = ["a red bomber jacket", "jeans"]
        return json.dumps(prof)

    async def write_fn(profile):
        return {"accepted": True}

    async def look_write(h, fields):
        return {"accepted": True}
    cast = [{"id": f"npc_{i}", "name": ("Ninthcard Probe" if i == 9 else chr(65 + i))} for i in range(1, 10)]
    _run(A.author_cast(cast, llm_fn, write_fn, look_write_fn=look_write, concurrency=2))
    assert order and order[0] == ("npc_9 answered", True)


# ── ORW-1337 option 12: the "developing" state for a face still being shot ────────────────────────────────────────

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAST_JS = open(os.path.join(FRONTEND, "static", "js", "orwellCast.js"), encoding="utf-8").read()
node = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def _sync_developing_fn():
    start = CAST_JS.index("function syncDeveloping(")
    end = CAST_JS.index("\n  }\n", start) + 4
    return CAST_JS[start:end]


_FAKE_DOM = r"""
function el(cls) {
  const kids = [];
  const classes = new Set((cls || "").split(" ").filter(Boolean));
  return {
    kids, textContent: "",
    classList: { toggle(c, on) { if (on) classes.add(c); else classes.delete(c); }, contains: (c) => classes.has(c) },
    get className() { return Array.from(classes).join(" "); }, set className(v) { classes.clear(); v.split(" ").forEach((c) => classes.add(c)); },
    appendChild(k) { kids.push(k); k.parent = this; return k; },
    querySelector(sel) { const c = sel.slice(1); return kids.find((k) => k.classList.contains(c)) || null; },
    remove() { const i = this.parent.kids.indexOf(this); if (i >= 0) this.parent.kids.splice(i, 1); },
  };
}
const document = { createElement: () => el("") };
"""


def _developing(steps):
    script = _FAKE_DOM + _sync_developing_fn() + r"""
const entry = { holder: el("oc-portrait"), portrait: null };
const out = [];
for (const [on, portrait] of JSON.parse(process.argv[1])) {
  entry.portrait = portrait;
  syncDeveloping(entry, on);
  const tags = entry.holder.kids.filter((k) => k.classList.contains("oc-developing-tag"));
  out.push([entry.holder.classList.contains("oc-developing"), tags.length, tags.length ? tags[0].textContent : null]);
}
process.stdout.write(JSON.stringify(out));
"""
    res = subprocess.run(["node", "-e", script, json.dumps(steps)], capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


@node
def test_a_face_still_being_shot_shows_the_developing_state_then_the_photo():
    got = _developing([[True, None], [True, None], [True, "/p/npc_1.png"], [False, None]])
    assert got[0] == [True, 1, "Developing"]
    assert got[1] == [True, 1, "Developing"]       # re-synced every poll, never stacked
    assert got[2] == [False, 0, None]              # the photo landed: no tag over it
    assert got[3] == [False, 0, None]              # photos finished (or none possible): the plain monogram


def test_the_cast_wall_syncs_the_developing_state_on_every_render():
    assert "syncDeveloping(entry, generating && !hg.isPlayer && !hg.portrait" in CAST_JS
    assert "prefers-reduced-motion: reduce) { #orwell-cast .oc-portrait.oc-developing" in CAST_JS
