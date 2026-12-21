"""ORW-1459: the default update deploys the newest main commit whose `ci-gate` check is green, never the bare tip.
The updater's own functions run in bash against a throwaway git origin and a fake GitHub API on localhost; nothing touches an install."""
import json
import os
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UPDATE = (ROOT / "deploy" / "orwell-update.sh").read_text()
pytestmark = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("git") is None or shutil.which("curl") is None, reason="needs bash, git, curl")


def _fn(name):
    return re.search(rf"^{name}\(\) \{{.*?^\}}\n", UPDATE, re.S | re.M).group(0)


FUNCS = "\n".join(_fn(n) for n in ("_api_note", "ci_gate_api", "ci_gate_atom_list", "ci_gate_repo", "ci_gate_state", "ci_gate_refuse", "ci_gate_pick", "fetch_target"))
_EARLY = re.search(r"^# ORW-1459: the CI gate runs BEFORE.*?^fi\n", UPDATE, re.S | re.M).group(0)


def _git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *a], capture_output=True, text=True, check=True).stdout.strip()


class _Api:
    """state per sha: 'success' | 'failure' | 'cancelled' | 'running' | 'none' ; or status=403 for every call."""

    def __init__(self):
        self.runs, self.order, self.status, self.calls = {}, [], 200, []
        self.reject_token, self.message = False, ""
        self.atom_status, self.atom_body, self.atom_calls = 200, None, 0
        api = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.endswith(".atom"):   # the public feed: a web page, not the REST API (no auth, not in api.calls)
                    api.atom_calls += 1
                    feed = api.atom_body if api.atom_body is not None else "<feed>" + "".join(
                        f"<entry><id>tag:github.com,2008:Grit::Commit/{x}</id></entry>" for x in api.order) + "</feed>"
                    self.send_response(api.atom_status); self.end_headers(); self.wfile.write(feed.encode()); return
                api.calls.append((self.path, self.headers.get("Authorization")))
                if api.reject_token and self.headers.get("Authorization"):
                    self.send_response(401); self.end_headers(); self.wfile.write(b'{"message":"Bad credentials"}'); return
                if api.status != 200:
                    self.send_response(api.status); self.end_headers(); self.wfile.write(json.dumps({"message": api.message}).encode()); return
                if "/check-runs" in self.path:
                    sha = self.path.split("/commits/")[1].split("/")[0]
                    st = api.runs.get(sha, "none")
                    runs = [] if st == "none" else [{"id": 1, "name": "ci-gate", "started_at": "2026-12-04T00:00:00Z",
                                                     "status": "in_progress" if st == "running" else "completed",
                                                     "conclusion": None if st == "running" else st}]
                    body = {"check_runs": runs}
                else:
                    body = [{"sha": s} for s in api.order]
                data = json.dumps(body).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"


@pytest.fixture
def box(tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    _git(origin, "config", "uploadpack.allowReachableSHA1InWant", "true")
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    shas = []
    for i in range(3):
        (work / "f").write_text(str(i))
        _git(work, "add", "f"); _git(work, "commit", "-qm", f"c{i}")
        shas.append(_git(work, "rev-parse", "HEAD"))
    _git(work, "push", "-q", str(origin), "main")
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{origin}", str(app / "co")], check=True)
    api = _Api()
    api.order = list(reversed(shas))   # newest first
    yield {"app": app, "co": app / "co", "shas": shas, "api": api}
    api.srv.shutdown()


def _run(box, ref="", skip=0, api_url=None, token="secret-token-value", atom=False):
    script = f'''set -uo pipefail
APP_DIR="{box["co"]}"; BRANCH=main; REF="{ref}"; SKIP_CI_GATE={skip}; TARGET=""
{FUNCS}
fetch_target; rc=$?
echo "RC=$rc TARGET=$TARGET"'''
    env = {**os.environ, "ORWELL_CI_API": api_url or box["api"].url, "ORWELL_CI_REPO": "o/r", "GIT_TOKEN": token,
           "ORWELL_CI_GATE_ATOM": "1" if atom else "0", "ORWELL_CI_WEB": box["api"].url}
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60, env=env)
    m = re.search(r"RC=(\d+) TARGET=(\S*)", p.stdout)
    return int(m.group(1)), m.group(2), p.stdout + p.stderr


