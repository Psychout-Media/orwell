"""ORW-1700 — the real swap: a verified CI build artifact STANDS IN for the box's own build.

CI publishes each main commit's artifact as a release asset (`build-<sha>`: the tarball and its .sha256). The updater fetches it with NO token
(a release asset of the public repository needs none), verifies it, and after the reset checks the manifest against its own checkout. Only then
the engine is installed from it (runtime dependencies only, the two verified bundles in dist/) and /play is staged from it: no esbuild, no vite,
no dev chain on the box. ANY failure (no release, a bad checksum, a manifest that is not this checkout, the switch off) leaves the box's own build
path exactly as it was: the functions return 1 / do nothing and the caller builds as before.

The functions are taken verbatim from the real updater (see test_orw1700_artifact_shadow.py for the rig: a real git checkout, the real packer,
a fake curl on PATH). Name-agnostic: roles only.
"""
import json
import os
import re
import shutil

import pytest

from test_orw1700_artifact_shadow import Rig, UPDATE, TOKEN, _sha  # noqa: F401  (the shared rig)

pytestmark = pytest.mark.skipif(any(shutil.which(t) is None for t in ("bash", "git", "tar")), reason="needs bash, git, tar")

FP = "e" * 64


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    # the box before the update: an OLD build in dist/ and no /play build staged yet
    (r.app / "dist" / "main.js").write_text("old-engine();\n")
    (r.app / "dist" / "embedWorker.js").write_text("old-worker();\n")
    shutil.rmtree(r.app / "frontend" / "web" / "dist.next")
    (r.bin / "npm").write_text("#!/bin/sh\necho \"npm $*\" >> \"$CURL_LOG.npm\"\n")
    (r.bin / "npm").chmod(0o755)
    r.serve_release()
    return r


def _serve_release(self, tgz=None, sha_text=None, sha_status=None):
    tgz = self.tgz if tgz is None else tgz
    (self.api / "reltgz.body").write_bytes(tgz)
    (self.api / "relsha.body").write_text(sha_text if sha_text is not None else f"{_sha(tgz)}  {self.tgz_name}\n")
    if sha_status:
        (self.api / "relsha.code").write_text(sha_status)
    # ORW-1728: the release's own record (the CI bot uploaded the asset) and the build-provenance attestation for its digest
    (self.api / "relmeta.body").write_text(json.dumps(release_meta(self, tgz)))
    (self.api / "attest.body").write_text(json.dumps(attestations(self, tgz)))


REPO_SLUG = "owner/repo"   # the rig's ORWELL_CI_REPO


def release_meta(rig, tgz, *, uploader="github-actions[bot]", kind="Bot", digest=None):
    asset = {"name": rig.tgz_name, "uploader": {"login": uploader, "type": kind}, "digest": digest or "sha256:" + _sha(tgz), "state": "uploaded"}
    side = {"name": rig.tgz_name + ".sha256", "uploader": {"login": "github-actions[bot]", "type": "Bot"}, "state": "uploaded"}
    return {"tag_name": f"build-{rig.sha}", "assets": [asset, side]}



def _der(tag: int, body: bytes) -> bytes:
    n = len(body)
    return bytes([tag]) + (bytes([n]) if n < 128 else bytes([0x81, n]) if n < 256 else bytes([0x82]) + n.to_bytes(2, "big")) + body


def _oid(dotted: str) -> bytes:
    a = [int(x) for x in dotted.split(".")]
    out = bytes([a[0] * 40 + a[1]])
    for v in a[2:]:
        chunk = [v & 0x7f]
        v >>= 7
        while v:
            chunk.insert(0, 0x80 | (v & 0x7f)); v >>= 7
        out += bytes(chunk)
    return _der(0x06, out)


