"""ORW-1626: one check for a remote host before it goes into an ssh command line.

`shlex.quote` stops shell injection, but a quoted `-oProxyCommand=...` is still read by ssh as an option. So the host must look like a host
(a name, an IPv4/IPv6 address, optionally `user@`), never start with '-', and the command puts `--` before it.
"""
import re
import shlex

_HOST = re.compile(r"^(?:[A-Za-z0-9._~%+-]+@)?(?:[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?|\[?[0-9A-Fa-f:]+\]?)$")


def is_valid_ssh_host(host: str) -> bool:
    h = (host or "").strip()
    return bool(h) and not h.startswith("-") and len(h) <= 255 and bool(_HOST.match(h)) and not h.split("@")[-1].startswith("-")


def ssh_host_arg(host: str) -> str:
    """The host as it goes on the ssh line: `-- <quoted host>`. Raises ValueError for anything that is not a plain host."""
    h = (host or "").strip()
    if not is_valid_ssh_host(h):
        raise ValueError("not a valid ssh host")
    return "-- " + shlex.quote(h)
