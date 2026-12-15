#!/usr/bin/env python3
"""ORW-1165: re-issue one closed day's recap for one user as its own "Day N in review" message (ops).

Dry run by default: it prints what it would issue and changes nothing. Pass --apply to issue it. A day that already has a card is never issued twice. The server logs every call.

    ORWELL_OPS_ADMIN_USER=<an admin account> ORWELL_OPS_ADMIN_PASSWORD=<its password> \\
      python3 frontend/scripts/reissue_day_recap.py --user <user> --day 1 [--apply] [--base-url http://127.0.0.1:8000]

The route is admin only (POST /api/admin/ops/reissue-day-recap). ORW-179: it takes a real admin session (the old internal-token header is gone); the admin's
name and password are read from the environment, never from an argument or the repo, and only handed to the login call.
"""
import argparse
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.request


def refuse_plain_http_login(base: str) -> None:
    """The admin password is a reusable human credential and the session cookie that follows is a bearer token: never send them over plain
    http to another machine. http is fine to a loopback address (a tunnel or a local box); anything else needs https, or the operator's
    explicit ORWELL_OPS_ALLOW_PLAIN_HTTP=1 for a network they trust."""
    from urllib.parse import urlsplit
    parts = urlsplit(base)
    if parts.scheme == "https" or os.environ.get("ORWELL_OPS_ALLOW_PLAIN_HTTP") == "1":
        return
    if parts.scheme == "http" and (parts.hostname or "") in ("127.0.0.1", "localhost", "::1"):
        return
    raise RuntimeError("refusing to send the admin password over plain http to " + (parts.hostname or "that address")
                       + " (use an https base URL, or set ORWELL_OPS_ALLOW_PLAIN_HTTP=1 on a network you trust)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--user", required=True)
    ap.add_argument("--day", type=int, required=True)
    ap.add_argument("--apply", action="store_true", help="issue the card (default is a dry run)")
    ap.add_argument("--base-url", default=os.environ.get("ORW_BASE_URL", "http://127.0.0.1:8000"))
    args = ap.parse_args(argv)
    ops_user, ops_pw = os.environ.get("ORWELL_OPS_ADMIN_USER"), os.environ.get("ORWELL_OPS_ADMIN_PASSWORD")
    if not ops_user or not ops_pw:
        print("set ORWELL_OPS_ADMIN_USER and ORWELL_OPS_ADMIN_PASSWORD (an admin account)", file=sys.stderr)
        return 2
    if args.day < 1:
        print("--day must be 1 or more", file=sys.stderr)
        return 2
    base = args.base_url.rstrip("/")
    try:
        refuse_plain_http_login(base)
    except (RuntimeError, ValueError) as e:  # a malformed base URL (urlsplit raises ValueError) gets the same clean error
        print(str(e), file=sys.stderr)
        return 2
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    login = urllib.request.Request(base + "/api/auth/login", method="POST", headers={"Content-Type": "application/json"},
                                   data=json.dumps({"username": ops_user, "password": ops_pw, "remember": False}).encode())
    ops_pw = None
    body = json.dumps({"user": args.user, "day": args.day, "apply": bool(args.apply)}).encode()
    req = urllib.request.Request(base + "/api/admin/ops/reissue-day-recap", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with op.open(login, timeout=60) as r:
            if not (json.loads(r.read().decode()) or {}).get("ok"):
                print("admin login refused (an account with 2FA on cannot be used here)", file=sys.stderr)
                return 1
        with op.open(req, timeout=60) as r:
            out = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}: {e.read().decode()[:300]}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"request failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    return 0 if out.get("status") in ("issued", "already-issued") or str(out.get("status", "")).startswith("dry-run") else 1


if __name__ == "__main__":
    sys.exit(main())
