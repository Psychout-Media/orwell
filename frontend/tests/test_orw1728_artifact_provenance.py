"""ORW-1728: before the updater uses the CI build artifact from a release asset, it checks who made it.

ORW-1700's checks (the .sha256 file, the manifest, the manifest against this checkout) prove the download is intact and is for this commit; they
do not prove who built it: anyone who can edit a release can replace the tarball, its checksum file and a consistent manifest together. So the
updater now makes two public reads with NO token (the repository is public) and uses the asset only when both hold:
  1. the release's record: the asset of this name was uploaded by the CI bot, with the digest that was downloaded;
  2. an attestation GitHub holds for that digest states that the repository's .github/workflows/ci.yml, on refs/heads/main, at this commit,
     built exactly this tarball, and its certificate names the same workflow and commit.
LIMIT (the Coordinator's option A, 12-20): it checks what the bundle CLAIMS, not its Sigstore signature chain (no verifier on the box). It stops a
tarball swapped by hand; it does not stop a forged bundle.
Any API error, timeout, rate limit or unreadable answer: the box builds exactly as before, no alert. A provenance failure: the box builds, and the
updater alerts as for a bad checksum (only on a box that has verified an artifact before). One "not used (provenance <code>)" line, codes only.

The rig is ORW-1700's (test_orw1700_artifact_shadow.Rig: a real git checkout, the real packer, a fake curl on PATH). Roles only, no names.
"""
import json
import shutil

import pytest

from test_orw1700_artifact_shadow import TOKEN, _sha  # noqa: F401
from test_orw1700_artifact_swap import _use, attestation, attestations, make_cert, release_meta, rig  # noqa: F401  (the swap rig fixture)

pytestmark = pytest.mark.skipif(any(shutil.which(t) is None for t in ("bash", "git", "tar")), reason="needs bash, git, tar")

USED = "==> build artifact: used (verified; engine from the artifact, /play from the artifact)"


def _calls(rig):
    return [json.loads(ln) for ln in rig.argv_log().splitlines()]


def _prov_calls(rig):
    return [a for a in _calls(rig) if any("/releases/tags/build-" in x or "/attestations/sha256:" in x for x in a)]


def _verified_before(rig):
    rig.state.mkdir(exist_ok=True)
    (rig.state / "build-artifact-verified").write_text("0" * 40 + "\n")


def _not_used(rig, code, *, alert):
    _verified_before(rig)
    line, out = _use(rig)
    assert line == f"==> build artifact: not used (provenance {code})", out
    assert "ENGINE=box" in out and "PLAY=box" in out                       # the box builds, exactly as with no artifact
    assert ("ALERT" in out) is alert and bool(rig.hook()) is alert, out
    return out


# ── the asset is used only when both reads hold ────────────────────────────────────────────────────────────────────────────────────────────────
def test_an_asset_with_its_provenance_is_used_and_both_reads_carry_no_token(rig):
    line, out = _use(rig)
    assert line == USED, out
    prov = _prov_calls(rig)
    assert len(prov) == 2                                                     # the release's record, then the attestation for its digest
    assert any(f"/repos/owner/repo/releases/tags/build-{rig.sha}" in x for x in prov[0])
    assert any(f"/repos/owner/repo/attestations/sha256:{_sha(rig.tgz)}" in x for x in prov[1])
    for argv in prov:
        assert "-K" not in argv and TOKEN not in " ".join(argv) and "Authorization" not in " ".join(argv)
    assert "anon" in (rig.curl_log.parent / "curl.log.auth").read_text() and "auth" not in (rig.curl_log.parent / "curl.log.auth").read_text().split()


def test_both_reads_have_hard_short_limits(rig):
    _use(rig)
    for argv in _prov_calls(rig):
        assert argv[argv.index("--max-time") + 1] == "10" and argv[argv.index("--connect-timeout") + 1] == "5"
        assert "--max-filesize" in argv
    rig.curl_log.unlink()
    _use(rig, env={"ORWELL_ARTIFACT_PROVENANCE_TIMEOUT": "999"})              # out of range: the default, never a long wait
    for argv in _prov_calls(rig):
        assert argv[argv.index("--max-time") + 1] == "10"


def test_the_switch_off_skips_the_reads(rig):
    line, out = _use(rig, env={"ORWELL_ARTIFACT_PROVENANCE": "0"})
    assert line == USED, out
    assert _prov_calls(rig) == []


# ── a provenance failure: not used, the box builds, alert (as for a bad checksum) ────────────────────────────────────────────────────────────
def test_an_asset_uploaded_by_a_person_is_not_used(rig):
    """The case the card is about: the tarball, its checksum file and a consistent manifest replaced by hand on the release."""
    (rig.api / "relmeta.body").write_text(json.dumps(release_meta(rig, rig.tgz, uploader="someone", kind="User")))
    _not_used(rig, "prov-uploader-not-ci", alert=True)


