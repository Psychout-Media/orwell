"""ORW-1465: the doctor must test the deploy token against the GitHub API itself. `git ls-remote` succeeds on a public repo whatever the token is,
so it used to print "ok (deploy PAT still valid)" for a token the API rejects. Driven against a local git origin and a fake API."""
import os
import subprocess
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from test_orw1207_doctor_turn_health import _fn

SECRET = "ghp_secretvalue123"


def _server(code):
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(code); self.end_headers(); self.wfile.write(b"{}")

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def _run(tmp_path, token, code=200, api_up=True):
    origin = tmp_path / "o.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    app = tmp_path / "app"
    subprocess.run(["git", "init", "-q", "-b", "main", str(app)], check=True)
    subprocess.run(["git", "-C", str(app), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    subprocess.run(["git", "-C", str(app), "remote", "add", "origin", str(origin)], check=True)
    subprocess.run(["git", "-C", str(app), "push", "-q", "origin", "main"], check=True)
    (app / "data").mkdir()
    env_file = app / "data" / ".env"
    env_file.write_text(f"GIT_TOKEN={token}\n" if token else "OTHER=1\n")
    srv, seen = _server(code)
    url = f"http://127.0.0.1:{srv.server_port}" if api_up else "http://127.0.0.1:9"
    script = textwrap.dedent(f"""
        pass() {{ echo "PASS $*"; }}; warn() {{ echo "WARN $*"; }}; info() {{ echo "INFO $*"; }}
        APP_DIR="{app}"; ENV_FILE="{env_file}"
        """) + _fn("git_token_api_code") + "\n" + _fn("git_remote_check") + "\ngit_remote_check\n"
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "ORWELL_CI_API": url, "ORWELL_CI_REPO": "o/r"})
    srv.shutdown()
    return r.stdout + r.stderr, seen


def test_a_token_the_api_accepts_passes(tmp_path):
    out, seen = _run(tmp_path, SECRET, 200)
    assert out.startswith("PASS git remote auth") and "accepted by the GitHub API" in out
    assert seen and seen[0][1] == f"Bearer {SECRET}" and SECRET not in out


def test_a_token_the_api_rejects_warns_and_says_updates_still_work(tmp_path):
    out, _ = _run(tmp_path, SECRET, 401)
    assert out.startswith("WARN") and "token rejected" in out and "the repo is public so updates still work" in out
    assert "valid" not in out.split("--set-token")[0] and SECRET not in out


def test_an_absent_token_is_skipped_and_never_calls_the_api(tmp_path):
    out, seen = _run(tmp_path, "", 200)
    assert out.startswith("INFO") and "no GIT_TOKEN configured" in out and seen == []


def test_an_unreachable_api_is_not_called_a_pass_or_a_rejection(tmp_path):
    out, _ = _run(tmp_path, SECRET, api_up=False)
    assert out.startswith("INFO") and "could not test" in out
