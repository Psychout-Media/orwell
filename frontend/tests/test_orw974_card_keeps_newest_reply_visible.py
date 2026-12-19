"""ORW-974 (Fable's dev playtest 2026-11-19, screenshot t036): the "Welcome to the house - premiere week" card, stacked above the composer with the row of faces, covered most of the newest reply until it was
dismissed (the "scroll to newest" button showed 1). A card above the composer takes room from the chat area, but nothing moved the view: `scrollTop` stays where it was, so the tail of the newest reply slid
UNDER the card. The chat now re-pins to the bottom when its own height changes (a card mounting or growing, the composer growing) while the player is following the newest reply; a player who scrolled up to read
is never pulled down. Real engine + real FE + the scripted stub narrator + a real Chromium (the shared `_stack` fixture). Roles only."""
from __future__ import annotations

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_p0h_day1_clock_e2e import _session
from test_orw191_golden_flows import AI_BUBBLE, COMPOSER, _launch, _open, _send, _wait_settled

pytestmark = pytest.mark.browser

LINES = [f"The house settles into its evening, line {i}, with the kitchen noise carrying down the hall. " for i in range(1, 46)] + ["And the newest line ends here."]  # streamed in chunks, as a real narrator does
TAIL = "And the newest line ends here."

_VISIBLE = """([tail]) => {
  const box = document.getElementById('chat-history');
  const msgs = Array.from(box.querySelectorAll('.msg.msg-ai')).filter(e => (e.textContent || '').includes(tail));
  const last = msgs[msgs.length - 1];
  if (!last) return { found: false };
  const b = box.getBoundingClientRect(), m = last.getBoundingClientRect();
  return { found: true, overshoot: Math.round(m.bottom - b.bottom), scrollTop: Math.round(box.scrollTop), room: Math.round(box.scrollHeight - box.clientHeight) };
}"""

_MOUNT_CARD = """([id, h]) => {
  const n = window.OrwellNoticeKit.create({ id, kind: 'guide', title: 'A tall card above the composer', dismissible: true, persistDismiss: false });
  n.ensure().innerHTML = '<div style="height:' + h + 'px">tall</div>';
  return true;
}"""


def _settle(page, follow=True):
    """Wait for the chat to come to rest (up to 20 s). With `follow` (the player is following) it rests only once the newest reply is fully in view: a position that merely paused for one poll mid-catch-up on a slow page is
    not rest (ORW-996: the old rule "two equal polls" returned mid-way on CI's slow frames). A player who scrolled up (`follow=False`) rests when the position stops moving."""
    last = None
    for _ in range(67):
        page.wait_for_timeout(300)
        now = page.evaluate("() => { const b = document.getElementById('chat-history'); return [Math.round(b.scrollTop), Math.round(b.scrollHeight), Math.round(b.clientHeight)]; }")
        if follow and now[1] - now[2] - now[0] <= 3:
            return
        if not follow and now == last:
            return
        last = now


