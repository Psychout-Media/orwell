"""Deploy ownership — the code tree stays root-owned; only the dirs the services write belong to them.

`orwell_apply_ownership` is one function, byte-identical in orwell-install.sh and orwell-update.sh. It
hands ONLY data/ (or a custom DATA_DIR), frontend/data, backups/ and .orwell-data to the service user;
everything else is root:root with no group/other write bit, and a symlink is never followed. The tests run
the REAL function over a throwaway tree under tmp (no /opt, no systemd, no root needed): `chown` is
replaced by a recording stub, `find` and `chmod` are real. Name-agnostic: roles only, no houseguests.
"""
import os
import re
import shutil
import stat
import subprocess

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEPLOY = os.path.join(REPO, "deploy")
INSTALL = os.path.join(DEPLOY, "orwell-install.sh")
UPDATE = os.path.join(DEPLOY, "orwell-update.sh")

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash required")


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _clean_env(**extra):
    """The caller's env minus anything that could steer a deploy script away from the tmp layout."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ORWELL_", "BBAI_")) and k not in ("APP_DIR", "DATA_DIR", "CTID")}
    env.update(extra)
    return env


def _bash(args, env, **kw):
    return subprocess.run(["bash", *args], env=env, capture_output=True, text=True, timeout=60, **kw)


def _extract(text, start, end_prefix=None):
    """Lines of `text` from the first line starting with `start` through the first later line that
    starts with `end_prefix` (default: a lone closing brace), inclusive."""
    lines = text.splitlines()
    begin = next(i for i, ln in enumerate(lines) if ln.startswith(start))
    stop = next(i for i in range(begin + 1, len(lines))
                if (lines[i] == "}" if end_prefix is None else lines[i].startswith(end_prefix)))
    return "\n".join(lines[begin:stop + 1])


# =============================================================================================
# 1. OWNERSHIP
# =============================================================================================

def _ownership_fn():
    return _extract(_read(INSTALL), "orwell_apply_ownership() {")


def test_install_and_update_share_one_ownership_function():
    assert _ownership_fn() == _extract(_read(UPDATE), "orwell_apply_ownership() {")


@pytest.mark.parametrize("path", [INSTALL, UPDATE])
def test_nothing_chowns_the_whole_app_dir_to_the_service_user(path):
    text = _read(path)
    allowed = ("data", "frontend/data", "backups", ".orwell-data")
    for ln in text.splitlines():
        code = ln.split("#", 1)[0]
        if re.search(r"\bchown\b[^\n]*-R", code):
            # every recursive chown that is left may reference $APP_DIR (braced or not, quoted or not) ONLY
            # as one of the named writable dirs — never the app dir itself or a code subdirectory
            for m in re.finditer(r'\$\{?APP_DIR\}?(/[^\s"\'}]*)?', code):
                sub = (m.group(1) or "").strip("/")
                assert sub in allowed, f"{path}: {ln.strip()}"
    assert "orwell_apply_ownership" in text


def test_a_failing_code_tree_chmod_makes_the_ownership_function_fail(tmp_path):
    app = _make_app(tmp_path)
    bin_dir = _stub_chown(tmp_path)
    (bin_dir / "chmod").write_text("#!/usr/bin/env bash\nexit 1\n")
    (bin_dir / "chmod").chmod(0o755)
    log = tmp_path / "chown.log"
    env = _clean_env(PATH=f"{bin_dir}:{os.environ['PATH']}", CHOWN_LOG=str(log), **_id_env())
    # called the way orwell-update.sh now calls it: directly, under set -e, NOT inside an `||` list
    script = f"set -euo pipefail\n{_ownership_fn()}\nif orwell_apply_ownership \"$@\"; then echo OK; else echo FAILED; fi\n"
    proc = _bash(["-c", script, "x", str(app), "orwell", "orwell"], env)
    assert "FAILED" in proc.stdout and "OK" not in proc.stdout


def test_update_does_not_swallow_an_ownership_failure():
    text = _read(UPDATE)
    call = text.index('orwell_apply_ownership "$APP_DIR" "$SVC_USER" "$SVC_GROUP"')
    window = text[call - 30:call + 400]
    assert window.lstrip().startswith("if ! orwell_apply_ownership") or "if ! orwell_apply_ownership" in window
    assert "|| echo" not in text[call:call + 200]


def test_update_migrates_through_the_same_function():
    assert 'orwell_apply_ownership "$APP_DIR" "$SVC_USER" "$SVC_GROUP"' in _read(UPDATE)
    assert 'orwell_apply_ownership "$APP_DIR" orwell orwell "$DATA_DIR"' in _read(INSTALL)


# Owner names resolve through `id -u` / `getent group` (the function compares numeric ids). These stubs map the
# role names in OWN_MAP ("name=uid:gid ...") and hand anything else to the real tool. The default map gives both
# roles ids no file in the tmp tree has, so every entry reads as wrongly owned, as on a box being migrated.
_FAKE_IDS = "root=4000:4000 orwell=4001:4001"
_ID_STUB = """#!/usr/bin/env bash
if [[ "$1" == -u && -n "${2:-}" ]]; then
  for e in $OWN_MAP; do [[ "${e%%=*}" == "$2" ]] && { v="${e#*=}"; echo "${v%%:*}"; exit 0; }; done