def make_cert(san_uri, digest, *, uris=None) -> bytes:
    """A certificate in the real Fulcio shape (read from a release attestation, 12-20): tbsCertificate with a [3] extensions block holding the
    subjectAltName URI (tag 0x86), other extensions after it (so the URI is followed by a DER item starting 0x30), and the source repository
    digest as a UTF8String (OID 1.3.6.1.4.1.57264.1.13). Not signed: the updater reads the claims only (stated in deploy/README.md)."""
    def ext(oid, value):
        return _der(0x30, _oid(oid) + _der(0x04, value))
    sans = b"".join(_der(0x86, u.encode()) for u in (uris if uris is not None else [san_uri]))
    exts = _der(0x30, ext("2.5.29.15", b"\x03\x02\x07\x80") + ext("2.5.29.17", _der(0x30, sans))
                + ext("1.3.6.1.4.1.57264.1.1", b"https://token.actions.githubusercontent.com")
                + (ext("1.3.6.1.4.1.57264.1.13", _der(0x0c, digest.encode())) if digest is not None else b"")
                + ext("1.3.6.1.4.1.57264.1.14", _der(0x0c, b"refs/heads/main")))
    tbs = _der(0x30, _der(0xa0, _der(0x02, b"\x02")) + _der(0x02, b"\x01") + _der(0x30, _oid("1.2.840.10045.4.3.3")) + _der(0x30, b"")
               + _der(0xa3, exts))
    return _der(0x30, tbs + _der(0x30, _oid("1.2.840.10045.4.3.3")) + _der(0x03, b"\x00sig"))

def attestation(rig, tgz, *, subject=None, workflow=None, commit=None, cert=None):
    import base64
    url = f"https://github.com/{REPO_SLUG}"
    stmt = {"_type": "https://in-toto.io/Statement/v1", "predicateType": "https://slsa.dev/provenance/v1",
            "subject": [{"name": rig.tgz_name, "digest": {"sha256": subject or _sha(tgz)}}],
            "predicate": {"buildDefinition": {
                "externalParameters": {"workflow": workflow or {"ref": "refs/heads/main", "repository": url, "path": ".github/workflows/ci.yml"}},
                "resolvedDependencies": [{"uri": f"git+{url}@refs/heads/main", "digest": {"gitCommit": commit or rig.sha}}]}}}
    der = cert if cert is not None else make_cert(f"{url}/.github/workflows/ci.yml@refs/heads/main", rig.sha)
    return {"repository_id": 4242, "bundle": {"mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {"certificate": {"rawBytes": base64.b64encode(der).decode()}},
            "dsseEnvelope": {"payload": base64.b64encode(json.dumps(stmt).encode()).decode(), "payloadType": "application/vnd.in-toto+json"}}}


def attestations(rig, tgz, **kw):
    return {"attestations": [attestation(rig, tgz, **kw)]}


Rig.serve_release = _serve_release

# stubs for what the real script defines outside the region the rig loads
_STUBS = ('DIST_STAMP=.orwell-build-sha; ENGINE_DIRTY=0; DIST_DIRTY=0; stamp_dist() { git -C "$APP_DIR" rev-parse HEAD > "${APP_DIR}/dist/${DIST_STAMP}"; }; '
          'play_source_fp() { printf "%s\\n" "src-fp"; }; ')


def _use(rig, plan="chain", env=None):
    frag = (f"{_STUBS} build_artifact_check || true; "
            f"if build_artifact_install_engine {plan}; then echo ENGINE=artifact; else echo ENGINE=box; fi; "
            f"if build_artifact_stage_play {FP}; then echo PLAY=artifact; else echo PLAY=box; fi; "
            f"echo \"DIRTY=$ENGINE_DIRTY/$DIST_DIRTY\"; ")
    return rig.run(env=env, between=frag)


def _npm(rig):
    p = rig.curl_log.parent / "curl.log.npm"
    return p.read_text() if p.exists() else ""


def test_a_verified_artifact_stands_in_for_the_engine_and_play_builds(rig):
    line, out = _use(rig, "chain")
    assert line == "==> build artifact: used (verified; engine from the artifact, /play from the artifact)", out
    assert "ENGINE=artifact" in out and "PLAY=artifact" in out
    assert (rig.app / "dist" / "main.js").read_text() == "engine();\n"            # the artifact's bundle, not the old one
    assert (rig.app / "dist" / "embedWorker.js").read_text() == "worker();\n"
    assert (rig.app / "dist" / ".orwell-build-sha").read_text().strip() == rig.sha
    staged = rig.app / "frontend" / "web" / "dist.next"
    assert (staged / "index.html").is_file() and (staged / "assets" / "app.js").read_text() == "play();\n"
    assert (staged / ".orwell-web-inputs").read_text().strip() == FP and (staged / ".orwell-web-inputs.src").read_text().strip() == "src-fp"
    assert _npm(rig) == ""                                                         # no npm at all: the tree was already the runtime tree
    assert (rig.state / "build-artifact-verified").read_text().strip() == rig.sha
    assert "DIRTY=0/1" in out                                                      # dist is marked dirty (a later failure restores it); node_modules is not touched


