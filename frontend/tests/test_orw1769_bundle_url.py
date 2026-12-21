"""ORW-1769: the updater follows an attestation's bundle_url when GitHub serves the bundle by link only (bundle null). Before, such an answer was no
judgement at all (exit 3): no alert, and the box built from source. Now, when the inline bundles give no judgement, the updater fetches the linked
bundles (at most two; https only, also on redirect; the same public read with no token, the same hard time limit and 4 MB cap) and runs the same
subject, workflow, commit and certificate checks on them. GitHub serves a linked bundle Snappy-compressed (application/x-snappy, checked against a
real release attestation); the updater decodes it with the standard library only. A link that times out, errors or does not decode stays no judgement.

The rig is ORW-1700's (a real git checkout, the real packer, a fake curl on PATH; a URL with /bundles/ is the bundle route). Roles only, no names."""
import json
import shutil

import pytest

from test_orw1700_artifact_shadow import TOKEN, _sha  # noqa: F401
from test_orw1700_artifact_swap import _use, attestation, rig  # noqa: F401  (the swap rig fixture)
from test_orw1728_artifact_provenance import USED, _calls, _not_used

pytestmark = pytest.mark.skipif(any(shutil.which(t) is None for t in ("bash", "git", "tar")), reason="needs bash, git, tar")

LINK = "https://store.blob.core.windows.net/bundles/"   # the storage host family GitHub serves bundles from (the fake curl never reaches it)


def snappy(data: bytes) -> bytes:
    """A small Snappy block encoder for the test: a varint length, literals (short and long forms) and back-copies (1- and 2-byte offsets), so the
    updater's decoder is exercised on every element kind it meets in a real bundle."""
    out = bytearray()
    n = len(data)
    while True:
        b = n & 0x7f
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            break

    def lit(chunk):
        for k in range(0, len(chunk), 65536):
            c = chunk[k:k + 65536]
            m = len(c) - 1
            if m < 60:
                out.append(m << 2)
            elif m < 256:
                out.extend((60 << 2, m))
            else:
                out.append(61 << 2)
                out.extend(m.to_bytes(2, "little"))
            out.extend(c)
    table, i, start = {}, 0, 0
    while i < len(data):
        key = data[i:i + 4]
        j = table.get(key) if len(key) == 4 else None
        table[key] = i
        if j is not None and i - j <= 65535:
            ln = 4
            while i + ln < len(data) and ln < 64 and data[j + ln] == data[i + ln]:
                ln += 1
            lit(data[start:i])
            off = i - j
            if ln <= 11 and off < 2048:
                out.extend((1 | ((ln - 4) << 2) | ((off >> 8) << 5), off & 0xff))
            else:
                out.append(2 | ((ln - 1) << 2))
                out.extend(off.to_bytes(2, "little"))
            i += ln
            start = i
        else:
            i += 1
    lit(data[start:])
    return bytes(out)


def _linked(rig, entries):
    """Serve an attestations answer: each entry is a bundle dict (served by link only, Snappy on the bundle route, in order) or an inline entry."""
    atts, k = [], 0
    for e in entries:
        if isinstance(e, dict) and e.get("_inline"):
            atts.append(e["att"])
            continue
        k += 1
        atts.append({"repository_id": 4242, "bundle": None, "bundle_url": f"{LINK}{k}"})
        if e is not None:
            (rig.api / f"bundle.{k}.body").write_bytes(e if isinstance(e, bytes) else snappy(json.dumps(e).encode()))
    (rig.api / "attest.body").write_text(json.dumps({"attestations": atts}))


def _bundle_calls(rig):
    return [a for a in _calls(rig) if any("/bundles/" in x for x in a)]


def test_the_snappy_helper_uses_copies_and_long_literals():
    data = json.dumps({"x": "abcd" * 200, "y": bytes(range(256)).hex()}).encode()
    enc = snappy(data)
    assert len(enc) < len(data) / 2 and any((b & 3) == 1 for b in enc) and (61 << 2) in enc


