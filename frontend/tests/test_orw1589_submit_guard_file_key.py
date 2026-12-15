"""ORW-1589 (review of #4331): the 300 ms double-submit guard keys a file-only submit by its files, so two different files sent inside 300 ms are two sends."""
import os
import re

APP_JS = os.path.join(os.path.dirname(__file__), "..", "static", "app.js")


def test_the_submit_guard_key_includes_the_pending_files():
    src = open(APP_JS, encoding="utf-8").read()
    m = re.search(r"function handleSubmit\(e\)(.*?)// Compare mode", src, re.S)
    assert m, "handleSubmit not found"
    body = m.group(1)
    assert re.search(r"_hasAttachments\(\)\)\s*\{\s*try\s*\{\s*_submitText\s*\+=.*getPendingInfo", body), "a file-only submit's key must carry its files"
    assert "_submitting.text === _submitText" in body and "text: _submitText" in body, "the guard compares and arms the same key"