def test_a_full_install_takes_only_the_runtime_dependencies(rig):
    line, out = _use(rig, "full")
    assert "ENGINE=artifact" in out and "DIRTY=1/1" in out, out
    assert _npm(rig).strip() == "npm ci --omit=dev"                               # no dev chain, no `npm run build`


def test_the_release_is_fetched_with_no_token_at_all(rig):
    _use(rig)
    calls = [json.loads(ln) for ln in rig.argv_log().splitlines()]
    rel = [a for a in calls if any("/releases/download/build-" in x for x in a)]
    assert len(rel) == 2                                                           # the tarball and its checksum file
    for argv in rel:
        assert "-K" not in argv and TOKEN not in " ".join(argv) and "Authorization" not in " ".join(argv)
    assert not any("/actions/" in x for a in calls for x in a)                     # a found release needs no Actions API call
    assert "auth" not in (rig.curl_log.parent / "curl.log.auth").read_text()


def test_a_bad_hash_falls_back_to_the_box_build(rig):
    rig.serve_release(sha_text="0" * 64 + f"  {rig.tgz_name}\n")
    line, out = _use(rig)
    assert line == "==> build artifact: not used (the tarball does not match its checksum file)", out
    assert "ENGINE=box" in out and "PLAY=box" in out
    assert (rig.app / "dist" / "main.js").read_text() == "old-engine();\n"        # nothing of the artifact reached the tree
    assert not (rig.app / "frontend" / "web" / "dist.next").exists()
    assert _npm(rig) == "" and "DIRTY=0/0" in out


def test_a_tarball_altered_after_its_checksum_was_made_falls_back(rig):
    evil = rig.repack(manifest={})                                                 # a different tarball, the checksum file kept as published
    (rig.api / "reltgz.body").write_bytes(evil)
    line, out = _use(rig)
    assert line == "==> build artifact: not used (the tarball does not match its checksum file)", out
    assert "ENGINE=box" in out and (rig.app / "dist" / "main.js").read_text() == "old-engine();\n"


def test_a_manifest_that_is_not_this_checkout_falls_back(rig):
    other = rig.repack(manifest={"tree": "f" * 40})
    rig.serve_release(tgz=other)
    line, out = _use(rig)
    assert line == "==> build artifact: not used (the manifest tree is not this checkout)", out
    assert "ENGINE=box" in out and "PLAY=box" in out and (rig.app / "dist" / "main.js").read_text() == "old-engine();\n"


def test_a_release_with_no_checksum_file_falls_back_without_an_alert(rig):
    rig.serve_release(sha_status="404")
    line, out = _use(rig)
    assert line.startswith("==> build artifact: not used (the release has no checksum file"), out
    assert "ALERT" not in out and "ENGINE=box" in out


def test_a_failed_runtime_install_leaves_the_build_to_the_box(rig):
    (rig.bin / "npm").write_text("#!/bin/sh\nexit 1\n")
    line, out = _use(rig, "full")
    assert "ENGINE=box" in out and (rig.app / "dist" / "main.js").read_text() == "old-engine();\n"


def test_the_switch_off_keeps_the_shadow_check_only(rig):
    line, out = _use(rig, env={"ORWELL_UPDATE_ARTIFACT": "0"})
    assert "ENGINE=box" in out and "PLAY=box" in out, out
    assert line.startswith("==> build artifact: verified"), line                 # the shadow comparison, as before
    assert (rig.app / "dist" / "main.js").read_text() == "old-engine();\n"


def test_no_release_for_the_commit_goes_on_to_the_actions_artifact(rig):
    (rig.api / "reltgz.body").unlink()
    (rig.api / "relsha.body").unlink()
    # the Actions artifact (the rig serves one) still verifies, and still STANDS IN: the swap does not depend on how it was fetched
    line, out = _use(rig)
    assert line == "==> build artifact: used (verified; engine from the artifact, /play from the artifact)", out