def test_green_tip_deploys_the_tip(box):
    s = box["shas"]; box["api"].runs = {s[2]: "success"}
    rc, target, out = _run(box)
    assert rc == 0 and target == s[2]
    assert "secret-token-value" not in out
    assert all(h == "Bearer secret-token-value" for _, h in box["api"].calls)


def test_running_tip_deploys_the_newest_green_commit_instead(box):
    s = box["shas"]; box["api"].runs = {s[2]: "running", s[1]: "success", s[0]: "success"}
    rc, target, out = _run(box)
    assert rc == 0 and target == s[1]
    assert s[2][:12] in out and "running" in out


def test_failed_tip_with_nothing_green_is_refused_naming_commit_and_state(box):
    s = box["shas"]; box["api"].runs = {s[2]: "failure", s[1]: "cancelled", s[0]: "none"}
    rc, target, out = _run(box)
    assert rc != 0 and target == ""
    assert s[2][:12] in out and "failed:failure" in out and "refusing to update" in out


def test_running_tip_with_nothing_green_is_refused(box):
    s = box["shas"]; box["api"].runs = {s[2]: "running"}
    rc, _, out = _run(box)
    assert rc != 0 and s[2][:12] in out and "running" in out


def test_an_unreadable_ci_state_is_never_green(box):
    box["api"].status = 403   # e.g. a token that may not read checks
    rc, target, out = _run(box)
    assert rc != 0 and target == "" and "never treated as green" in out and "403" in out


def test_unreachable_api_is_never_green(box):
    rc, target, out = _run(box, api_url="http://127.0.0.1:9")
    assert rc != 0 and target == "" and "never treated as green" in out


def test_explicit_override_deploys_the_tip_and_says_so(box):
    s = box["shas"]; box["api"].runs = {s[2]: "failure"}
    rc, target, out = _run(box, skip=1)
    assert rc == 0 and target == "origin/main" and "CI GATE OVERRIDDEN" in out
    assert box["api"].calls == []


def test_pinned_ref_is_not_gated(box):
    s = box["shas"]; box["api"].status = 403
    rc, target, out = _run(box, ref=s[1])
    assert rc == 0 and target == s[1] and box["api"].calls == []


def test_the_override_flag_and_env_are_wired_and_forwarded():
    assert "--skip-ci-gate) SKIP_CI_GATE=1" in UPDATE
    assert 'ORWELL_UPDATE_SKIP_CI_GATE:-}" == "1"' in UPDATE
    assert "ORWELL_UPDATE_SKIP_CI_GATE='1'" in UPDATE   # forwarded over the host bridge


def test_a_rejected_token_is_retried_anonymously_and_a_green_commit_deploys(box):
    s = box["shas"]; box["api"].runs = {s[2]: "success"}; box["api"].reject_token = True
    rc, target, out = _run(box)
    assert rc == 0 and target == s[2]
    assert "secret-token-value" not in out
    assert any(h for _, h in box["api"].calls) and any(h is None for _, h in box["api"].calls)   # tried with, then without


def test_no_token_goes_anonymous_at_once(box):
    s = box["shas"]; box["api"].runs = {s[2]: "success"}
    rc, target, out = _run(box, token="")
    assert rc == 0 and target == s[2]
    assert box["api"].calls and all(h is None for _, h in box["api"].calls)


def test_walks_newest_first_and_stops_at_the_first_green(box):
    s = box["shas"]; box["api"].runs = {s[2]: "failure", s[1]: "success", s[0]: "success"}
    rc, target, _ = _run(box, token="")
    assert rc == 0 and target == s[1]
    assert not any(s[0] in path for path, _ in box["api"].calls)


def test_rate_limited_never_counts_as_green_and_the_message_says_so(box):
    box["api"].status = 403; box["api"].message = "API rate limit exceeded for 1.2.3.4."
    rc, target, out = _run(box, token="")
    assert rc != 0 and target == "" and "rate limit" in out and "60 an hour" in out and "never treated as green" in out


