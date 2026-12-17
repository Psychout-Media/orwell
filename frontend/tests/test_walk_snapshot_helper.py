"""ORW-414: the pure copy/verify logic of _walk_snapshot (no browser, no engine)."""
from __future__ import annotations

import os

import pytest

from _walk_snapshot import _Snapshot, assert_tree_matches, digest_tree, first_difference, restore_tree


def _write(root, rel, data):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def _data(tmp_path):
    d = str(tmp_path / "data")
    _write(d, "a.json", b"one")
    _write(d, "sub/b.json", b"two")
    os.makedirs(os.path.join(d, "empty"))
    return d


def test_digest_is_stable_and_sees_content_and_paths(tmp_path):
    d = _data(tmp_path)
    first, _ = digest_tree(d)
    assert digest_tree(d)[0] == first
    _write(d, "a.json", b"One")
    assert digest_tree(d)[0] != first


def test_restore_puts_back_changed_removed_and_leftover_files(tmp_path):
    d = _data(tmp_path)
    snap = _Snapshot(d)
    _write(d, "a.json", b"changed")
    os.remove(os.path.join(d, "sub", "b.json"))
    _write(d, "leftover/c.json", b"from an earlier test")
    with pytest.raises(AssertionError):
        assert_tree_matches(d, snap.files, snap.digest)
    restore_tree(snap.dir, d)
    assert_tree_matches(d, snap.files, snap.digest)
    assert os.path.isdir(os.path.join(d, "empty"))


def test_a_tampered_file_after_restore_fails_loudly_naming_the_first_differing_file(tmp_path):
    d = _data(tmp_path)
    snap = _Snapshot(d)
    restore_tree(snap.dir, d)
    _write(d, "sub/b.json", b"tampered")
    with pytest.raises(AssertionError, match=r"sub/b\.json: bytes differ"):
        assert_tree_matches(d, snap.files, snap.digest)


def test_a_leftover_and_a_missing_file_are_named(tmp_path):
    d = _data(tmp_path)
    _, base = digest_tree(d)
    _write(d, "zz.json", b"x")
    assert "zz.json: in the data dir, not in the snapshot" in first_difference(base, digest_tree(d)[1])
    os.remove(os.path.join(d, "zz.json"))
    os.remove(os.path.join(d, "a.json"))
    assert "a.json: in the snapshot, missing" in first_difference(base, digest_tree(d)[1])


def test_the_snapshot_is_independent_of_later_writes(tmp_path):
    d = _data(tmp_path)
    snap = _Snapshot(d)
    _write(d, "a.json", b"later")
    assert digest_tree(snap.dir)[0] == snap.digest
