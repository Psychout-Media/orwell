// ORW-919: should the chat keep following the newest reply? The old rule gave up whenever the bottom was more than 300px away, reading that as "the player scrolled up".
// But a reply that lands in a big block (a frozen paragraph, a WebSocket splice, a decision card closing) opens the same gap without the player touching anything, so the
// view stopped following the newest reply (week-1 playtest). Here only the PLAYER can unpin: content growing never moves scrollTop, so it is not a scroll; a scroll event that
// takes scrollTop BELOW where we last put it, right after a player gesture, is the player scrolling up (unpinned); reaching the bottom again pins. Pure (no DOM): `box` is
// anything with scrollTop / scrollHeight / clientHeight, and times are milliseconds on one clock (ui.js passes performance.now()).
//
// ORW-1726: the browser moves scrollTop too. When the chat box GROWS (a card above the composer shrinks, as the premiere's welcome card does mid-reply) the browser clamps
// scrollTop down to the new bottom and fires a scroll event; if the content grows or the box shrinks back before that event is handled, it arrives with the bottom out of
// reach and scrollTop below where we put it, which the rule above read as the player scrolling up, and the rest of the reply streamed in off screen. So a scroll event unpins
// only within GESTURE_WINDOW_MS of a player gesture (wheel, touch, a scroll key) or while the player holds a pointer pressed on the box (a scrollbar thumb drag can be held
// for seconds). A scroll with no gesture behind it is the browser's: it never unpins, it only re-baselines where the box is.
// Scroll events are dispatched once per rendered frame, and a slow page (a busy phone, CI's headless Chromium: frames ~200 ms apart) can render the scroll a key press asked
// for later than GESTURE_WINDOW_MS. So the FIRST scroll event after a gesture still counts as the player's up to GESTURE_LATE_MS after it; any scroll event away from the bottom
// uses the gesture up (ORW-1730: one AT the bottom does not; a key press's scroll was rendered after one, and counted as the browser's).
export const PIN_SLACK_PX = 48;
export const GESTURE_WINDOW_MS = 500;
export const GESTURE_LATE_MS = 1500;
// ORW-1734: a scroll KEY's scroll can render far later than GESTURE_LATE_MS on a very slow device (1788 ms seen under 6x CPU throttle). So a key press keeps its gesture open until the first scroll event
// away from the bottom that follows it (the scroll it caused), bounded by this long cap rather than by a longer fixed window; with no key, GESTURE_LATE_MS still applies.
export const KEY_GESTURE_CAP_MS = 8000;

const _now = () => (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();

export function createFollow() {
  let pinned = true;
  let lastSetTop = null;      // the scrollTop we last set ourselves, or where a scroll we did not unpin on left it (null: never)
  let lastGestureAt = null;   // when the player last gave scroll input (null: never)
  let pointerHeld = false;    // a pointer is pressed on the box (its scrollbar thumb, a drag)
  let gestureFresh = false;   // no scroll event has been handled since the last gesture
  let gestureIsKey = false;   // the last gesture was a scroll key (its scroll event is rendered, not immediate)
  const gap = (box) => box.scrollHeight - box.clientHeight - box.scrollTop;
  const playerIsScrolling = (now) => {
    if (pointerHeld) return true;
    if (lastGestureAt === null) return false;
    const age = now - lastGestureAt;
    return age <= GESTURE_WINDOW_MS || (gestureFresh && age <= (gestureIsKey ? KEY_GESTURE_CAP_MS : GESTURE_LATE_MS));
  };
  return {
    /** A scroll event on the history box (ours, the player's, or the browser's clamp). */
    onScroll(box, now = _now()) {
      const player = playerIsScrolling(now);
      // ORW-1730: an event at the bottom is not the gesture's scroll (a key press's scroll can render after one, on a slow page): it leaves the gesture fresh.
      if (gap(box) <= PIN_SLACK_PX) { pinned = true; lastSetTop = box.scrollTop; return; }
      gestureFresh = false;
      const movedUp = lastSetTop === null || box.scrollTop < lastSetTop - 2;   // below where we put it (or a scroll away from the bottom we never made)
      if (!movedUp) return;
      if (player) pinned = false;          // the player scrolling up
      else lastSetTop = box.scrollTop;     // the browser's clamp: not the player; where the box is now is the new baseline
    },
    /** We moved the box ourselves. */
    noteSet(top) { lastSetTop = top; },
    /** The player gave scroll input (a wheel, a touch, a scroll key). */
    noteGesture(now = _now(), isKey = false) { lastGestureAt = now; gestureFresh = true; gestureIsKey = !!isKey; },
    /** A pointer was pressed on the box (true) or released anywhere (false). Releasing still leaves the usual gesture window for the last scroll events of a drag. */
    notePointer(down, now = _now()) { pointerHeld = !!down; lastGestureAt = now; gestureFresh = true; gestureIsKey = false; },
    /** Follow the newest content now? */
    shouldFollow() { return pinned; },
    /** A fresh start (a new session, history loaded, the player sent a message): follow again. */
    repin() { pinned = true; },
  };
}
