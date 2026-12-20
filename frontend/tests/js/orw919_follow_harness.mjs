// ORW-919: drives static/js/chatFollow.js with a fake box. Prints one JSON line.
// ORW-1726: only a player GESTURE (wheel, touch, a scroll key, a pointer pressed on the box or its scrollbar) may unpin; a scroll event with no recent gesture is the browser's (a clamp when the box grows).
const dir = process.argv[2];
const mod = await import(dir + '/chatFollow.js');
const { createFollow } = mod;
const GESTURE_WINDOW_MS = mod.GESTURE_WINDOW_MS ?? 500;
const GESTURE_LATE_MS = mod.GESTURE_LATE_MS ?? 1500;
const box = { scrollTop: 0, scrollHeight: 1000, clientHeight: 600 };
const out = {};
let f = createFollow();
// pinned at the bottom; a reply lands in one 900px block (no scroll event: content growth never moves scrollTop)
box.scrollTop = 400; f.noteSet(400); f.onScroll(box, 1000);
box.scrollHeight += 900;
out.followsABigBlock = f.shouldFollow();
// the player scrolls up past where we put it (a wheel, then the scroll event it causes)
f.noteGesture?.(2000); box.scrollTop = 120; f.onScroll(box, 2016);
out.playerScrolledUpUnpins = !f.shouldFollow();
// more content arrives while they read: still unpinned
box.scrollHeight += 400; out.staysUnpinnedWhileReading = !f.shouldFollow();
// they scroll back to the bottom: pinned again
box.scrollTop = box.scrollHeight - box.clientHeight; f.onScroll(box, 3000); out.backAtBottomRepins = f.shouldFollow();
// our own smooth-scroll step mid-way (moving DOWN) never unpins
f = createFollow(); box.scrollTop = 100; box.scrollHeight = 3000; f.noteSet(100); box.scrollTop = 900; f.noteSet(900); f.onScroll(box, 1000);
out.ourStepMidwayStaysPinned = f.shouldFollow();

