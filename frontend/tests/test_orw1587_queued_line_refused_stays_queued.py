"""ORW-1587: a queued line refused before it left the device (the socket not up yet after a reload) stays queued; it is never bounced into the message box.

Root cause: chat.js handleChatSubmit's two pre-stream refusal branches (the socket-only refusal and the sendTurn catch) gave EVERY refused send's text back to the composer and
released its durable record. A flushed outbox send is a headless send re-using its queued bubble, so after a reload (socket still negotiating, the first drain at ~850 ms) the
queued line was dropped from the outbox and its text overwrote the composer instead of going out. Source-pinned (the refusal paths need a live socket); roles only.
"""
import os
import re

JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "js", "chat.js")


def _src():
    return open(JS, encoding="utf-8").read()


def _branch(src, start_marker, end_marker):
    a = src.index(start_marker)
    return src[a:src.index(end_marker, a)]


def test_a_keep_queued_helper_requeues_then_marks_failed_never_the_composer():
    s = _src()
    m = re.search(r"const _keepQueuedSend = \(socketDown\) => \{(.*?)\n      \};", s, re.S)
    assert m, "no _keepQueuedSend helper"
    body = m.group(1)
    assert "_queuedClientMsgId" in body            # only a flushed outbox send
    assert "_requeueOutboxItem(" in body           # back into the durable queue (dedupe-armed, capped)
    assert "_markSendFailedById(" in body          # past the cap: 'Not delivered' + Retry, still not the composer
    assert "getElementById('message')" not in body


def test_the_ws_catch_refusal_keeps_a_queued_line_out_of_the_composer():
    s = _src()
    br = _branch(s, "const _keptQueued = _keepQueuedSend(", "try { await softReloadHistory(streamSessionId); } catch (_) {}")
    assert "if (!_keptQueued) { try { _outboxReleaseInflightSend" in br
    assert re.search(r"if \(!_keptQueued\) \{\s*try \{\s*const msgEl = document\.getElementById\('message'\);\s*if \(msgEl\) msgEl\.value", br)


def test_the_socket_only_refusal_keeps_a_queued_line_and_its_bubble():
    s = _src()
    br = _branch(s, "const _keptQueuedWs = _keepQueuedSend(", "This network blocks the live connection")
    assert br.index("if (_keptQueuedWs) return;") < br.index("_userMsgEl.remove()")
    assert br.index("if (_keptQueuedWs) return;") < br.index("msgEl.value = _finalMsgWithInject")
    assert "if (!_keptQueuedWs) { try { _outboxReleaseInflightSend" in br