def test_the_updater_tries_the_artifact_first_and_keeps_the_build_path_as_the_fallback():
    text = UPDATE.read_text()
    use = text.index('build_artifact_install_engine "${ENGINE_PLAN%%:*}"')
    recipe = text.index("# >>> install-recipe", use)
    assert use < recipe < text.index("npm run build", recipe) < text.index("# <<< install-recipe", recipe)
    assert text.index("\nelse\n# >>> install-recipe", use) < recipe                # the box's build is the else branch, byte for byte
    assert re.search(r'build_artifact_stage_play "\$fp"', text) and text.index('build_artifact_stage_play "$fp"') < text.index('echo "==> building /play (frontend/web)')


# ── ORW-1700: the update is requested seconds after the merge; the asset appears minutes later ─────────────────────────────────────────────────
def _late(rig, after, *, jobs=("running", None), pub=None, wait="30"):
    """The release asset 404s for the first `after` requests. The run is found; its build job is in the given state."""
    (rig.api / "reltgz.after").write_text(str(after))
    (rig.api / "runs.body").write_text(json.dumps({"workflow_runs": [
        {"id": 555, "run_number": 9, "head_sha": rig.sha, "head_branch": "main", "event": "push", "path": ".github/workflows/ci.yml@refs/heads/main"}]}))
    status, concl = jobs
    js = [{"id": 2, "name": "build-artifact", "status": "in_progress" if status == "running" else "completed", "conclusion": concl, "run_attempt": 1}]
    if pub:
        js.append({"id": 3, "name": "publish-build-release", "status": pub, "conclusion": None, "run_attempt": 1})
    (rig.api / "jobs.body").write_text(json.dumps({"jobs": js}))
    return {"ORWELL_ARTIFACT_POLL_SECONDS": "1", "ORWELL_ARTIFACT_WAIT_SECONDS": wait}


def test_the_updater_waits_for_the_asset_while_its_build_is_still_running(rig):
    env = _late(rig, after=2)
    line, out = _use(rig, env=env)
    assert line == "==> build artifact: used (verified; engine from the artifact, /play from the artifact)", out
    assert "==> waiting for the CI build of" in out and out.count("==> waiting for the CI build") == 1
    assert "ENGINE=artifact" in out and (rig.app / "dist" / "main.js").read_text() == "engine();\n"


def test_the_wait_is_bounded_and_the_box_builds_when_the_asset_never_comes(rig):
    env = _late(rig, after=99, wait="2")
    (rig.api / "list.body").write_text(json.dumps({"total_count": 0, "artifacts": []}))   # and no Actions artifact either
    line, out = _use(rig, env=env)
    assert line.startswith("==> build artifact: not used (no artifact"), out
    assert "ENGINE=box" in out and (rig.app / "dist" / "main.js").read_text() == "old-engine();\n"
    assert int((rig.api / "reltgz.count").read_text()) <= 4                        # 1 + at most 2 polls (+ the last try), not an endless loop


def test_no_wait_when_the_build_job_failed(rig):
    env = _late(rig, after=99, jobs=("done", "failure"))
    (rig.api / "list.body").write_text(json.dumps({"total_count": 0, "artifacts": []}))
    line, out = _use(rig, env=env)
    assert "==> waiting for the CI build" not in out and ENGINE_BOX(out)
    assert int((rig.api / "reltgz.count").read_text()) == 1


def test_a_commit_with_no_ci_run_waits_only_the_short_unknown_grace_then_builds(rig):   # ORW-1700: it used to give up at once
    env = _late(rig, after=99)
    (rig.api / "runs.body").write_text(json.dumps({"workflow_runs": []}))
    (rig.api / "list.body").write_text(json.dumps({"total_count": 0, "artifacts": []}))
    env.update({"ORWELL_ARTIFACT_UNKNOWN_SECONDS": "2", "ORWELL_ARTIFACT_STATE_RECHECK": "1"})
    line, out = _use(rig, env=env)
    assert ENGINE_BOX(out) and int((rig.api / "reltgz.count").read_text()) <= 5


