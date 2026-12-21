"""ORW-1700 slice 3 — the updater fetches and verifies the CI build artifact in SHADOW mode.

`build_artifact_fetch` (before the reset) finds the artifact of the target commit through the GitHub API, downloads it with the
deploy token on curl's STDIN, and verifies it: the API digest, the CI run it came from (this commit, main, push, ci.yml,
success), the tarball's own checksum, plain files with safe names only, and every file against MANIFEST.json.
`build_artifact_compare` (after the box's own build) checks the manifest's tree and inputs against HEAD and compares the box's
build with the artifact's. The box ALWAYS builds as before; each run logs exactly ONE `==> build artifact:` line, and the
update never fails because of any of this. An alert goes out only when this box verified an artifact before and this one
fails verification; never for a token without the Actions scope.

The functions are taken verbatim from the real updater and run in real bash against a small git checkout. The artifact is
packed by the real ci/pack_build_artifact.py and zipped as GitHub serves it; a fake `curl` (on PATH) plays the GitHub API and
logs its argv, so the tests also prove the token never reaches argv or the log. Name-agnostic: roles only.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
UPDATE = REPO / "deploy" / "orwell-update.sh"
PACK = REPO / "ci" / "pack_build_artifact.py"
TOKEN = "tok-" + "a1b2c3d4" * 4   # a stand-in deploy token; it must never appear in argv or in any output
NOT_INPUTS = "^(frontend|deploy|docs|tests|features|[.]github|[.]claude)$|[.]md$"

pytestmark = pytest.mark.skipif(any(shutil.which(t) is None for t in ("bash", "git", "tar")), reason="needs bash, git, tar")

_FAKE_CURL = r'''#!@PY@
import json, os, sys
args = sys.argv[1:]
with open(os.environ["CURL_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
cfg = sys.stdin.read() if "-K" in args else ""
with open(os.environ["CURL_LOG"] + ".auth", "a") as f:
    f.write("auth\n" if "Authorization: Bearer" in cfg else "anon\n")
out = args[args.index("-o") + 1] if "-o" in args else None
fmt = (args[args.index("-w") + 1] if "-w" in args else "").replace("\\n", "\n")   # curl expands \n in -w
url = [a for a in args if a.startswith("http")][-1]
d = os.environ["FAKE_API"]
route = ("relmeta" if "/releases/tags/" in url else "attest" if "/attestations/" in url else "bundle" if "/bundles/" in url else "runs" if "/actions/runs?" in url else "relsha" if "/releases/download/" in url and url.endswith(".sha256") else "reltgz" if "/releases/download/" in url
         else "zip" if url.endswith("/zip") else "list" if "/actions/artifacts?" in url else "jobs" if "/jobs?" in url
         else "run" if "/actions/runs/" in url else "other")
if route == "run" and os.path.exists(os.path.join(d, "run.%s.body" % url.rsplit("/", 1)[1])):
    route = "run.%s" % url.rsplit("/", 1)[1]   # a run body of its own for this run id
if route == "reltgz" and os.path.exists(os.path.join(d, "reltgz.after")):   # ORW-1700: the asset appears after N requests (a build still publishing)
    cnt = os.path.join(d, "reltgz.count")
    n = int(open(cnt).read()) + 1 if os.path.exists(cnt) else 1
    open(cnt, "w").write(str(n))
    if n <= int(open(os.path.join(d, "reltgz.after")).read()):
        open(os.path.join(d, "reltgz.late"), "w").write("")
        route = "reltgz404"
_n = os.path.join(d, route + ".n")   # ORW-1700: a route may answer its Nth call differently: <route>.<N>.body and/or <route>.<N>.code (a state read that fails once, a run not yet listed)
_k = int(open(_n).read()) + 1 if os.path.exists(_n) else 1
open(_n, "w").write(str(_k))
_seq = os.path.join(d, "%s.%d" % (route, _k))
if os.path.exists(_seq + ".body") or os.path.exists(_seq + ".code"):
    code = open(_seq + ".code").read().strip() if os.path.exists(_seq + ".code") else "200"
    body = open(_seq + ".body", "rb").read() if os.path.exists(_seq + ".body") else b"{}"
    if out:
        open(out, "wb").write(body)
    else:
        sys.stdout.buffer.write(body)
    sys.stdout.write(fmt.replace("%{http_code}", code))
    sys.exit(0)
if os.path.exists(os.path.join(d, route + ".timeout")):
    sys.exit(28)
code = (open(os.path.join(d, route + ".code")).read().strip() if os.path.exists(os.path.join(d, route + ".code"))
        else "404" if (route.startswith("rel") or route == "attest") and not os.path.exists(os.path.join(d, route + ".body")) else "200")   # ORW-1700: no release unless served (ORW-1728: nor its provenance)
body = open(os.path.join(d, route + ".body"), "rb").read() if os.path.exists(os.path.join(d, route + ".body")) else b"{}"
if out:
    open(out, "wb").write(body)
    sys.stdout.write(fmt.replace("%{http_code}", code))
else:
    sys.stdout.buffer.write(body)
    sys.stdout.write(fmt.replace("%{http_code}", code))
'''


def _git(cwd, *args):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _fn(text, name):
    return re.search(rf"^{name}\(\) \{{.*?^\}}", text, re.M | re.S).group(0)


def _region(text, start_prefix, stop_prefix):
    lines = text.splitlines()
    begin = next(i for i, ln in enumerate(lines) if ln.startswith(start_prefix))
    stop = next(i for i in range(begin + 1, len(lines)) if lines[i].startswith(stop_prefix))
    return "\n".join(lines[begin:stop])


def _sha(b):
    return hashlib.sha256(b).hexdigest()


class Rig:
    def __init__(self, root: Path):
        self.root, self.app, self.api, self.bin = root, root / "app", root / "api", root / "bin"
        for d in (self.app, self.api, self.bin):
            d.mkdir()
        self.state = root / "state"
        self.curl_log = root / "curl.log"
        (self.bin / "curl").write_text(_FAKE_CURL.replace("@PY@", sys.executable))
        (self.bin / "curl").chmod(0o755)
        a = self.app
        (a / "src").mkdir()
        (a / "src" / "main.ts").write_text("export {};\n")
        (a / "deploy").mkdir()
        (a / "deploy" / "orwell-update.sh").write_text(f"_ENGINE_NOT_INPUTS='{NOT_INPUTS}'\n")
        (a / "frontend" / "web").mkdir(parents=True)
        (a / "frontend" / "web" / "package.json").write_text("{}\n")
        (a / "frontend" / "static" / "js").mkdir(parents=True)
        (a / "frontend" / "static" / "js" / "markdown.js").write_text("export {};\n")
        (a / ".gitignore").write_text("dist/\nfrontend/web/dist/\nfrontend/web/dist.next/\n.orwell-artifact.*\n")
        _git(a, "init", "-q", "-b", "main")
        _git(a, "add", "-A")
        _git(a, "commit", "-qm", "c")
        self.sha = _git(a, "rev-parse", "HEAD")
        # the box's own build (what `npm run build` and the /play build leave), and the CI build of the same commit
        (a / "dist").mkdir()
        (a / "dist" / "main.js").write_text("engine();\n")
        (a / "dist" / "embedWorker.js").write_text("worker();\n")
        (a / "frontend" / "web" / "dist" / "assets").mkdir(parents=True)
        (a / "frontend" / "web" / "dist" / "index.html").write_text("<html></html>\n")
        (a / "frontend" / "web" / "dist" / "assets" / "app.js").write_text("play();\n")
        r = subprocess.run([sys.executable, str(PACK), "--out", str(root / "packed"), "--repo", str(a)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        self.tgz_name = f"orwell-build-{self.sha}.tar.gz"
        self.tgz = (root / "packed" / self.tgz_name).read_bytes()
        # what the box's /play build stages for the commit point (with the updater's own stamp files)
        shutil.copytree(a / "frontend" / "web" / "dist", a / "frontend" / "web" / "dist.next")
        (a / "frontend" / "web" / "dist.next" / ".orwell-web-inputs").write_text("f" * 64 + "\n")
        self.serve()
        self.run_json()

    # ── the fake API ────────────────────────────────────────────────────────────────────────────────────
    def serve(self, tgz=None, sha_file=None, digest=None, extra_zip=None):
        tgz = self.tgz if tgz is None else tgz
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(self.tgz_name, tgz)
            z.writestr(self.tgz_name + ".sha256", sha_file if sha_file is not None else f"{_sha(tgz)}  {self.tgz_name}\n")
            for n, data in (extra_zip or {}).items():
                z.writestr(n, data)
        blob = buf.getvalue()
        (self.api / "zip.body").write_bytes(blob)
        self.list_json(digest=digest if digest is not None else "sha256:" + _sha(blob))

    def list_json(self, digest, name=None, artifacts=None):
        arts = artifacts if artifacts is not None else [self.artifact(77, 555, digest, name=name)]
        (self.api / "list.body").write_text(json.dumps({"total_count": len(arts), "artifacts": arts}))

    def artifact(self, aid, run, digest, *, name=None, created="2026-12-18T00:00:00Z", **wr):
        """One entry of the artifacts listing, shaped as GitHub returns it (workflow_run carries the run's sha, branch and repos)."""
        w = {"id": run, "head_sha": self.sha, "head_branch": "main", "repository_id": 4242, "head_repository_id": 4242}
        w.update(wr)
        return {"id": aid, "name": name or f"orwell-build-{self.sha}", "expired": False, "created_at": created, "digest": digest,
                "workflow_run": w}

    def digest(self):
        return "sha256:" + _sha((self.api / "zip.body").read_bytes())

    def run_json(self, run_id=None, **over):
        run = {"id": run_id or 555, "head_sha": self.sha, "head_branch": "main", "event": "push", "path": ".github/workflows/ci.yml",
               "status": "completed", "conclusion": "success"}
        run.update(over)
        (self.api / (f"run.{run_id}.body" if run_id else "run.body")).write_text(json.dumps(run))
        if not run_id:
            self.jobs_json()

    def jobs_json(self, status="completed", conclusion="success", missing=False):
        jobs = [{"id": 1, "name": "ci-gate", "status": "completed", "conclusion": "success", "run_attempt": 1}]
        if not missing:
            jobs.append({"id": 2, "name": "build-artifact", "status": status, "conclusion": conclusion, "run_attempt": 1})
        (self.api / "jobs.body").write_text(json.dumps({"total_count": len(jobs), "jobs": jobs}))

    def repack(self, *, manifest=None, members=None, drop=()):
        """A tarball like the real one, with the manifest / members changed (and the checksum file kept consistent)."""
        src = tarfile.open(fileobj=io.BytesIO(self.tgz), mode="r:gz")
        files = {m.name: src.extractfile(m).read() for m in src.getmembers()}
        man = json.loads(files["MANIFEST.json"])
        man.update(manifest or {})
        files["MANIFEST.json"] = json.dumps(man).encode()
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as t:
            for n, data in files.items():
                if n in drop:
                    continue
                info = tarfile.TarInfo(n)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
            for info in members or ():
                t.addfile(info)
        return raw.getvalue()

    # ── one update's worth of the shadow check ──────────────────────────────────────────────────────────
    def run(self, env=None, between=""):
        text = UPDATE.read_text()
        lib = "\n".join([_fn(text, "lowprio"), _fn(text, "_api_note"), _fn(text, "_api_calls_summary"), _fn(text, "ci_gate_api"), _fn(text, "ci_gate_repo"),
                         _region(text, "# ── ORW-229 — fast updates:", "# Put the tree back on $1")])
        (self.root / "lib.sh").write_text(lib + "\n")
        web = self.app / "frontend" / "web"
        full = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.root), "LANG": "C.UTF-8", "CURL_LOG": str(self.curl_log),
                "FAKE_API": str(self.api), "ORWELL_CI_API": "https://api.example.invalid", "ORWELL_CI_REPO": "owner/repo",
                "GIT_TOKEN": TOKEN, "ORWELL_ARTIFACT_STATE_DIR": str(self.state), "ORWELL_UPDATE_LOWPRIO": "0",
                "ORWELL_ARTIFACT_UNKNOWN_SECONDS": "0", "ORWELL_ARTIFACT_FIRST_STATE_READ": "0",   # a test that never serves the CI state must not sit out the real 60 s grace
                "GIT_CONFIG_GLOBAL": "/dev/null"}
        full.update(env or {})
        script = (f"set -euo pipefail; APP_DIR='{self.app}'; PLAY_DIR='{web}'; PLAY_DIST='{web}/dist'; PLAY_NEXT='{web}/dist.next'; "
                  f"PLAY_STAMP=.orwell-web-inputs; __INSTALL_RECIPE_FP=test; update_defer_alert() {{ echo \"HOOK $1\" >> '{self.root}/hook.log'; }}; "
                  f". '{self.root}/lib.sh'; build_artifact_fetch '{self.sha}' || true; {between} build_artifact_compare || true; "
                  f"[[ -z \"$ART_TMP\" ]] || echo LEFTOVER; echo SHADOW-DONE")
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=120, env=full)
        out = r.stdout + r.stderr
        assert r.returncode == 0 and "SHADOW-DONE" in r.stdout and "LEFTOVER" not in r.stdout, out
        assert TOKEN not in out
        lines = [ln for ln in out.splitlines() if ln.startswith("==> build artifact:")]
        assert len(lines) == 1, out
        assert not list(self.app.glob(".orwell-artifact.*")), "the download dir outlived the check"
        return lines[0], out

    def argv_log(self):
        return self.curl_log.read_text() if self.curl_log.exists() else ""

    def hook(self):
        p = self.root / "hook.log"
        return p.read_text() if p.exists() else ""


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def test_a_verified_artifact_that_matches_the_box_build(rig):
    line, out = rig.run()
    assert line == "==> build artifact: verified and byte-identical"
    # the token went to curl on stdin for the download (an authenticated request), never in argv
    assert TOKEN not in rig.argv_log()
    assert "auth" in (rig.curl_log.parent / "curl.log.auth").read_text()
    assert (rig.state / "build-artifact-verified").read_text().strip() == rig.sha
    # the box's build is untouched
    assert (rig.app / "dist" / "main.js").read_text() == "engine();\n"


