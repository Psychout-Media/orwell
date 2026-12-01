"""ORW-1213 / ORW-1223: client fixes, pinned by source (the browser cannot run here).

1213: a failed or aborted studio generate request is not "the photo service is offline"; the page says it is still
working and polls the intake status until options appear. Only the server's own JSON can say the service is offline.
1223: a restored outbox record older than the replay limit is dropped, never re-sent."""
import pathlib
import re

FE = pathlib.Path(__file__).resolve().parent.parent
HS = (FE / "static" / "js" / "orwellHeadshot.js").read_text()
OB = (FE / "static" / "js" / "chatOutbox.js").read_text()


def _fn(src, name):
    i = src.index("async function " + name) if ("async function " + name) in src else src.index("function " + name)
    return src[i:i + 1800]


def test_generate_catch_never_says_offline_and_polls_intake():
    block = _fn(HS, "studioGenerate")
    catch = block[block.index("catch (e)"):]
    catch = catch[:catch.index("render();")]
    assert "offline" not in catch.lower()
    assert "Still working on your options" in HS
    assert "pollStudioOptions" in catch


def test_poll_helper_reads_intake_every_three_seconds_until_candidates():
    i = HS.index("async function pollStudioOptions")
    block = HS[i:i + 1600]
    assert "/api/orwell/portrait/intake" in block
    assert "3000" in block
    assert "ik.candidates" in block and "ik.generating" in block


def test_non_ok_generate_response_also_polls():
    block = _fn(HS, "studioGenerate")
    assert "pollStudioOptions" in block[:block.index("catch (e)")]


def test_outbox_restore_drops_records_past_the_age_limit():
    assert re.search(r"OUTBOX_MAX_REPLAY_AGE_MS\s*=", OB)
    i = OB.index("function _restoreOutboxFromStorage")
    block = OB[i:OB.index("_persistOutbox(); // normalize", i)]
    assert "OUTBOX_MAX_REPLAY_AGE_MS" in block
    guard = block.index("OUTBOX_MAX_REPLAY_AGE_MS")
    assert guard < block.index("const item = {")
    assert block.index("it.state === 'failed'") < guard  # failed (explicit Retry) records are unaffected