def _early(box, restarted):
    head = _git(box["co"], "rev-parse", "HEAD")
    script = f'''set -uo pipefail
APP_DIR="{box["co"]}"; BRANCH=main; REF=""; SKIP_CI_GATE=0; TARGET=""; CI_GATE_PICKED=""; UPDATE_REFUSED=""; ROLLBACK=0; SET_TOKEN=0; PHASE=""
update_restarted_sha_read() {{ echo "{restarted or head}"; }}
ops_progress_done() {{ echo "PROGRESS-DONE: $1"; }}
{FUNCS}
{_EARLY}
echo "FELL-THROUGH picked=$CI_GATE_PICKED"'''
    env = {**os.environ, "ORWELL_CI_API": box["api"].url, "ORWELL_CI_REPO": "o/r", "GIT_TOKEN": ""}
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60, env=env)
    return p.returncode, p.stdout + p.stderr


def test_already_on_the_newest_green_commit_exits_early_without_a_redeploy(box):
    s = box["shas"]; box["api"].runs = {s[2]: "success"}   # the clone is at the tip = s[2]
    rc, out = _early(box, None)
    assert rc == 0 and "already on the newest green commit" in out and "FELL-THROUGH" not in out


def test_tip_not_green_but_live_is_the_newest_green_also_exits_early(box):
    s = box["shas"]; box["api"].runs = {s[2]: "running", s[1]: "success"}
    _git(box["co"], "fetch", "-q", "--depth", "1", "origin", s[1]); _git(box["co"], "reset", "-q", "--hard", s[1])
    rc, out = _early(box, None)
    assert rc == 0 and "already on the newest green commit" in out


def test_a_newer_green_commit_than_the_live_one_goes_on_to_deploy(box):
    s = box["shas"]; box["api"].runs = {s[2]: "success"}
    _git(box["co"], "fetch", "-q", "--depth", "2", "origin", "main"); _git(box["co"], "reset", "-q", "--hard", s[1])
    rc, out = _early(box, None)
    assert rc == 0 and "FELL-THROUGH" in out and f"picked={s[2]}" in out


def test_the_early_check_records_a_refusal_for_the_status_file(box):
    box["api"].status = 403; box["api"].message = "nope"
    rc, out = _early(box, None)
    assert rc == 1 and "refusing to update" in out


def test_the_recent_commit_list_comes_from_the_public_feed_and_costs_no_api_call(box):   # ORW-1700
    s = box["shas"]; box["api"].runs = {s[2]: "running", s[1]: "success"}
    rc, target, out = _run(box, atom=True)
    assert rc == 0 and target == s[1]
    assert box["api"].atom_calls == 1
    assert not any("/commits?sha=" in path for path, _ in box["api"].calls)          # the list call is gone
    assert any("/check-runs" in path for path, _ in box["api"].calls)                # every candidate's state is still read from the API


def test_a_feed_that_fails_falls_back_to_the_api_list(box):
    s = box["shas"]; box["api"].runs = {s[2]: "success"}
    box["api"].atom_status = 404
    rc, target, out = _run(box, atom=True)
    assert rc == 0 and target == s[2]
    assert any("/commits?sha=" in path for path, _ in box["api"].calls)


def test_a_feed_with_no_commits_in_it_falls_back_to_the_api_list(box):
    s = box["shas"]; box["api"].runs = {s[2]: "success"}
    box["api"].atom_body = "<feed><entry><id>tag:github.com,2008:Grit::Commit/not-a-sha</id></entry></feed>"
    rc, target, out = _run(box, atom=True)
    assert rc == 0 and target == s[2]
    assert any("/commits?sha=" in path for path, _ in box["api"].calls)


def test_a_feed_that_lags_the_tip_is_not_used_so_the_update_never_rolls_back_to_an_older_commit(box):
    s = box["shas"]; box["api"].runs = {s[2]: "success", s[1]: "success"}
    box["api"].atom_body = "<feed>" + "".join(f"<entry><id>tag:github.com,2008:Grit::Commit/{x}</id></entry>" for x in (s[1], s[0])) + "</feed>"
    rc, target, out = _run(box, atom=True)
    assert rc == 0 and target == s[2]                                                  # the newest green one, from the API list
    assert any("/commits?sha=" in path for path, _ in box["api"].calls)