def test_a_box_build_that_differs_is_named(rig):
    line, _ = rig.run(between=f"printf 'other();\\n' > '{rig.app}/dist/main.js'; printf 'x' > '{rig.app}/frontend/web/dist.next/assets/app.js';")
    assert line == "==> build artifact: verified, differs: engine/dist/main.js, play/dist/assets/app.js"


def test_no_box_play_build_is_said_not_a_difference(rig):
    shutil.rmtree(rig.app / "frontend" / "web" / "dist.next")
    line, _ = rig.run()
    assert line == "==> build artifact: verified and byte-identical (/play not compared: no box build of this commit)"


def _expect_not_used(rig, reason, *, alert=False, **kw):
    line, out = rig.run(**kw)
    assert line == f"==> build artifact: not used ({reason})", out
    assert ("ALERT:" in out) == alert, out
    assert bool(rig.hook()) == alert
    assert not (rig.state / "build-artifact-verified").exists() or alert
    assert TOKEN not in rig.argv_log()
    return out


@pytest.mark.parametrize("case,reason", [
    ("bad-digest", "the download does not match the artifact digest"),
    ("no-digest", "the artifact has no sha256 digest"),
    ("checksum-file", "the tarball does not match its checksum file"),
    ("extra-in-zip", "the download holds other files than the tarball and its checksum"),
    ("symlink", "the tarball holds a link, device or FIFO"),
    ("device", "the tarball holds a link, device or FIFO"),
    ("dotdot", "the tarball holds an absolute or .. path"),
    ("manifest-sha", "the manifest names another commit"),
    ("missing-file", "the files do not match the manifest"),
    ("file-hash", "a file does not match its manifest checksum"),
    ("tree", "the manifest tree is not this checkout"),
    ("engine-inputs", "the manifest engine inputs are not this checkout"),
    ("play-inputs", "the manifest /play inputs are not this checkout"),
])
def test_an_artifact_that_fails_verification_is_not_used_and_the_box_build_stands(rig, case, reason):
    man = json.loads(tarfile.open(fileobj=io.BytesIO(rig.tgz), mode="r:gz").extractfile("MANIFEST.json").read())
    if case == "bad-digest":
        rig.serve(digest="sha256:" + "0" * 64)
    elif case == "no-digest":
        rig.serve(digest="")
    elif case == "checksum-file":
        rig.serve(sha_file="0" * 64 + "  x\n")
    elif case == "extra-in-zip":
        rig.serve(extra_zip={".env": "x"})
    elif case in ("symlink", "device", "dotdot"):
        info = tarfile.TarInfo({"symlink": "play/dist/evil.js", "device": "play/dist/dev", "dotdot": "play/dist/../../x"}[case])
        if case == "symlink":
            info.type, info.linkname = tarfile.SYMTYPE, "/etc/hostname"
        elif case == "device":
            info.type = tarfile.CHRTYPE
        rig.serve(tgz=rig.repack(members=[info]))
    elif case == "manifest-sha":
        rig.serve(tgz=rig.repack(manifest={"commit": "c" * 40}))
    elif case == "missing-file":
        rig.serve(tgz=rig.repack(drop={"play/dist/assets/app.js"}))
    elif case == "file-hash":
        files = dict(man["files"])
        files["engine/dist/main.js"] = {"sha256": "0" * 64, "size": 1}
        rig.serve(tgz=rig.repack(manifest={"files": files}))
    elif case == "tree":
        rig.serve(tgz=rig.repack(manifest={"tree": "d" * 40}))
    elif case == "engine-inputs":
        inputs = json.loads(json.dumps(man["inputs"]))
        inputs["engine"]["entries"] = inputs["engine"]["entries"][:-1]
        rig.serve(tgz=rig.repack(manifest={"inputs": inputs}))
    elif case == "play-inputs":
        inputs = json.loads(json.dumps(man["inputs"]))
        inputs["play"]["frontend/web"] = "e" * 40
        rig.serve(tgz=rig.repack(manifest={"inputs": inputs}))
    # no alert on a box that never verified an artifact …
    _expect_not_used(rig, reason)
    # … and an alert (log line + the updater's alert hook) once a verified fetch has worked on this box before
    rig.state.mkdir(exist_ok=True)
    (rig.state / "build-artifact-verified").write_text("x\n")
    out = _expect_not_used(rig, reason, alert=True)
    assert "FAILED verification" in out and rig.sha[:12] in out


