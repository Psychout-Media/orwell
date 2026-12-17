"""ORW-414: walk a seeded week ONCE per test module, then give every test that exact state back.

Several slow real-stack files walk the same seeded week to the same state once per test (~57 s each) and then do one different action. `at_walked_state` walks on the first call, saves the
engine's data dir (its file store) with the engine stopped and idle, and restarts the engine on the SAME port, so the stack's front end keeps working. Every later call stops the engine, restores
the saved copy over the data dir, PROVES the dir is byte-identical to the snapshot (a sorted listing of relative path + file bytes; the first differing file is named), restarts the engine
on the same port and checks that the public state a `probe` reads equals what the walk ended in. A test that would pass only on leftovers of an earlier test is a wrong pass, so any mismatch fails loudly.

The front end keeps its own chat-session rows and its last-seen beatSeq per session; the engine side is the source of truth and a stale beatSeq is reconciled by the FE (a 409 is never a test failure here: the probe
below reads through the same door the test does). The pure copy/verify functions have a browser-free test: test_walk_snapshot_helper.py. Helpers only."""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time
import urllib.request

import pytest


def digest_tree(root: str):
    """(hexdigest, {relative path: sha256 of its bytes}) over every file under `root`, sorted. A directory is listed (so an empty one counts); a symlink by its target."""
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        rel_dir = os.path.relpath(dirpath, root)
        if rel_dir != ".":
            files[rel_dir + "/"] = "dir"
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            if os.path.islink(full):
                files[rel] = "link:" + os.readlink(full)
                continue
            h = hashlib.sha256()
            with open(full, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            files[rel] = h.hexdigest()
    top = hashlib.sha256()
    for rel in sorted(files):
        top.update(rel.encode() + b"\0" + files[rel].encode() + b"\n")
    return top.hexdigest(), files


def first_difference(expected: dict, actual: dict):
    """The first (sorted) path that differs between two `digest_tree` listings, with what is wrong with it; None when they match."""
    for rel in sorted(set(expected) | set(actual)):
        if rel not in actual:
            return f"{rel}: in the snapshot, missing from the data dir"
        if rel not in expected:
            return f"{rel}: in the data dir, not in the snapshot (a leftover)"
        if expected[rel] != actual[rel]:
            return f"{rel}: bytes differ from the snapshot"
    return None


def copy_tree(src: str, dst: str) -> None:
    shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)


def clear_dir(path: str) -> None:
    """Empty `path` but keep the directory itself (the engine holds it as its ORWELL_DATA_DIR)."""
    for name in os.listdir(path):
        full = os.path.join(path, name)
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full)
        else:
            os.remove(full)


def restore_tree(snapshot_dir: str, data_dir: str) -> None:
    clear_dir(data_dir)
    copy_tree(snapshot_dir, data_dir)


def assert_tree_matches(data_dir: str, expected: dict, expected_digest: str) -> None:
    digest, files = digest_tree(data_dir)
    if digest != expected_digest:
        raise AssertionError(f"the restored engine data dir differs from the walk snapshot: {first_difference(expected, files)}")


class _Snapshot:
    def __init__(self, data_dir: str):
        self.tmp = tempfile.TemporaryDirectory(prefix="orwell-walksnap-")  # removed when this object is collected, i.e. with the stack
        self.dir = os.path.join(self.tmp.name, "engine")
        copy_tree(data_dir, self.dir)
        self.digest, self.files = digest_tree(self.dir)
        # the copy itself must equal what it was copied from
        assert_tree_matches(data_dir, self.files, self.digest)
        self.probed = None


def _stop_engine(stack) -> None:
    proc = stack["engine_ref"][0]
    proc.terminate()
    try:
        proc.wait(timeout=20)
    except Exception:
        proc.kill()
        proc.wait(timeout=10)


def _start_engine(stack) -> None:
    port = int(stack["engine"].rsplit(":", 1)[1])
    proc, _log = stack["engine_spawn"](port)
    stack["engine_ref"][0] = proc
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f"the engine did not restart on its port; see {_log}")
        try:
            urllib.request.urlopen(stack["engine"] + "/player/tools", timeout=2)
            return
        except Exception:
            time.sleep(0.1)
    raise AssertionError(f"the engine never came back on its port; see {_log}")


def at_walked_state(stack, name, walk, probe):
    """Return what `walk(stack)` returns, with the engine in the state the walk ended in. The first call per (stack, name) walks; later calls restore. `probe(stack)` reads the public
    state (e.g. pending kind + revealed count) - it must be equal after every restore. A `pytest.skip` raised by the walk is remembered and raised again for later tests."""
    cache = stack.setdefault("_walk_snapshots", {})
    entry = cache.get(name)
    if entry is None:
        try:
            result = walk(stack)
        except pytest.skip.Exception as exc:
            cache[name] = ("skip", str(exc))
            raise
        _stop_engine(stack)
        snap = _Snapshot(stack["engine_data"])
        _start_engine(stack)
        snap.probed = probe(stack)
        cache[name] = ("ok", snap, result)
        return result
    if entry[0] == "skip":
        pytest.skip(entry[1])
    _, snap, result = entry
    _stop_engine(stack)
    restore_tree(snap.dir, stack["engine_data"])
    assert_tree_matches(stack["engine_data"], snap.files, snap.digest)  # before the engine starts and can touch anything
    _start_engine(stack)
    now = probe(stack)
    assert now == snap.probed, f"the restored state is not the state the walk ended in: walked {snap.probed}, restored {now}"
    return result