// ORW-1726 (the premiere trace): we last put the box at 146; the chat box grows twice with no player input and the browser clamps scrollTop down (146 -> 55 -> 24) while the held reply is briefly short.
f = createFollow();
f.noteSet(146);
f.onScroll({ scrollTop: 24, scrollHeight: 289, clientHeight: 190 }, 5000);
out.aClampWithNoInputStaysPinned = f.shouldFollow();
// the whole trace: the first clamp lands within the bottom slack (re-baselines where we are), the second lands below it
f = createFollow();
f.noteSet(146);
f.onScroll({ scrollTop: 55, scrollHeight: 230, clientHeight: 135 }, 5000);   // gap 40: within the slack
f.onScroll({ scrollTop: 24, scrollHeight: 289, clientHeight: 190 }, 5100);   // gap 75: below it, with no input
out.twoClampsStayPinned = f.shouldFollow();
// a clamp that lands within the bottom slack re-baselines lastSetTop: a later gesture-free event at the same place is not "below where we put it"
f = createFollow();
f.noteSet(146);
f.onScroll({ scrollTop: 55, scrollHeight: 230, clientHeight: 135 }, 5000);   // gap 40: within slack
f.noteGesture?.(5500);
f.onScroll({ scrollTop: 55, scrollHeight: 1600, clientHeight: 135 }, 5510);   // content grew (the reply revealed); a scroll event at the same top, with a gesture near
out.slackBranchRebaselines = f.shouldFollow();
// after a clamp (no input) re-baselines where the box is, the player wheeling DOWN (still short of the bottom) is not a scroll up
f = createFollow(); f.noteSet(1400);
f.onScroll({ scrollTop: 600, scrollHeight: 3000, clientHeight: 600 }, 1000);   // the browser's clamp
f.noteGesture?.(2000); f.onScroll({ scrollTop: 900, scrollHeight: 3000, clientHeight: 600 }, 2010);   // a wheel down
out.wheelDownAfterAClampStaysPinned = f.shouldFollow();
// the gesture window edge: a gesture GESTURE_WINDOW_MS before the scroll still unpins, one ms later it does not
f = createFollow(); f.noteSet(900); f.noteGesture?.(10000);
f.onScroll({ scrollTop: 300, scrollHeight: 3000, clientHeight: 600 }, 10000 + GESTURE_WINDOW_MS);
out.gestureAtWindowEdgeUnpins = !f.shouldFollow();
f = createFollow(); f.noteSet(900); f.noteGesture?.(10000);
f.onScroll({ scrollTop: 900, scrollHeight: 3000, clientHeight: 600 }, 10100);   // the gesture's own scroll (it moved nothing up): the gesture is used
f.onScroll({ scrollTop: 300, scrollHeight: 3000, clientHeight: 600 }, 10000 + GESTURE_WINDOW_MS + 1);
out.staleGestureDoesNotUnpin = f.shouldFollow();
// a slow page: the FIRST scroll event after a key press lands late (frames far apart) and still counts, up to GESTURE_LATE_MS; past that it does not
f = createFollow(); f.noteSet(900); f.noteGesture?.(10000);
f.onScroll({ scrollTop: 300, scrollHeight: 3000, clientHeight: 600 }, 10000 + GESTURE_LATE_MS);
out.lateFirstScrollAfterAGestureUnpins = !f.shouldFollow();
f = createFollow(); f.noteSet(900); f.noteGesture?.(10000);
f.onScroll({ scrollTop: 300, scrollHeight: 3000, clientHeight: 600 }, 10000 + GESTURE_LATE_MS + 1);
out.tooLateFirstScrollDoesNotUnpin = f.shouldFollow();
// ORW-1730: a scroll event at the bottom (in the slack) between a key press and its scroll is not the key's scroll: it leaves the gesture fresh, so the key's scroll, rendered late
// on a slow page, still counts as the player's (CI: Home, an event at the bottom 300 ms later, the scroll to the top 750 ms after the key; a card then pulled the reader down)
f = createFollow(); f.noteSet(2400); f.noteGesture?.(10000);
f.onScroll({ scrollTop: 2400, scrollHeight: 3000, clientHeight: 600 }, 10300);
f.onScroll({ scrollTop: 0, scrollHeight: 3000, clientHeight: 600 }, 10750);
out.aBottomScrollLeavesTheGestureFresh = !f.shouldFollow();
// ORW-1734: a key press on a very slow page: the scroll it causes renders 1800 ms after it (past GESTURE_LATE_MS), after an event at the bottom; the key's scroll still counts as the player's
f = createFollow(); f.noteSet(2400); f.noteGesture?.(10000, true);
f.onScroll({ scrollTop: 2400, scrollHeight: 3000, clientHeight: 600 }, 10300);
f.onScroll({ scrollTop: 0, scrollHeight: 3000, clientHeight: 600 }, 11800);
out.aVerySlowKeyScrollUnpins = !f.shouldFollow();
// a clamp with no key stays the browser's at the same lateness, and a key gesture is bounded by its cap
f = createFollow(); f.noteSet(2400);
f.onScroll({ scrollTop: 0, scrollHeight: 3000, clientHeight: 600 }, 11800);
out.aLateClampWithNoKeyStaysPinned = f.shouldFollow();
f = createFollow(); f.noteSet(2400); f.noteGesture?.(10000, true);
f.onScroll({ scrollTop: 0, scrollHeight: 3000, clientHeight: 600 }, 10000 + (mod.KEY_GESTURE_CAP_MS ?? 8000) + 1);
out.aKeyGestureIsBoundedByItsCap = f.shouldFollow();
// a scroll up we never set (lastSetTop null): unpins with a gesture, not without
f = createFollow(); f.onScroll({ scrollTop: 0, scrollHeight: 3000, clientHeight: 600 }, 1000);
out.unknownScrollNoGestureStaysPinned = f.shouldFollow();
f = createFollow(); f.noteGesture?.(990); f.onScroll({ scrollTop: 0, scrollHeight: 3000, clientHeight: 600 }, 1000);
out.unknownScrollWithGestureUnpins = !f.shouldFollow();
// a scrollbar thumb drag: the pointer is pressed on the box (its scrollbar) and held; a slow drag long after the press still counts, and the release ends it
f = createFollow(); f.noteSet(2400); f.notePointer?.(true, 1000);
f.onScroll({ scrollTop: 1800, scrollHeight: 3000, clientHeight: 600 }, 4000);
out.heldScrollbarDragUnpins = !f.shouldFollow();
f = createFollow(); f.noteSet(2400); f.notePointer?.(true, 1000); f.notePointer?.(false, 1100);
f.onScroll({ scrollTop: 1800, scrollHeight: 3000, clientHeight: 600 }, 4000);
out.releasedPointerDoesNotUnpin = f.shouldFollow();
console.log(JSON.stringify(out));