def test_no_wait_when_the_publish_job_has_finished_without_an_asset(rig):
    env = _late(rig, after=99, jobs=("done", "success"), pub="completed")
    (rig.api / "list.body").write_text(json.dumps({"total_count": 0, "artifacts": []}))
    line, out = _use(rig, env=env)
    assert "==> waiting for the CI build" not in out and ENGINE_BOX(out)


def test_it_keeps_waiting_while_the_build_is_done_but_the_publish_job_is_not(rig):
    env = _late(rig, after=1, jobs=("done", "success"), pub="in_progress")
    line, out = _use(rig, env=env)
    assert "ENGINE=artifact" in out and "==> waiting for the CI build" in out


# The two shapes seen on prod 2026-12-20 (ORW-1700): the update is requested seconds after the merge and the artifact was used only once in three updates. Any doubt in the state read used to
# end the wait and send the updater to the Actions-zip fallback (HTTP 401 without a token), while the build job was still running.
def test_a_state_read_that_fails_while_the_build_runs_does_not_end_the_wait(rig):   # 11:37 shape: "waiting..." then "not used (... HTTP 401)"
    env = _late(rig, after=4)
    running = (rig.api / "jobs.body").read_text()
    (rig.api / "jobs.1.body").write_text(running)
    for n in (2, 3, 4):   # the anonymous API limit: every later state read is refused
        (rig.api / f"jobs.{n}.code").write_text("403")
        (rig.api / f"jobs.{n}.body").write_text(json.dumps({"message": "API rate limit exceeded for this address"}))
    env.update({"ORWELL_ARTIFACT_STATE_RECHECK": "1", "ORWELL_ARTIFACT_UNKNOWN_SECONDS": "30"})
    line, out = _use(rig, env=env)
    assert line == "==> build artifact: used (verified; engine from the artifact, /play from the artifact)", out
    assert "ENGINE=artifact" in out and (rig.app / "dist" / "main.js").read_text() == "engine();\n"


def test_a_jobs_answer_in_an_unexpected_shape_is_unknown_and_does_not_end_the_wait(rig):   # self-review of ORW-1700: a crash or odd body was read as "finished, no asset"
    env = _late(rig, after=4)
    running = (rig.api / "jobs.body").read_text()
    (rig.api / "jobs.1.body").write_text(running)
    for n in (2, 3, 4):
        (rig.api / f"jobs.{n}.body").write_text(json.dumps({"jobs": ["not", "a", "job"]}))
    env.update({"ORWELL_ARTIFACT_STATE_RECHECK": "1", "ORWELL_ARTIFACT_UNKNOWN_SECONDS": "30"})
    line, out = _use(rig, env=env)
    assert line == "==> build artifact: used (verified; engine from the artifact, /play from the artifact)", out
    assert "ENGINE=artifact" in out


def test_a_run_not_yet_listed_right_after_the_merge_does_not_end_the_wait(rig):   # 12:57 shape: "waiting..." then "not used (its build-artifact job has not finished)"
    env = _late(rig, after=4)
    for n in (1, 2):
        (rig.api / f"runs.{n}.body").write_text(json.dumps({"workflow_runs": []}))   # GitHub has not listed the push run yet
    env.update({"ORWELL_ARTIFACT_STATE_RECHECK": "1", "ORWELL_ARTIFACT_UNKNOWN_SECONDS": "30"})
    line, out = _use(rig, env=env)
    assert line == "==> build artifact: used (verified; engine from the artifact, /play from the artifact)", out
    assert "ENGINE=artifact" in out and "==> waiting for the CI build" in out


def test_the_ci_state_is_not_read_while_the_free_asset_url_may_still_answer(rig):   # ORW-1700: each state read is two of the 60 anonymous calls an hour
    env = _late(rig, after=2)
    env["ORWELL_ARTIFACT_FIRST_STATE_READ"] = "30"
    line, out = _use(rig, env=env)
    assert line.startswith("==> build artifact: used"), out
    assert not (rig.api / "jobs.n").exists() and not (rig.api / "runs.n").exists()
    assert "GitHub API calls this update: ci-gate 0, wait 0," in out, out