fi
exec "$REAL_ID" "$@"
"""
_GETENT_STUB = """#!/usr/bin/env bash
if [[ "$1" == group && -n "${2:-}" ]]; then
  for e in $OWN_MAP; do [[ "${e%%=*}" == "$2" ]] && { v="${e#*=}"; echo "$2:x:${v#*:}:"; exit 0; }; done
fi
exec "$REAL_GETENT" "$@"
"""


def _write_tool(bin_dir, name, body):
    p = bin_dir / name
    p.write_text(body)
    p.chmod(0o755)


def _stub_chown(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_tool(bin_dir, "chown", '#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> "$CHOWN_LOG"\n')
    _write_tool(bin_dir, "id", _ID_STUB)
    _write_tool(bin_dir, "getent", _GETENT_STUB)
    return bin_dir


def _id_env(own_map=_FAKE_IDS):
    return {"OWN_MAP": own_map, "REAL_ID": shutil.which("id"), "REAL_GETENT": shutil.which("getent") or "/bin/false"}


def _make_app(tmp_path):
    app = tmp_path / "app"
    for rel in ("src", "deploy", "dist", "node_modules/pkg", "node_modules/.bin", "frontend/.venv/bin",
                "frontend/data", "data/saves/u1", "data/ops", "backups", ".orwell-data", ".git"):
        (app / rel).mkdir(parents=True)
    for rel in ("src/a.ts", "deploy/orwell-update.sh", "dist/main.js", "node_modules/pkg/cli.js",
                "frontend/.venv/bin/python", ".git/config", "data/.env", "data/saves/u1/save.json",
                "frontend/data/app.db", "backups/old.tar.gz"):
        (app / rel).write_text("x")
    os.chmod(app / "src" / "a.ts", 0o666)          # left group/other-writable by an older install
    os.chmod(app / "frontend" / "data" / "app.db", 0o600)
    os.chmod(app / "dist" / "main.js", 0o600)       # code the service user must still be able to read
    os.chmod(app / "deploy" / "orwell-update.sh", 0o700)
    os.chmod(app / "node_modules" / "pkg", 0o700)
    (app / "node_modules" / ".bin" / "tool").symlink_to("../pkg/cli.js")
    return app


def _run_ownership(tmp_path, app, *extra_dirs):
    log = tmp_path / "chown.log"
    env = _clean_env(PATH=f"{_stub_chown(tmp_path)}:{os.environ['PATH']}", CHOWN_LOG=str(log), **_id_env())
    script = f"set -euo pipefail\n{_ownership_fn()}\norwell_apply_ownership \"$@\"\n"
    proc = _bash(["-c", script, "x", str(app), "orwell", "orwell", *map(str, extra_dirs)], env)
    calls = log.read_text().splitlines() if log.exists() else []
    return proc, calls


def _under(path, roots):
    return any(path == r or path.startswith(r + "/") for r in roots)


def test_code_tree_goes_to_root_and_only_the_writable_dirs_to_the_service_user(tmp_path):
    app = _make_app(tmp_path)
    custom = tmp_path / "custom-data"
    custom.mkdir()
    proc, calls = _run_ownership(tmp_path, app, custom)
    assert proc.returncode == 0, proc.stderr

    root_paths = [p for c in calls if c.startswith("-h root:root ") for p in c.split()[2:]]
    svc_paths = [p for c in calls if c.startswith("-h orwell:orwell ") for p in c.split()[2:]]
    writable = [str(app / "data"), str(app / "frontend" / "data"), str(app / "backups"),
                str(app / ".orwell-data")]

    # the code tree — including deploy/, dist/, node_modules, frontend/.venv, .git and the app dir
    # itself — is handed to root …
    for rel in ("", "src/a.ts", "deploy/orwell-update.sh", "dist/main.js", "node_modules/pkg/cli.js",
                "node_modules/.bin/tool", "frontend", "frontend/.venv/bin/python", ".git/config"):
        assert str(app / rel).rstrip("/") in root_paths, rel
    # … and NOTHING under a service-writable dir is (it never even briefly flips to root)
    assert not [p for p in root_paths if _under(p, writable)]
    # the service user gets exactly the writable dirs (and what is in them): data/, frontend/data, backups/,
    # the engine's default save dir .orwell-data, + the custom DATA_DIR
    assert {p for p in svc_paths if p in writable + [str(custom)]} == set(writable + [str(custom)])
    assert all(_under(p, writable + [str(custom)]) for p in svc_paths)
    assert str(app / "data" / "saves" / "u1" / "save.json") in svc_paths


def test_code_tree_loses_group_and_other_write_bits_but_data_modes_are_untouched(tmp_path):
    app = _make_app(tmp_path)
    victim = tmp_path / "victim"
    victim.write_text("outside the tree")
    os.chmod(victim, 0o666)
    (app / "src" / "outside-link").symlink_to(victim)

    proc, _ = _run_ownership(tmp_path, app)
    assert proc.returncode == 0, proc.stderr

    assert stat.S_IMODE(os.stat(app / "src" / "a.ts").st_mode) & 0o022 == 0
    # root-owned code stays readable (dirs/scripts traversable/executable) by the service user, even if
    # an earlier root umask left it private
    assert stat.S_IMODE(os.stat(app / "dist" / "main.js").st_mode) & 0o044 == 0o044
    assert stat.S_IMODE(os.stat(app / "deploy" / "orwell-update.sh").st_mode) & 0o055 == 0o055
    assert stat.S_IMODE(os.stat(app / "node_modules" / "pkg").st_mode) & 0o055 == 0o055
    assert stat.S_IMODE(os.stat(app / "frontend" / "data" / "app.db").st_mode) == 0o600
    # a symlink in the tree is acted on itself — chmod must never reach through to its target
    assert stat.S_IMODE(os.stat(victim).st_mode) == 0o666


def test_a_symlinked_writable_dir_is_never_chowned_through(tmp_path):
    app = _make_app(tmp_path)
    real = tmp_path / "elsewhere"
    real.mkdir()
    shutil.rmtree(app / "backups")
    (app / "backups").symlink_to(real)

    proc, calls = _run_ownership(tmp_path, app)
    assert proc.returncode == 0
    assert "backups is a symlink" in proc.stderr
    assert not [c for c in calls if str(app / "backups") in c or str(real) in c]


def test_missing_writable_dirs_are_skipped_not_fatal(tmp_path):
    app = _make_app(tmp_path)
    shutil.rmtree(app / "backups")
    proc, calls = _run_ownership(tmp_path, app)
    assert proc.returncode == 0, proc.stderr
    assert not [c for c in calls if str(app / "backups") in c]


# =============================================================================================
# 2. ORW-1700 — act only on what is wrong (same end state, no chown/chmod on a settled tree)
# =============================================================================================
# The function as it was before ORW-1700: it chowned and chmodded every entry on every run. Kept verbatim as the
# reference the new one must match, entry for entry.
_OLD_OWNERSHIP = r'''orwell_apply_ownership() {   # $1 app dir · $2 service user · $3 service group · $4… extra writable dirs
  local app="${1%/}" user="$2" group="$3" d; shift 3
  local -a rw=("${app}/data" "${app}/frontend/data" "${app}/backups" "${app}/.orwell-data")
  for d in "$@"; do rw+=("${d%/}"); done
  local -a prune=()
  for d in "${rw[@]}"; do prune+=(-path "$d" -o); done
  find "$app" -xdev \( "${prune[@]}" -false \) -prune -o \
    -exec chown -h root:root {} + \( -type l -o -exec chmod go-w,a+rX {} + \) || return 1
  for d in "${rw[@]}"; do
    [[ -d "$d" ]] || continue
    if [[ -L "$d" ]]; then echo "WARN: ${d} is a symlink — leaving its ownership alone" >&2; continue; fi
    chown -R -h "$user":"$group" "$d" || return 1
  done
}'''

# A chown that really changes ownership, without root: the role names map (OWN_MAP) to this account's uid and two
# of its groups, so `chown root:root` / `chown orwell:orwell` become real chowns an unprivileged user may make (and
# the kernel clears setuid/setgid bits exactly as it does for root). Every call is logged; so is every chmod.
_REAL_CHOWN = """#!/usr/bin/env bash
printf 'chown %s\\n' "$*" >> "$OP_LOG"
args=()
for a in "$@"; do
  if [[ "$a" =~ ^([A-Za-z_][A-Za-z0-9_-]*):([A-Za-z_][A-Za-z0-9_-]*)$ ]]; then
    for e in $OWN_MAP; do [[ "${e%%=*}" == "${BASH_REMATCH[1]}" ]] && a="${e#*=}"; done
  fi
  args+=("$a")