@pytest.mark.parametrize("case,reason", [
    ("403", "the deploy token cannot download build artifacts (HTTP 403)"),
    ("404", "the deploy token cannot download build artifacts (HTTP 404)"),
    ("no-artifact", "no artifact for this commit"),
    ("expired", "no artifact for this commit"),
    ("timeout", "the download timed out"),
    ("list-error", "cannot list the artifacts: HTTP 500 (curl rc 0)"),
    ("pending", "its build-artifact job has not finished"),
    ("job-failed", "its build-artifact job did not succeed (failure)"),
    ("job-missing", "its CI run has no build-artifact job"),
    ("jobs-error", "cannot read its CI jobs: HTTP 500 (curl rc 0)"),
    # a run that is not a push of ci.yml on main at the target is not ours: skipped, never a verification failure (these alerted before)
    ("run-sha", "its CI run has head_sha the wrong value"),
    ("run-branch", "its CI run has head_branch 'feature'"),
    ("run-event", "its CI run has event 'pull_request'"),
    ("run-workflow", "it was not built by .github/workflows/ci.yml"),
    ("run-error", "cannot read its CI run: HTTP 500 (curl rc 0)"),
    # artifacts of this name from other runs (a pull request, a fork, another commit) are not candidates at all
    ("only-pr-run", "no artifact for this commit"),
    ("only-fork", "no artifact for this commit"),
    ("only-other-sha", "no artifact for this commit"),
    ("off", "the shadow check is off"),
])
def test_an_artifact_that_cannot_be_had_is_not_used_and_never_alerts(rig, case, reason):
    rig.state.mkdir()
    (rig.state / "build-artifact-verified").write_text("x\n")   # even a box that verified before: no alert for these
    env = None
    if case in ("403", "404"):
        (rig.api / "zip.code").write_text(case)
    elif case == "no-artifact":
        rig.list_json(digest="", artifacts=[])
    elif case == "expired":
        rig.list_json(digest="", artifacts=[{**rig.artifact(1, 555, rig.digest()), "expired": True}])
    elif case == "timeout":
        (rig.api / "zip.timeout").write_text("")
    elif case == "list-error":
        (rig.api / "list.code").write_text("500")
    elif case == "pending":
        rig.jobs_json(status="in_progress", conclusion=None)
    elif case == "job-failed":
        rig.jobs_json(conclusion="failure")
    elif case == "job-missing":
        rig.jobs_json(missing=True)
    elif case == "jobs-error":
        (rig.api / "jobs.code").write_text("500")
    elif case == "run-error":
        (rig.api / "run.code").write_text("500")
    elif case.startswith("run-"):
        rig.run_json(**{"run-sha": {"head_sha": "b" * 40}, "run-branch": {"head_branch": "feature"}, "run-event": {"event": "pull_request"},
                        "run-workflow": {"path": ".github/workflows/other.yml"}}[case])
    elif case == "only-pr-run":
        rig.list_json(digest="", artifacts=[rig.artifact(78, 999, rig.digest(), head_branch="feature")])
    elif case == "only-fork":
        rig.list_json(digest="", artifacts=[rig.artifact(78, 999, rig.digest(), head_repository_id=9999)])
    elif case == "only-other-sha":
        rig.list_json(digest="", artifacts=[rig.artifact(78, 999, rig.digest(), head_sha="b" * 40)])
    elif case == "off":
        env = {"ORWELL_UPDATE_ARTIFACT_SHADOW": "0"}
    line, out = rig.run(env=env)
    assert line == f"==> build artifact: not used ({reason})", out
    assert "ALERT" not in out and not rig.hook()
    if case == "off":
        assert rig.argv_log() == ""   # off means no request at all
    assert TOKEN not in rig.argv_log()