def test_a_card_mounting_above_the_composer_never_hides_the_newest_reply(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright
    _session(_stack, "orw974")
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = _open(browser, _stack)
        STUB.script.append({"deltas": LINES, "delay": 0.04})
        n0 = len(STUB.script)
        _send(page, "I look around the house.", n0)
        _wait_settled(page, TAIL)
        _settle(page)
        before = page.evaluate(_VISIBLE, [TAIL])
        assert before["found"] and before["room"] > 100, f"the reply must overflow the chat for this test to mean anything: {before}"
        assert before["overshoot"] <= 3, f"the newest reply is fully visible before any card: {before}"

        # (1) a tall card mounts above the composer: the chat area shrinks by the card's height
        assert page.evaluate(_MOUNT_CARD, ["t974-a", 260])
        _settle(page)
        after = page.evaluate(_VISIBLE, [TAIL])
        assert after["overshoot"] <= 3, f"the card covers the tail of the newest reply (overshoot {after['overshoot']}px): {after}"

        # (2) the composer grows (a long draft): the chat area shrinks again, the newest reply stays in view
        page.fill(COMPOSER, "\n".join(f"a long draft, line {i}" for i in range(1, 9)))
        _settle(page)
        grown = page.evaluate(_VISIBLE, [TAIL])
        assert grown["overshoot"] <= 3, f"a growing composer covers the tail of the newest reply: {grown}"
        browser.close()


@pytest.mark.parametrize("how", ["wheel", "keyboard"])
def test_a_player_who_scrolled_up_to_read_is_never_pulled_down_by_a_card(_stack, how):  # noqa: F811
    from playwright.sync_api import sync_playwright
    _session(_stack, "orw974b-" + how)
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = _open(browser, _stack)
        STUB.script.append({"deltas": LINES, "delay": 0.04})
        n0 = len(STUB.script)
        _send(page, "I look around the house.", n0)
        _wait_settled(page, TAIL)
        _settle(page)
        # the player scrolls up to the top of the transcript (ORW-1726: by a real gesture, so the follow rule sees the player behind the scroll; a bare scroll event is the browser's). The keyboard leg is the one
        # only the follow rule guards: a wheel or a touch also turns app.js's older auto-scroll switch off.
        if how == "wheel":
            r = page.evaluate("() => { const r = document.getElementById('chat-history').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }")
            page.mouse.move(r[0], r[1])
            for _ in range(12):
                page.mouse.wheel(0, -400)
                page.wait_for_timeout(30)
            page.wait_for_function("() => document.getElementById('chat-history').scrollTop < 5", timeout=5000)
        else:
            for attempt in (1, 2, 3):   # the page may hand focus back to the composer after a reply settles; a Home press there does not scroll the chat
                page.evaluate("() => { const b = document.getElementById('chat-history'); if (!b.hasAttribute('tabindex')) b.setAttribute('tabindex', '-1'); b.focus(); }")
                page.keyboard.press("Home")
                try:
                    page.wait_for_function("() => document.getElementById('chat-history').scrollTop < 5", timeout=5000)
                    break
                except Exception:
                    if attempt == 3:
                        raise
        page.wait_for_timeout(200)
        assert page.evaluate(_MOUNT_CARD, ["t974-b", 260])
        _settle(page, follow=False)
        top = page.evaluate("() => document.getElementById('chat-history').scrollTop")
        assert top < 40, f"a card pulled a reading player down the transcript (scrollTop {top})"
        browser.close()


# The notice zone reflows mid-reply with no player input (on the premiere the welcome card shrinks while the reply is held, then revealed): for one layout the notices are out of the way, the chat box grows
# and the browser CLAMPS scrollTop down to the new bottom; then the notices take their room back. The scroll event that clamp fires arrives with the bottom out of reach and scrollTop below where the follow
# code last put it, which ORW-919's rule read as the player scrolling up: the follow stopped and the rest of the reply was revealed off screen. Here the zone reflows every 30 ms while the reply is revealed
# (reading `scrollTop` while it is out forces the intermediate layout, i.e. the clamp), between the page's frames, so the clamps land after the follow code's own steps however slow the page is.
_REFLOW_WHILE_REVEALING = """() => {
  const box = document.getElementById('chat-history');
  const zone = document.querySelector('[data-t1726]').closest('#orwell-notice-zone') || document.querySelector('[data-t1726]').closest('.on-card');
  const st = window.__t1726 = { reflows: 0, clamps: 0, done: false };
  const revealing = () => { const m = box.querySelectorAll('.msg.msg-ai'); return m.length > 0 && !!m[m.length - 1].querySelector('[data-reveal-sr]'); };
  const h = setInterval(() => {
    if (!revealing()) { clearInterval(h); st.done = true; return; }
    st.reflows++;
    const top = box.scrollTop;
    zone.style.display = 'none';
    if (box.scrollTop < top - 2) st.clamps++;   // reading scrollTop forces layout: the browser clamps it to the grown box
    zone.style.display = '';
  }, 30);
  return true;
}"""


def test_a_notice_that_reflows_mid_reply_never_strands_the_newest_reply(_stack):  # noqa: F811
    """ORW-1726: the browser's scroll clamp (the chat box growing for a moment when the card above the composer reflows) is not the player scrolling up; only a player gesture unpins the follow."""
    from playwright.sync_api import sync_playwright
    _session(_stack, "orw1726")
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = _open(browser, _stack)
        assert page.evaluate(_MOUNT_CARD.replace('px">tall', 'px" data-t1726>tall'), ["t1726", 460])
        STUB.script.append({"deltas": LINES, "delay": 0.04})
        n0 = len(STUB.script)
        _send(page, "I look around the house.", n0)
        # the reply is being revealed (ORW-1385: the held reply paints word by word; `[data-reveal-sr]` is its screen-reader copy, present only while the reveal runs)
        page.wait_for_function("""() => { const m = document.querySelectorAll('#chat-history .msg.msg-ai'); return m.length > 0 && !!m[m.length - 1].querySelector('[data-reveal-sr]'); }""", timeout=60000, polling="raf")
        assert page.evaluate(_REFLOW_WHILE_REVEALING)
        page.wait_for_function("() => window.__t1726.done", timeout=60000)
        reflow = page.evaluate("() => window.__t1726")
        assert reflow["clamps"] > 0, f"the reflow must clamp scrollTop mid-reveal for this test to mean anything: {reflow}"
        _wait_settled(page, TAIL)
        _settle(page)
        end = page.evaluate(_VISIBLE, [TAIL])
        assert end["found"] and end["room"] > 100, f"the reply must overflow the chat for this test to mean anything: {end}"
        assert end["overshoot"] <= 3, f"the notice reflow stranded the newest reply off screen ({reflow}): {end}"
        browser.close()