def test_a_link_only_attestation_whose_bundle_holds_is_used(rig):
    _linked(rig, [attestation(rig, rig.tgz)["bundle"]])
    line, out = _use(rig)
    assert line == USED, out
    calls = _bundle_calls(rig)
    assert len(calls) == 1
    argv = calls[0]
    assert f"{LINK}1" in argv and "--proto" in argv and argv[argv.index("--proto") + 1] == "=https" and "-L" not in argv   # https only, no redirects
    assert "--max-filesize" in argv and argv[argv.index("--max-filesize") + 1] == "4194304" and "--max-time" in argv
    assert "-K" not in argv and TOKEN not in " ".join(argv) and "Authorization" not in " ".join(argv) and not any("github" in x.lower() for x in argv if x.startswith("X-") or x.startswith("Accept"))


def test_a_linked_bundle_for_another_workflow_is_a_provenance_failure_with_the_alert(rig):
    wf = {"ref": "refs/heads/main", "repository": "https://github.com/owner/repo", "path": ".github/workflows/other.yml"}
    _linked(rig, [attestation(rig, rig.tgz, workflow=wf)["bundle"]])
    _not_used(rig, "prov-workflow-mismatch", alert=True)


def test_a_linked_bundle_for_another_commit_is_a_provenance_failure_with_the_alert(rig):
    _linked(rig, [attestation(rig, rig.tgz, commit="2" * 40)["bundle"]])
    _not_used(rig, "prov-commit-mismatch", alert=True)


@pytest.mark.parametrize("how", ["timeout", "500", "404", "not snappy", "copy before the start", "cut short", "length past the cap"])
def test_a_link_that_fails_stays_no_judgement_and_no_alert(rig, how):
    good = snappy(json.dumps(attestation(rig, rig.tgz)["bundle"]).encode())
    if how == "timeout":
        _linked(rig, [None])
        (rig.api / "bundle.timeout").write_text("")
    elif how in ("500", "404"):
        _linked(rig, [None])
        (rig.api / "bundle.code").write_text(how)
        (rig.api / "bundle.body").write_text("{}")
    else:
        body = {"not snappy": b'{"mediaType": "x"}', "copy before the start": b"\x08\x05\x10",
                "cut short": good[:-7], "length past the cap": b"\xff\xff\xff\xff\x7f" + good[5:]}[how]
        _linked(rig, [body])
    _not_used(rig, "prov-attestation-unreadable", alert=False)


def test_inline_bundles_that_hold_fetch_no_link(rig):
    good = attestation(rig, rig.tgz)
    (rig.api / "attest.body").write_text(json.dumps({"attestations": [dict(good, bundle_url=f"{LINK}9")]}))
    line, out = _use(rig)
    assert line == USED, out
    assert _bundle_calls(rig) == []


def test_a_failed_inline_bundle_beside_a_good_linked_one_is_used(rig):
    other = attestation(rig, rig.tgz, commit="2" * 40)
    _linked(rig, [{"_inline": True, "att": other}, attestation(rig, rig.tgz)["bundle"]])
    line, out = _use(rig)
    assert line == USED, out


def test_at_most_two_links_are_fetched_and_only_https_on_the_bundle_storage(rig):
    wrong = attestation(rig, rig.tgz, commit="2" * 40)["bundle"]
    _linked(rig, [wrong, wrong, attestation(rig, rig.tgz)["bundle"]])
    _not_used(rig, "prov-attestation-unreadable", alert=False)   # the third (good) link is never fetched, so it stays unread: no judgement
    assert len(_bundle_calls(rig)) == 2
    before = len(_bundle_calls(rig))
    for link in ("http://store.blob.core.windows.net/bundles/1", "https://internal.example.invalid/bundles/1", "https://store.blob.core.windows.net:8443/bundles/1",
                 "https://blob.core.windows.net.example.invalid/bundles/1"):   # not https, a host off the list, another port, a look-alike host
        (rig.api / "attest.body").write_text(json.dumps({"attestations": [{"bundle": None, "bundle_url": link}]}))
        _not_used(rig, "prov-attestation-unreadable", alert=False)
    assert len(_bundle_calls(rig)) == before   # none of them is fetched