def test_the_token_never_reaches_argv_and_the_download_is_authenticated_on_stdin(rig):
    rig.run()
    calls = [json.loads(ln) for ln in rig.argv_log().splitlines()]
    assert calls, "no request was made"
    for argv in calls:
        assert TOKEN not in " ".join(argv)
        if any("/releases/download/" in x for x in argv):
            assert "-K" not in argv   # ORW-1700: a release asset of the public repository is fetched with no token at all
            continue
        assert "-K" in argv and argv[argv.index("-K") + 1] == "-"
    dl = [a for a in calls if any(x.endswith("/actions/artifacts/77/zip") for x in a)]
    assert len(dl) == 1 and "-L" in dl[0] and "--max-time" in dl[0]


def test_the_update_continues_under_set_e_when_everything_fails(rig):
    # every request fails at the network: the functions return, the run goes on, one line says why
    for route in ("list", "run", "zip"):
        (rig.api / f"{route}.timeout").write_text("")
    line, _ = rig.run(env={"ORWELL_CI_API": "https://api.example.invalid"})
    assert line.startswith("==> build artifact: not used (cannot list the artifacts:")


def test_the_updater_wires_the_shadow_check_around_the_build():
    text = UPDATE.read_text()
    fetch = text.index('build_artifact_fetch "$(git -C "$APP_DIR" rev-parse --verify --quiet "${TARGET}^{commit}"')
    assert text.index("\nfetch_target\n") < fetch < text.index('git -C "$APP_DIR" reset --hard "$TARGET"')
    compare = text.index("\nbuild_artifact_compare || true\n")
    assert text.index("\nbuild_play_app || true\n") < compare < text.index("orwell_apply_ownership \"$APP_DIR\" \"$SVC_USER\"")
    assert ' build_artifact_fetch "$(git' in text and "|| true\nfi" in text[fetch:fetch + 200]
    # the download's temp dir is removed on every exit path
    assert 'if [[ -n "${ART_TMP:-}" ]]; then rm -rf "$ART_TMP"; fi' in _fn(text, "on_update_exit")