def test_a_spent_api_limit_does_not_end_the_wait_the_free_url_keeps_being_polled(rig):   # the 20-of-36 shape: "cannot list the artifacts: HTTP 403 rate limit exhausted"
    env = _late(rig, after=6)
    for n in range(1, 9):
        (rig.api / f"runs.{n}.code").write_text("403")
        (rig.api / f"runs.{n}.body").write_text(json.dumps({"message": "API rate limit exceeded for this address"}))
    env.update({"ORWELL_ARTIFACT_STATE_RECHECK": "1", "ORWELL_ARTIFACT_UNKNOWN_SECONDS": "1"})   # a 1 s grace would have ended the wait
    line, out = _use(rig, env=env)
    assert line == "==> build artifact: used (verified; engine from the artifact, /play from the artifact)", out
    assert "ENGINE=artifact" in out


def test_the_update_log_counts_the_api_calls_by_phase(rig):
    env = _late(rig, after=3)
    env["ORWELL_ARTIFACT_STATE_RECHECK"] = "60"   # one state read (runs + jobs) = two wait calls
    line, out = _use(rig, env=env)
    assert line.startswith("==> build artifact: used"), out
    assert "GitHub API calls this update: ci-gate 0, wait 2, provenance 2, fallback 0" in out, out


def test_a_long_wait_spends_a_bounded_number_of_state_reads(rig):   # prod once logged "wait 52" in one wait: the nearly whole anonymous hour
    env = _late(rig, after=40, wait="45")
    env.update({"ORWELL_ARTIFACT_STATE_RECHECK": "1", "ORWELL_ARTIFACT_FIRST_STATE_READ": "0", "ORWELL_ARTIFACT_UNKNOWN_SECONDS": "99"})
    line, out = _use(rig, env=env)
    assert line.startswith("==> build artifact: used"), out
    reads = int((rig.api / "jobs.n").read_text())
    assert 2 <= reads <= 10, reads                                 # the gap doubles 1,2,4,4,... and the cap is 10: not one read per recheck (about 40 here)


def test_the_state_read_cap_can_be_set(rig):
    env = _late(rig, after=40, wait="45")
    env.update({"ORWELL_ARTIFACT_STATE_RECHECK": "1", "ORWELL_ARTIFACT_FIRST_STATE_READ": "0", "ORWELL_ARTIFACT_UNKNOWN_SECONDS": "99",
                "ORWELL_ARTIFACT_STATE_READS_MAX": "2"})
    line, out = _use(rig, env=env)
    assert int((rig.api / "jobs.n").read_text()) == 2, out


def test_the_state_is_not_read_on_every_poll(rig):   # two anonymous calls every 20 s would spend the 60 an hour limit in ten minutes
    env = _late(rig, after=5)
    env["ORWELL_ARTIFACT_STATE_RECHECK"] = "60"
    line, out = _use(rig, env=env)
    assert line.startswith("==> build artifact: used"), out
    assert int((rig.api / "jobs.n").read_text()) <= 2


def test_an_unknown_state_is_given_a_bounded_grace_then_the_box_builds(rig):
    env = _late(rig, after=99, wait="30")
    (rig.api / "runs.body").write_text(json.dumps({"workflow_runs": []}))
    (rig.api / "list.body").write_text(json.dumps({"total_count": 0, "artifacts": []}))
    env.update({"ORWELL_ARTIFACT_STATE_RECHECK": "1", "ORWELL_ARTIFACT_UNKNOWN_SECONDS": "2"})
    line, out = _use(rig, env=env)
    assert ENGINE_BOX(out) and int((rig.api / "reltgz.count").read_text()) <= 6


def test_it_keeps_waiting_while_the_attestation_runs_and_the_publish_job_is_not_listed_yet(rig):   # ORW-1728: publish now waits for the attestation job, so the asset comes later
    env = _late(rig, after=3, jobs=("done", "success"), pub=None)
    jobs = json.loads((rig.api / "jobs.body").read_text())["jobs"]
    jobs.append({"id": 4, "name": "attest-build-artifact", "status": "in_progress", "conclusion": None, "run_attempt": 1})
    (rig.api / "jobs.body").write_text(json.dumps({"jobs": jobs}))
    env["ORWELL_ARTIFACT_STATE_RECHECK"] = "1"
    line, out = _use(rig, env=env)
    assert "ENGINE=artifact" in out and "==> waiting for the CI build" in out


def ENGINE_BOX(out):
    return "ENGINE=box" in out
