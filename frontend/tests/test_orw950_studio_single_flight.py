"""ORW-950 — the headshot studio runs one generation per player at a time.

A page reload aborted the browser request but not the server run; the next run cleared the
files the first had written. Roles only; the image generator is faked.
"""

import asyncio
import importlib
import io

import pytest
from PIL import Image

op = importlib.import_module("src.orwell_portraits")


def _img():
    b = io.BytesIO(); Image.new("RGB", (64, 64), (70, 90, 110)).save(b, "PNG"); return b.getvalue()


@pytest.fixture
def tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(op, "PORTRAITS_DIR", tmp_path / "portraits")
    monkeypatch.setattr(op, "AVATARS_DIR", tmp_path / "avatars")
    monkeypatch.setattr(op, "HEADSHOTS_DIR", tmp_path / "headshots")
    monkeypatch.setattr(op, "PORTRAIT_LOG_PATH", tmp_path / "portrait-log.jsonl")
    monkeypatch.setattr(op, "image_generation_available", lambda u: True)
    op._STUDIO_RUNS.clear() if hasattr(op, "_STUDIO_RUNS") else None
    op.save_player_intake("u", _img(), "reference")
    return tmp_path


def test_overlapping_calls_share_one_run(tmp, monkeypatch):
    calls = []

    async def gen(prompt, user, reference_png=None):
        calls.append(prompt)
        await asyncio.sleep(0.01)
        return b"\x89PNG-" + str(len(calls)).encode()
    monkeypatch.setattr(op, "_generate_one", gen)

    async def go():
        return await asyncio.gather(op.generate_studio_candidates("u", 3),
                                    op.generate_studio_candidates("u", 3))
    a, b = asyncio.run(go())
    assert len(calls) == 3
    assert a == b == {"generated": 3}
    assert op.candidate_count("u") == 3


def test_second_run_keeps_first_files_until_it_writes(tmp, monkeypatch):
    import os
    op._intake_dir("u").mkdir(parents=True, exist_ok=True)
    old = op._candidate_path("u", 0)
    old.write_bytes(b"old")
    seen = []

    async def gen(prompt, user, reference_png=None):
        seen.append(old.exists())  # still there while the new run is generating
        return b"new"
    monkeypatch.setattr(op, "_generate_one", gen)
    # ORW-1463: a run for the SAME photo adds its option beside the old one (never discards it)
    asyncio.run(op.generate_studio_candidates("u", 1))
    assert seen == [True]
    assert old.read_bytes() == b"old" and op._candidate_path("u", 1).read_bytes() == b"new"
    # a run for a NEW photo replaces the old photo's options, but only once its first image exists
    src = op._intake_dir("u") / "source.png"
    t = old.stat().st_mtime + 10
    os.utime(src, (t, t))
    asyncio.run(op.generate_studio_candidates("u", 1))
    assert seen == [True, True]
    assert old.read_bytes() == b"new" and op.candidate_count("u") == 1


def test_failed_run_keeps_earlier_candidates_and_later_run_works(tmp, monkeypatch):
    op._intake_dir("u").mkdir(parents=True, exist_ok=True)
    op._candidate_path("u", 0).write_bytes(b"old")
    state = {"boom": True}

    async def gen(prompt, user, reference_png=None):
        if state["boom"]:
            raise RuntimeError("provider down")
        return b"new"
    monkeypatch.setattr(op, "_generate_one", gen)

    async def go():
        with pytest.raises(RuntimeError):
            await op.generate_studio_candidates("u", 2)
        assert op._candidate_path("u", 0).read_bytes() == b"old"
        assert not op.studio_generating("u")
        state["boom"] = False
        return await op.generate_studio_candidates("u", 2)
    assert asyncio.run(go()) == {"generated": 2}


def test_status_reports_generating(tmp, monkeypatch):
    async def gen(prompt, user, reference_png=None):
        await asyncio.sleep(0.02)
        return b"x"
    monkeypatch.setattr(op, "_generate_one", gen)

    async def go():
        t = asyncio.ensure_future(op.generate_studio_candidates("u", 1))
        await asyncio.sleep(0)
        mid = op.intake_status("u")["generating"]
        await t
        return mid, op.intake_status("u")["generating"]
    assert asyncio.run(go()) == (True, False)


# ── ORW-1213: a lost response / retry never buys a second set; the page never says "offline" ──

def test_reuse_returns_finished_options_without_images(tmp, monkeypatch):
    calls = []

    async def gen(prompt, user, reference_png=None):
        calls.append(prompt)
        return b"png"
    monkeypatch.setattr(op, "_generate_one", gen)
    assert asyncio.run(op.generate_studio_candidates("u", 3)) == {"generated": 3}
    assert len(calls) == 3
    # the response was lost; the retry (reload, second tab, timeout) asks again with reuse
    assert asyncio.run(op.generate_studio_candidates("u", 3, reuse=True)) == {"generated": 3}
    assert len(calls) == 3
    # an explicit "3 more" (no reuse) still makes a fresh set
    asyncio.run(op.generate_studio_candidates("u", 3))
    assert len(calls) == 6


def test_reuse_ignores_options_made_from_an_older_photo(tmp, monkeypatch):
    import os
    calls = []

    async def gen(prompt, user, reference_png=None):
        calls.append(prompt)
        return b"png"
    monkeypatch.setattr(op, "_generate_one", gen)
    asyncio.run(op.generate_studio_candidates("u", 2))
    src = op._intake_dir("u") / "source.png"
    t = op._candidate_path("u", 0).stat().st_mtime + 10
    os.utime(src, (t, t))  # a new photo was uploaded after those options
    asyncio.run(op.generate_studio_candidates("u", 2, reuse=True))
    assert len(calls) == 4


def test_front_end_never_blames_the_service_for_a_lost_generate():
    import pathlib, re
    js = (pathlib.Path(__file__).resolve().parents[1] / "static/js/orwellHeadshot.js").read_text()
    body = js[js.index("async function studioGenerate("):js.index("async function finalizeSelected()")]
    assert "photo service is offline" not in body
    assert "resumeAfterLostRequest" in body and "Still working on your options" in js
    assert "studio/generate" in body and "reuse=1" in body
