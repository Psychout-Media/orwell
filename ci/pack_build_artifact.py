#!/usr/bin/env python3
"""ORW-1700: pack the deploy artifact of one commit: the engine bundle and the /play build, so an update need not build them on the box.

Run from a checkout AFTER the builds (`npm ci && npm run build`, and in frontend/web `npm ci --ignore-scripts && npm run build`).
Writes <out>/orwell-build-<sha40>.tar.gz and <out>/orwell-build-<sha40>.tar.gz.sha256 ("<hex>  <name>", for `sha256sum -c`).

The tarball holds plain files only, in a fixed order, with fixed owner/mode/time, so the same build packs to the same bytes:
  MANIFEST.json                      what the box checks before it uses anything (schema 1, below)
  engine/dist/main.js                the engine bundle (`npm run build`)
  engine/dist/embedWorker.js         the embedding worker bundle
  play/dist/**                       the /play build (frontend/web/dist), present when the commit has frontend/web/package.json

MANIFEST.json: schema, commit, tree (HEAD^{tree}), inputs (what the box recomputes from its own checkout before trusting the
build: the `git ls-tree HEAD` entries the updater counts as engine inputs, filtered by the updater's own _ENGINE_NOT_INPUTS
pattern, read from deploy/orwell-update.sh so the two cannot drift; and the tree ids of frontend/web and frontend/static/js),
tools (node, npm, esbuild, vite versions), run (the GitHub run id/attempt when packed in CI, else null) and files
(sha256 + size of every other member). Nothing else goes in: no environment, no host or path of the machine that packed it.

Usage: pack_build_artifact.py --out DIR [--repo DIR]   (exit 1 with a message when a build output is missing)."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

SCHEMA = 1
ENGINE_FILES = ("main.js", "embedWorker.js")
UPDATER = "deploy/orwell-update.sh"
PLAY_INPUTS = ("frontend/web", "frontend/static/js")


class PackError(Exception):
    pass


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def engine_not_inputs(repo: Path) -> str:
    """The updater's own pattern for top-level entries that never reach dist/ or node_modules."""
    text = (repo / UPDATER).read_text(encoding="utf-8")
    m = re.search(r"^_ENGINE_NOT_INPUTS='([^']*)'$", text, re.M)
    if not m:
        raise PackError(f"{UPDATER} has no _ENGINE_NOT_INPUTS='...' line")
    return m.group(1)


def engine_inputs(repo: Path, pattern: str) -> list[str]:
    rx = re.compile(pattern)
    out = []
    for line in git(repo, "ls-tree", "HEAD").splitlines():
        name = line.split("\t", 1)[1]
        if not rx.search(name):
            out.append(line)
    return out


def tool_version(cmd: list[str]) -> str | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def package_version(path: Path) -> str | None:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError):
        return None


def collect(repo: Path) -> dict[str, Path]:
    """Archive name -> file on disk, for every build output that goes in."""
    files: dict[str, Path] = {}
    for name in ENGINE_FILES:
        p = repo / "dist" / name
        if not p.is_file() or p.is_symlink():
            raise PackError(f"dist/{name} is missing: run `npm run build` first")
        files[f"engine/dist/{name}"] = p
    if (repo / "frontend/web/package.json").is_file():
        root = repo / "frontend/web/dist"
        if not (root / "index.html").is_file():
            raise PackError("frontend/web/dist/index.html is missing: run `npm run build` in frontend/web first")
        for dirpath, dirnames, filenames in os.walk(root):
            for d in dirnames:
                if (Path(dirpath) / d).is_symlink():
                    raise PackError(f"the /play build holds a symlink: {Path(dirpath, d).relative_to(repo)}")
            for f in filenames:
                p = Path(dirpath) / f
                if p.is_symlink() or not p.is_file():
                    raise PackError(f"the /play build holds something other than a plain file: {p.relative_to(repo)}")
                files["play/dist/" + p.relative_to(root).as_posix()] = p
    return files


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest(repo: Path, files: dict[str, bytes]) -> dict:
    commit = git(repo, "rev-parse", "HEAD").strip()
    pattern = engine_not_inputs(repo)
    entries = engine_inputs(repo, pattern)
    play = {}
    for p in PLAY_INPUTS:
        oid = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"HEAD:{p}"], capture_output=True, text=True).stdout.strip()
        play[p] = oid or None
    run_id = os.environ.get("GITHUB_RUN_ID")
    return {
        "schema": SCHEMA,
        "commit": commit,
        "tree": git(repo, "rev-parse", "HEAD^{tree}").strip(),
        "inputs": {
            "engine": {"not_inputs": pattern, "entries": entries, "sha256": sha256(("\n".join(entries) + "\n").encode())},
            "play": play,
        },
        "tools": {
            "node": tool_version(["node", "-v"]),
            "npm": tool_version(["npm", "-v"]),
            "esbuild": package_version(repo / "node_modules/esbuild/package.json"),
            "vite": package_version(repo / "frontend/web/node_modules/vite/package.json"),
        },
        "run": {"id": run_id, "attempt": os.environ.get("GITHUB_RUN_ATTEMPT")} if run_id else None,
        "files": {name: {"sha256": sha256(data), "size": len(data)} for name, data in sorted(files.items())},
    }


def pack(repo: Path, out: Path) -> Path:
    paths = collect(repo)
    data = {name: p.read_bytes() for name, p in paths.items()}
    man = manifest(repo, data)
    mtime = int(git(repo, "log", "-1", "--format=%ct", "HEAD").strip())
    members = [("MANIFEST.json", (json.dumps(man, indent=2, sort_keys=True) + "\n").encode())] + sorted(data.items())
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, blob in members:
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(blob), 0o644, mtime
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(blob))
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"orwell-build-{man['commit']}.tar.gz"
    gz = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gz, compresslevel=9, mtime=0) as g:
        g.write(raw.getvalue())
    dest.write_bytes(gz.getvalue())
    (out / (dest.name + ".sha256")).write_text(f"{sha256(gz.getvalue())}  {dest.name}\n")
    return dest


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--repo", default=Path.cwd(), type=Path)
    args = ap.parse_args(argv)
    try:
        dest = pack(args.repo.resolve(), args.out)
    except (PackError, subprocess.CalledProcessError) as e:
        print(f"::error::{e}")
        return 1
    print(f"packed {dest.name}: {dest.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