# ── the two false alerts a review found in #4629, as regression cases ──────────────────────────────────────────

def _verified_before(rig):
    rig.state.mkdir(exist_ok=True)
    (rig.state / "build-artifact-verified").write_text("x\n")


def test_a_newer_same_name_artifact_from_another_run_does_not_hide_the_real_one(rig):
    """The review's probe: the real artifact 77 (run 555) and a newer same-name 78 from a pull_request run (999). Before the fix 78 was
    picked, rejected by the run check, 77 never tried, and a box that verified before raised a false ALERT."""
    _verified_before(rig)
    real = rig.artifact(77, 555, rig.digest())
    spoof = {"id": 78, "name": real["name"], "expired": False, "created_at": "2026-12-18T01:00:00Z", "digest": "sha256:" + "1" * 64,
             "workflow_run": {"id": 999}}
    rig.list_json(digest=None, artifacts=[real, spoof])
    rig.run_json(run_id=999, event="pull_request", head_sha="f" * 40)
    line, out = rig.run()
    assert line == "==> build artifact: verified and byte-identical", out
    assert "ALERT" not in out and not rig.hook()
    assert "/actions/artifacts/77/zip" in rig.argv_log() and "/actions/artifacts/78/" not in rig.argv_log()
    assert "/actions/runs/999" not in rig.argv_log()