def test_a_release_digest_that_is_not_the_download_is_not_used(rig):
    (rig.api / "relmeta.body").write_text(json.dumps(release_meta(rig, rig.tgz, digest="sha256:" + "0" * 64)))
    _not_used(rig, "prov-asset-digest-mismatch", alert=True)


def test_a_release_without_the_asset_is_not_used(rig):
    (rig.api / "relmeta.body").write_text(json.dumps({"tag_name": f"build-{rig.sha}", "assets": []}))
    _not_used(rig, "prov-asset-missing", alert=True)


def test_no_attestation_for_the_digest_is_not_used(rig):
    (rig.api / "attest.body").unlink()                                        # the API answers 404 for a digest it holds nothing for
    _not_used(rig, "prov-no-attestation", alert=True)


def test_an_attestation_for_another_tarball_is_not_used(rig):
    (rig.api / "attest.body").write_text(json.dumps(attestations(rig, rig.tgz, subject="1" * 64)))
    _not_used(rig, "prov-subject-mismatch", alert=True)


def test_an_attestation_from_another_workflow_or_branch_is_not_used(rig):
    for wf in ({"ref": "refs/heads/feature", "repository": "https://github.com/owner/repo", "path": ".github/workflows/ci.yml"},
               {"ref": "refs/heads/main", "repository": "https://github.com/owner/repo", "path": ".github/workflows/other.yml"},
               {"ref": "refs/heads/main", "repository": "https://github.com/fork/repo", "path": ".github/workflows/ci.yml"}):
        (rig.api / "attest.body").write_text(json.dumps(attestations(rig, rig.tgz, workflow=wf)))
        _not_used(rig, "prov-workflow-mismatch", alert=True)


def test_an_attestation_for_another_commit_is_not_used(rig):
    (rig.api / "attest.body").write_text(json.dumps(attestations(rig, rig.tgz, commit="2" * 40)))
    _not_used(rig, "prov-commit-mismatch", alert=True)


def test_a_certificate_that_does_not_name_the_workflow_and_commit_is_not_used(rig):
    (rig.api / "attest.body").write_text(json.dumps(attestations(rig, rig.tgz, cert=b"0\x82 a certificate for some other identity")))
    _not_used(rig, "prov-cert-mismatch", alert=True)


def test_one_good_attestation_among_others_is_enough(rig):
    good = attestation(rig, rig.tgz)
    other = attestation(rig, rig.tgz, commit="2" * 40)
    (rig.api / "attest.body").write_text(json.dumps({"attestations": [other, {"bundle": "junk"}, good]}))
    line, out = _use(rig)
    assert line == USED, out


def test_an_attestation_served_by_link_only_is_no_judgement_and_no_alert(rig):
    """Review 12-20: an attestation whose bundle is not inline (bundle null, a bundle_url instead) cannot be read here: no judgement, no false alert."""
    (rig.api / "attest.body").write_text(json.dumps({"attestations": [{"repository_id": 4242, "bundle": None, "bundle_url": "https://example.invalid/b"}]}))
    _not_used(rig, "prov-attestation-unreadable", alert=False)
    # self-review 12-20: an entry it cannot read may be the one that holds, so beside a failed one it is still no judgement (the artifact is not
    # used either way); any unknown shape is unread; a malformed INLINE bundle is read and failed.
    other = attestation(rig, rig.tgz, commit="2" * 40)
    (rig.api / "attest.body").write_text(json.dumps({"attestations": [other, {"bundle": None, "bundle_url": "https://example.invalid/b"}]}))
    _not_used(rig, "prov-attestation-unreadable", alert=False)
    (rig.api / "attest.body").write_text(json.dumps({"attestations": [{"repository_id": 4242}]}))
    _not_used(rig, "prov-attestation-unreadable", alert=False)
    (rig.api / "attest.body").write_text(json.dumps({"attestations": [{"bundle": {"dsseEnvelope": {"payload": "%%%"}}}]}))
    _not_used(rig, "prov-subject-mismatch", alert=True)