done
exec "$REAL_CHOWN_BIN" "${args[@]}"
"""
_LOG_CHMOD = """#!/usr/bin/env bash
printf 'chmod %s\\n' "$*" >> "$OP_LOG"
exec "$REAL_CHMOD_BIN" "$@"
"""


def _two_groups():
    groups = sorted(set(os.getgroups()) | {os.getgid()})
    return os.getgid(), next((g for g in groups if g != os.getgid()), os.getgid())


def _real_env(tmp_path, log):
    bin_dir = tmp_path / "realbin"
    bin_dir.mkdir(exist_ok=True)
    _write_tool(bin_dir, "chown", _REAL_CHOWN)
    _write_tool(bin_dir, "chmod", _LOG_CHMOD)
    _write_tool(bin_dir, "id", _ID_STUB)
    _write_tool(bin_dir, "getent", _GETENT_STUB)
    code_gid, svc_gid = _two_groups()
    me = os.getuid()
    env = _clean_env(PATH=f"{bin_dir}:{os.environ['PATH']}", OP_LOG=str(log),
                     REAL_CHOWN_BIN=shutil.which("chown"), REAL_CHMOD_BIN=shutil.which("chmod"),
                     **_id_env(f"root={me}:{code_gid} orwell={me}:{svc_gid}"))
    return env


def _run_fn(fn, tmp_path, app, log, *extra):
    script = f"set -euo pipefail\n{fn}\norwell_apply_ownership \"$@\"\n"
    proc = _bash(["-c", script, "x", str(app), "orwell", "orwell", *map(str, extra)], _real_env(tmp_path, log))
    ops = log.read_text().splitlines() if log.exists() else []
    return proc, ops


def _random_tree(root, seed):
    """A tree of dirs, files, symlinks and FIFOs with random modes (setuid/setgid/sticky included) and random
    groups, inside and outside the writable dirs. The same seed builds the same tree."""
    import random
    rnd = random.Random(seed)
    groups = list(dict.fromkeys(_two_groups()))
    victim = root.parent / f"victim-{root.name}"
    victim.write_text("outside")
    os.chmod(victim, 0o666)
    dirs = [root]
    for rel in ("data", "data/saves", "frontend", "frontend/data", "backups", ".orwell-data", "node_modules", "src"):
        (root / rel).mkdir(parents=True, exist_ok=True)
        dirs.append(root / rel)
    entries = []
    for i in range(400):
        parent = rnd.choice(dirs)
        kind = rnd.choices(["dir", "file", "link", "fifo"], [3, 10, 2, 1])[0]
        p = parent / f"e{i}"
        if kind == "dir":
            p.mkdir()
            dirs.append(p)
        elif kind == "file":
            p.write_text(str(i))
        elif kind == "link":
            p.symlink_to(rnd.choice([str(victim), "../missing", "."]))
        else:
            os.mkfifo(p)
        entries.append((p, kind))
    for p in [root] + [d for d in dirs[1:]] + [e for e, _ in entries]:
        os.lchown(p, -1, rnd.choice(groups))
    for p, kind in entries:
        if kind in ("file", "fifo"):
            os.chmod(p, rnd.randrange(0o10000))
    # directories last, deepest first, always keeping u+rwx so the tree can still be walked and removed
    for d in sorted(dirs, key=lambda x: -len(x.parts)):
        os.chmod(d, rnd.randrange(0o10000) | 0o700)
    return victim


def _snapshot(root):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in [""] + dirnames + filenames:
            p = os.path.join(dirpath, name) if name else dirpath
            st = os.lstat(p)
            out[os.path.relpath(p, root)] = (st.st_uid, st.st_gid, st.st_mode)
    return out


@pytest.mark.parametrize("seed", range(1, 13))
def test_the_incremental_pass_leaves_exactly_the_old_end_state(tmp_path, seed):
    old_app, new_app = tmp_path / "old" / "app", tmp_path / "new" / "app"
    old_app.parent.mkdir()
    new_app.parent.mkdir()
    old_victim = _random_tree(old_app, seed)
    new_victim = _random_tree(new_app, seed)
    assert _snapshot(old_app) == _snapshot(new_app)
    extra = tmp_path / "custom-data"
    extra.mkdir()
    (extra / "f").write_text("x")
    os.chmod(extra / "f", 0o6775)

    p_old, _ = _run_fn(_OLD_OWNERSHIP, tmp_path, old_app, tmp_path / "old.log", extra)
    before_extra = _snapshot(extra)
    # reset the custom dir the old run settled, so both runs start from the same state there too
    os.chmod(extra / "f", 0o6775)
    os.lchown(extra / "f", -1, _two_groups()[0])
    p_new, _ = _run_fn(_ownership_fn(), tmp_path, new_app, tmp_path / "new.log", extra)
    assert p_old.returncode == 0, p_old.stderr
    assert p_new.returncode == 0, p_new.stderr
    assert _snapshot(old_app) == _snapshot(new_app)
    assert _snapshot(extra) == before_extra
    # and again: a second run of each still agrees (both clear the setgid bit the first chmod made clearable)
    assert _run_fn(_OLD_OWNERSHIP, tmp_path, old_app, tmp_path / "old2.log")[0].returncode == 0
    assert _run_fn(_ownership_fn(), tmp_path, new_app, tmp_path / "new2.log")[0].returncode == 0
    assert _snapshot(old_app) == _snapshot(new_app)
    # a symlink's target is never touched by either
    assert stat.S_IMODE(os.stat(old_victim).st_mode) == stat.S_IMODE(os.stat(new_victim).st_mode) == 0o666


def _settle(tmp_path, app):
    assert _run_fn(_ownership_fn(), tmp_path, app, tmp_path / "settle.log")[0].returncode == 0


def test_a_tree_without_setid_bits_settles_in_one_run(tmp_path):
    app = _make_app(tmp_path)
    proc, first = _run_fn(_ownership_fn(), tmp_path, app, tmp_path / "first.log")
    assert proc.returncode == 0, proc.stderr
    assert any(o.startswith("chown ") for o in first) and any(o.startswith("chmod ") for o in first)
    proc, second = _run_fn(_ownership_fn(), tmp_path, app, tmp_path / "second.log")
    assert proc.returncode == 0, proc.stderr
    assert second == []


def test_a_settled_tree_gets_no_chown_and_no_chmod(tmp_path):
    app = tmp_path / "app"
    _random_tree(app, 7)
    proc, first = _run_fn(_ownership_fn(), tmp_path, app, tmp_path / "first.log")
    assert proc.returncode == 0, proc.stderr
    assert first, "the random tree needed settling"
    # A setgid file without group-execute but with another execute bit keeps setgid through the chown and gains
    # g+x from the chmod, so the NEXT chown clears it: the old function took two runs there too. Settle it.
    _settle(tmp_path, app)
    settled = _snapshot(app)
    proc, again = _run_fn(_ownership_fn(), tmp_path, app, tmp_path / "again.log")
    assert proc.returncode == 0, proc.stderr
    assert again == []
    assert _snapshot(app) == settled
    # the old function, by contrast, chowns and chmods everything again
    _, old_ops = _run_fn(_OLD_OWNERSHIP, tmp_path, app, tmp_path / "old.log")
    assert any(o.startswith("chown ") for o in old_ops) and any(o.startswith("chmod ") for o in old_ops)


def test_only_the_entries_that_are_wrong_are_acted_on(tmp_path):
    app = tmp_path / "app"
    _random_tree(app, 8)
    assert _run_fn(_ownership_fn(), tmp_path, app, tmp_path / "first.log")[0].returncode == 0
    _settle(tmp_path, app)
    code_gid, svc_gid = _two_groups()
    (app / "src" / "loose").write_text("x")
    os.chmod(app / "src" / "loose", 0o664)
    os.lchown(app / "src" / "loose", -1, code_gid)
    (app / "data" / "new-save").write_text("x")
    os.chmod(app / "data" / "new-save", 0o600)
    os.lchown(app / "data" / "new-save", -1, code_gid)
    proc, ops = _run_fn(_ownership_fn(), tmp_path, app, tmp_path / "second.log")
    assert proc.returncode == 0, proc.stderr
    expected = [f"chmod go-w,a+rX {app / 'src' / 'loose'}"]
    if code_gid != svc_gid:
        expected.append(f"chown -h orwell:orwell {app / 'data' / 'new-save'}")
    assert sorted(ops) == sorted(expected)
    assert stat.S_IMODE(os.lstat(app / "src" / "loose").st_mode) == 0o644
    assert stat.S_IMODE(os.lstat(app / "data" / "new-save").st_mode) == 0o600   # data modes stay the service's


def test_an_owner_name_that_does_not_resolve_fails_the_pass(tmp_path):
    app = _make_app(tmp_path)
    bin_dir = _stub_chown(tmp_path)
    env = _clean_env(PATH=f"{bin_dir}:{os.environ['PATH']}", CHOWN_LOG=str(tmp_path / "c.log"),
                     **_id_env("root=4000:4000"))
    script = f"set -euo pipefail\n{_ownership_fn()}\nif orwell_apply_ownership \"$@\"; then echo OK; else echo FAILED; fi\n"
    proc = _bash(["-c", script, "x", str(app), "no-such-service-account-x", "no-such-service-account-x"], env)
    assert "FAILED" in proc.stdout and not (tmp_path / "c.log").exists()