@pytest.mark.parametrize("spoof", ["pull-request", "fork", "same-repo-dispatch"])
def test_spoofs_of_the_name_are_skipped_and_the_real_artifact_is_verified(rig, spoof):
    """Newer artifacts named orwell-build-<target> from: a pull_request run of a branch; a fork's pull request from its own main (same sha,
    head_branch main, another head repository); and a same-repo run on main that is not a push of ci.yml."""
    _verified_before(rig)
    real = rig.artifact(77, 555, rig.digest())
    late = "2026-12-18T02:00:00Z"
    evil = {"pull-request": rig.artifact(78, 999, "sha256:" + "1" * 64, created=late, head_branch="feature"),
            "fork": rig.artifact(78, 999, "sha256:" + "1" * 64, created=late, head_repository_id=9999),
            "same-repo-dispatch": rig.artifact(78, 999, "sha256:" + "1" * 64, created=late)}[spoof]
    rig.list_json(digest=None, artifacts=[evil, real])
    rig.run_json(run_id=999, event="workflow_dispatch")
    line, out = rig.run()
    assert line == "==> build artifact: verified and byte-identical", out
    assert "ALERT" not in out and not rig.hook()
    assert "/actions/artifacts/78/" not in rig.argv_log()
    # only the same-repo run on main at the target is even looked at, and the run check skips it
    assert ("/actions/runs/999" in rig.argv_log()) == (spoof == "same-repo-dispatch")


def test_a_run_that_failed_outside_ci_gate_still_verifies_its_artifact(rig):
    """The review's second probe: a legitimate push run on main whose run-level conclusion is failure (a job outside ci-gate.needs failed,
    e.g. the non-blocking a11y matrix) while its build-artifact job succeeded. Before the fix: not used + a false ALERT."""
    _verified_before(rig)
    rig.run_json(conclusion="failure")
    line, out = rig.run()
    assert line == "==> build artifact: verified and byte-identical", out
    assert "ALERT" not in out and not rig.hook()


def test_a_failed_build_artifact_job_is_not_used_without_an_alert(rig):
    _verified_before(rig)
    rig.run_json(conclusion="failure")
    rig.jobs_json(conclusion="failure")
    line, out = rig.run()
    assert line == "==> build artifact: not used (its build-artifact job did not succeed (failure))", out
    assert "ALERT" not in out and not rig.hook()
    assert "/zip" not in rig.argv_log()   # nothing downloaded