def test_the_repository_is_compared_without_case(rig):
    """Review 12-20: the repository comes from the box's remote URL; GitHub names are case-insensitive, so other casing is the same repository."""
    import base64
    good = attestation(rig, rig.tgz)
    st = json.loads(base64.b64decode(good["bundle"]["dsseEnvelope"]["payload"]))
    wf = st["predicate"]["buildDefinition"]["externalParameters"]["workflow"]
    repo_url = wf["repository"].encode()
    wf["repository"] = wf["repository"].upper().replace("HTTPS://GITHUB.COM", "https://github.com")
    good["bundle"]["dsseEnvelope"]["payload"] = base64.b64encode(json.dumps(st).encode()).decode()
    up = repo_url.decode().upper().replace("HTTPS://GITHUB.COM", "https://github.com")
    good["bundle"]["verificationMaterial"]["certificate"]["rawBytes"] = base64.b64encode(make_cert(up + "/.github/workflows/ci.yml@refs/heads/main", rig.sha)).decode()
    (rig.api / "attest.body").write_text(json.dumps({"attestations": [good]}))
    line, out = _use(rig)
    assert line == USED, out
    # only the repository part ignores case: another ref spelling, another branch or another workflow path is not this workflow
    for tail in ("/.github/workflows/ci.yml@refs/heads/MAIN", "/.github/workflows/ci.yml@refs/heads/main2", "/.github/workflows/CI.yml@refs/heads/main",
                 "/.github/workflows/other.yml@refs/heads/main"):
        good["bundle"]["verificationMaterial"]["certificate"]["rawBytes"] = base64.b64encode(make_cert(up + tail, rig.sha)).decode()
        (rig.api / "attest.body").write_text(json.dumps({"attestations": [good]}))
        _not_used(rig, "prov-cert-mismatch", alert=True)


def test_the_alert_goes_out_only_on_a_box_that_verified_before(rig):
    (rig.api / "relmeta.body").write_text(json.dumps(release_meta(rig, rig.tgz, uploader="someone", kind="User")))
    line, out = _use(rig)
    assert line == "==> build artifact: not used (provenance prov-uploader-not-ci)", out
    assert "ALERT" not in out and rig.hook() == ""


# ── an API that cannot answer: not used, the box builds exactly as now, NO alert ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("route", ["relmeta", "attest"])
def test_a_timeout_falls_back_without_an_alert(rig, route):
    (rig.api / f"{route}.timeout").write_text("")
    _not_used(rig, "prov-timeout", alert=False)


@pytest.mark.parametrize("route", ["relmeta", "attest"])
@pytest.mark.parametrize("status", ["403", "429"])
def test_a_rate_limit_falls_back_without_an_alert(rig, route, status):
    (rig.api / f"{route}.code").write_text(status)
    _not_used(rig, "prov-rate-limited", alert=False)


@pytest.mark.parametrize("route,status", [("relmeta", "500"), ("relmeta", "404"), ("attest", "502")])
def test_an_api_error_falls_back_without_an_alert(rig, route, status):
    (rig.api / f"{route}.code").write_text(status)
    _not_used(rig, "prov-api-error", alert=False)


@pytest.mark.parametrize("route,code", [("relmeta", "prov-release-unreadable"), ("attest", "prov-attestation-unreadable")])
def test_an_unreadable_answer_falls_back_without_an_alert(rig, route, code):
    (rig.api / f"{route}.body").write_text("<html>not json</html>")
    _not_used(rig, code, alert=False)


def test_the_actions_artifact_path_is_unchanged(rig):
    """No release for the commit: the token path (ORW-1700's Actions artifact, its run checked through the API) is taken as before."""
    for n in ("reltgz.body", "relsha.body", "relmeta.body", "attest.body"):
        (rig.api / n).unlink()
    line, out = _use(rig)
    assert line.startswith("==> build artifact: used"), out
    assert _prov_calls(rig) == []


def test_the_certificate_is_read_by_its_fields_not_its_bytes(rig):
    """ORW-1776, after the 12-20 prod break (a byte pattern read the next DER item's 0x30 as part of the ref): the SAN URI and the source repository
    digest are read from the parsed certificate and compared whole."""
    import base64
    good = attestation(rig, rig.tgz)
    (rig.api / "attest.body").write_text(json.dumps({"attestations": [good]}))
    line, out = _use(rig)
    assert line == USED, out
    want = json.loads(base64.b64decode(good["bundle"]["dsseEnvelope"]["payload"]))["predicate"]["buildDefinition"]["externalParameters"]["workflow"]["repository"]
    ident = want + "/.github/workflows/ci.yml@refs/heads/main"
    cases = [
        (make_cert(ident, "2" * 40), "another commit in the digest extension"),
        (make_cert(ident, None), "no digest extension (the commit only somewhere in the bytes is not enough)"),
        (make_cert(ident + "2", rig.sha), "a longer branch name"),
        (make_cert(None, rig.sha, uris=[]), "no SAN URI"),
        (make_cert(ident, rig.sha)[:-5], "a certificate cut short does not parse"),
    ]
    for der, why in cases:
        good["bundle"]["verificationMaterial"]["certificate"]["rawBytes"] = base64.b64encode(der).decode()
        (rig.api / "attest.body").write_text(json.dumps({"attestations": [good]}))
        _not_used(rig, "prov-cert-mismatch", alert=True)
    # a second SAN URI beside the right one does not hide it
    good["bundle"]["verificationMaterial"]["certificate"]["rawBytes"] = base64.b64encode(make_cert(None, rig.sha, uris=["https://example.invalid/x", ident])).decode()
    (rig.api / "attest.body").write_text(json.dumps({"attestations": [good]}))
    line, out = _use(rig)
    assert line == USED, out
