#!/usr/bin/env python3
"""ORW-1700: refuse a deploy artifact that holds anything but the build outputs it is allowed to carry.

The repository is public and the artifact is downloadable, so it must carry nothing internal or secret and nothing a box would
unpack somewhere it should not. Checks, on the tarball ci/pack_build_artifact.py wrote:
  - every member is a plain file (no directory entries, symlinks, hard links, devices or FIFOs);
  - every name is relative, has no `..` / `.` / empty segment and no backslash, and is MANIFEST.json, engine/dist/main.js,
    engine/dist/embedWorker.js or under play/dist/ (nothing from data/, node_modules/, .git/ ...);
  - no secret-looking file (.env*, *.pem, *.key, *.p12, *.pfx, id_rsa*, id_ed25519*, .npmrc, the updater's .orwell-* stamps);
  - no source map with an absolute or file: path, and no inline (data:) source map;
  - no private key, GitHub / AWS / OpenRouter token in any text member;
  - no internal address, host name or real user's /home path (the rules of ci/check_no_internal_details.py) in any text member;
  - MANIFEST.json is schema 1 for a 40-hex commit, its `files` are exactly the other members, with matching sha256 and size;
  - with --sha256-file, the tarball's own checksum matches that file.
Prints the member and the KIND of problem, never the matched text. Usage: check_build_artifact.py TARBALL [--sha256-file F]  (exit 1 on a problem)."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
import tarfile
from pathlib import Path, PurePosixPath

ENGINE_FILES = {"engine/dist/main.js", "engine/dist/embedWorker.js"}
SECRET_NAME = re.compile(r"^(\.env.*|.*\.pem|.*\.key|.*\.p12|.*\.pfx|id_rsa.*|id_ed25519.*|id_ecdsa.*|\.npmrc|\.netrc|\.orwell-.*)$", re.I)
FORBIDDEN_SEGMENTS = {"data", ".git", "node_modules", ".venv", ".orwell-data", "backups"}
SECRET_TEXT = [
    ("a private key", re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("a GitHub token", re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})")),
    ("an AWS access key", re.compile(rb"\bAKIA[0-9A-Z]{16}\b")),
    ("an OpenRouter key", re.compile(rb"\bsk-or-v1-[0-9a-f]{40,}")),
]
TEXT_SUFFIXES = (".js", ".mjs", ".css", ".html", ".json", ".map", ".txt", ".svg", ".webmanifest", ".xml")


def internal_rules():
    """The rules of ci/check_no_internal_details.py (one source of truth for what counts as internal)."""
    spec = importlib.util.spec_from_file_location("no_internal", Path(__file__).with_name("check_no_internal_details.py"))
    mod = importlib.util.module_from_spec(spec)
    old_argv = sys.argv
    sys.argv = [old_argv[0]]   # the module reads its ROOT from argv at import
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.argv = old_argv
    return mod.RULES


def name_problem(name: str) -> str | None:
    if not name or name.startswith("/") or "\\" in name:
        return "an absolute or malformed path"
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "a path with an empty, '.' or '..' segment"
    if name != "MANIFEST.json" and name not in ENGINE_FILES and not (name.startswith("play/dist/") and len(parts) > 2):
        return "a file that is not a listed build output"
    if any(p in FORBIDDEN_SEGMENTS for p in parts[:-1]):
        return "a path through a forbidden directory"
    if SECRET_NAME.match(parts[-1]):
        return "a secret-looking file name"
    return None


def map_problem(data: bytes) -> str | None:
    try:
        m = json.loads(data)
    except ValueError:
        return "an unreadable source map"
    paths = [m.get("sourceRoot") or ""] + list(m.get("sources") or []) + [m.get("file") or ""]
    for p in paths:
        if isinstance(p, str) and (p.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", p) or p.startswith("file:")):
            return "a source map with an absolute path"
    return None


def check(tarball: Path, sha256_file: Path | None = None) -> list[str]:
    bad: list[str] = []
    blob = tarball.read_bytes()
    if sha256_file is not None:
        want = sha256_file.read_text().split()[0] if sha256_file.read_text().split() else ""
        if hashlib.sha256(blob).hexdigest() != want:
            bad.append(f"{tarball.name}: the checksum does not match {sha256_file.name}")
    rules = internal_rules()
    members: dict[str, bytes] = {}
    try:
        tar = tarfile.open(tarball, mode="r:gz")
    except (tarfile.TarError, OSError):
        return bad + [f"{tarball.name}: not a gzip tarball"]
    with tar:
        for info in tar.getmembers():
            name = info.name
            if not info.isreg():
                bad.append(f"{name}: not a plain file")
                continue
            why = name_problem(name)
            if why:
                bad.append(f"{name}: {why}")
                continue
            if name in members:
                bad.append(f"{name}: listed twice")
                continue
            members[name] = tar.extractfile(info).read()
    for name, data in members.items():
        if name.endswith(".map"):
            why = map_problem(data)
            if why:
                bad.append(f"{name}: {why}")
        if not name.endswith(TEXT_SUFFIXES) and b"\0" in data[:4096]:
            continue   # binary (an image, a font)
        if re.search(rb"sourceMappingURL=data:", data):
            bad.append(f"{name}: an inline source map")
        for kind, rx in SECRET_TEXT:
            if rx.search(data):
                bad.append(f"{name}: {kind}")
        text = data.decode("utf-8", "replace")
        for kind, rx, allowed in rules:
            if any(not allowed(m) for m in rx.finditer(text)):
                bad.append(f"{name}: {kind}")
    if "MANIFEST.json" not in members:
        return bad + ["MANIFEST.json: missing"]
    try:
        man = json.loads(members["MANIFEST.json"])
    except ValueError:
        return bad + ["MANIFEST.json: not JSON"]
    if man.get("schema") != 1:
        bad.append("MANIFEST.json: not schema 1")
    if not re.fullmatch(r"[0-9a-f]{40}", str(man.get("commit", ""))):
        bad.append("MANIFEST.json: the commit is not a 40-hex sha")
    elif tarball.name not in (f"orwell-build-{man['commit']}.tar.gz",):
        bad.append(f"{tarball.name}: the name does not carry the manifest's commit")
    listed = man.get("files") if isinstance(man.get("files"), dict) else {}
    others = set(members) - {"MANIFEST.json"}
    for name in sorted(others - set(listed)):
        bad.append(f"{name}: not in the manifest")
    for name in sorted(set(listed) - others):
        bad.append(f"{name}: in the manifest but not in the tarball")
    for name in sorted(others & set(listed)):
        entry = listed[name] if isinstance(listed[name], dict) else {}
        if entry.get("sha256") != hashlib.sha256(members[name]).hexdigest() or entry.get("size") != len(members[name]):
            bad.append(f"{name}: does not match its manifest checksum / size")
    for name in sorted(ENGINE_FILES - others):
        bad.append(f"{name}: missing")
    return bad


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tarball", type=Path)
    ap.add_argument("--sha256-file", type=Path)
    args = ap.parse_args(argv)
    bad = check(args.tarball, args.sha256_file)
    for b in bad:
        print(f"::error::{b}")
    if bad:
        print(f"{len(bad)} problem(s) in {args.tarball.name}: the deploy artifact may carry only the listed build outputs (ORW-1700).")
        return 1
    print(f"{args.tarball.name}: no problems; it holds only the listed build outputs")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
