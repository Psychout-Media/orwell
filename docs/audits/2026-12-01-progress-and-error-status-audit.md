# Progress and error status audit (ORW-1204)

Kevin, 2026-11-30: there is no progress or understanding of what is happening during loading moments, and no progress or error status anywhere on the front end through the user journey. This audits every wait the player can hit, what they see today, and what the shared status component (`frontend/static/js/orwellProgress.js`, wired by `orwellProgressWire.js`) now does for it.

Legend for "Shared component": **wired** = driven by `OrwellProgress` in this PR; **wired (slice 2)** = moved onto the component by ORW-1204 slice 2.

| # | Wait | Where in the code | What the player saw before | Shared component |
|---|------|-------------------|----------------------------|------------------|
| 1 | Sign-in submit | `frontend/static/login.html` (submit handler, `submitBtn.disabled = true`) | Button greys out; failures print an inline line | **wired (slice 2)**: "Signing in..." within 300 ms, slow note, plain error + Retry that resubmits |
| 2 | App boot | `#app-loader` in `frontend/static/index.html`, `_no_engine_page.py` documents it | A boot spinner; no stage, no error if it never leaves | **wired (slice 2)**: `orwellBootStatus.js` says "Loading the house", then a slow note, then a plain error + Reload |
| 3 | Cast genesis and author warm | `POST /api/orwell/prewarm-cast` (`frontend/routes/orwell_routes.py`), `_orwellShowSeedingIndicator` in `orwellOnboarding.js` | "Producers are getting the house ready", then nothing | **wired**: the readiness stages of ORW-1205 ("Setting up your season" and on) arrive as the cast stage event, so genesis, house and identity are named; no separate emitter was needed |
| 4 | Cast authoring progress during the casting interview | `GET /api/orwell/cast-progress`, `_castCuePoll` in `orwellOnboarding.js` | A notice-kit line with phase text, no count, silent if the poll failed | **wired**: "Building your cast 9/15", slow note + Retry, error + Retry after 3 failed polls |
| 5 | Portrait warm and screen-test photos | `POST /api/orwell/warm-portraits`, `cast_progress` `faces` phase | The same cue text | **wired**: "Taking screen-test photos n/15" on the same stage event |
| 6 | Headshot studio (upload, generate 3, finalize) | `orwellHeadshot.js` (`/portrait/intake`, `/studio/generate`, `/studio/finalize`) | A one-line message; "may be offline" on failure | **wired (slice 2)**: upload, generate and finalize each run on the status line (stage, slow note, plain error + Retry); a lost generate response keeps the line up while the ORW-1213 poll runs |
| 7 | Casting interview turn | `handleChatSubmit` in `chat.js`, `OrwellWs.sendTurnWhenLive`, `chat_stream` in `frontend/routes/chat_routes.py` | A thinking spinner in the bubble; nothing if the ack never came | **wired**: Sending, Waiting for the house, server stage, slow + button, error + Retry |
| 8 | Casting to house entry cutover | `orwellFinalizing.js` ("Production is finalizing your casting") | A pulsing line, no limit, no error | **wired (slice 2)**: the card is unchanged (source-pinned); a status line under it stays silent until 45 s, then "taking longer than usual" + Reload |
| 9 | Every game turn (chat, scenes, narration) | same path as 7; `chat_stream` emits the `status` frame and now a `stage` frame | Spinner in the bubble | **wired** (same as 7) |
| 10 | Ceremony steps (Continue on HOH, noms, veto, eviction) | `orwellDecision.js` (Continue press, `/api/orwell/ceremony-continue`), `orwellNightStatus.js` | Button state; the narration is a normal turn | turn part wired; **wired (slice 2)**: the Continue press shows a status line, slow note, and error + Retry that presses again |
| 11 | Message queued offline or held for an update | `chatOutbox.js` (tag text `queued - offline`, `one moment...`) | A small tag on the bubble | tag stays; component shows **queued** for an unconfirmed ack and **reconnecting** for a drop |
| 12 | Daily recap, retrospective, finale reveals | `orwellRetrospective.js`, `orwellFinale.js`, `orwellMemoryWall.js` (`OrwellWindow.setLoading`, "refreshing" hint) | A faint title hint after a delay; no error, no retry | **wired (slice 2)**: `OrwellWindow.setLoading` (recap, finale, memory wall) shows the status line with slow note and error + Retry; `/recap` now returns a `recap` stage event (done or plain error) |
| 13 | New season, fast-forward to finale | `orwellNewSeason.js` (`/next-season`, `/conclude-season`, `setMsg`) | A line in the panel; the fast-forward is long with no stage | **wired (slice 2)**: both calls show a status line, slow note, and error + Retry that sends again |
| 14 | Session switch and history load | `sessions.js` (`createLoadingRow('Loading...')`), `test_session_switch_loading_bar.py` | A loading row | **wired (slice 2)**: the row gains the status line with slow note and error + Retry that loads again |
| 15 | Server restart or deploy mid-turn | `OrwellWs.isReconnecting`, `update-holding` in `orwellWs.js`, `orwell:ws-resync` | A held bubble tag; the pending turn resumed or was silently reconciled | **wired**: "Reconnecting...", then back to the stage, or "The game restarted and this turn was interrupted" + Retry |
| 16 | Socket drop, phone wake, browser offline | `orwellWs.js` reconnect loop, `window` `offline`/`online` | Engine banner (`orwellEngineStatus.js`) after its grace | **wired**: `offline` and `online` events move every active status line to reconnecting and back |
| 17 | Engine down | `orwellEngineStatus.js` (RED/AMBER banner from `/api/orwell/health`) | A top banner (already honest, not changed) | existing, kept |
| 18 | A turn that failed on the server | `chat.js` `_renderStreamDropRetry` (ORW-1143) | A retry card | existing card kept; the status line also shows the error with Retry |

## Delivery bugs are not this card

The casting reply shown only on the next send, out-of-order messages, a dropped reply and the repeated introduction are ORW-1203, owned by the coordinator. The wire module only observes `sendTurn`, `sendTurnWhenLive` and the `chat` frames; it changes nothing that is sent, ordered or rendered.

## The component contract

- **Within 300 ms**: `start()` writes the DOM synchronously; the wire calls it from the send itself (measured in `frontend/tests/test_orw1204_progress_browser.py`).
- **Stage**: a stage event names the stage; `label` plus `n/of` reads "Building your cast 9/15". Any new text or count re-arms the slow limit.
- **Slow**: after `slowMs` without progress it says "This is taking longer than usual" and shows a button (Retry when the caller gave a retry, else Reload).
- **Error**: a plain message, `role="alert"`, with Retry. Never a spinner with no end.
- **Queued / reconnecting**: separate states, so an unconfirmed message reads as queued and a drop reads as reconnecting.
- **A11y**: one `role="status"` / `aria-live="polite"` region; the error state is `role="alert"` / `aria-live="assertive"`; the button is at least 44 px; the pulse stops under `prefers-reduced-motion`.

## Stage event schema (server, `frontend/src/stage_events.py`)

`{"type":"stage","v":1,"job":"cast"|"turn"|"recap","stage":"<id>","state":"running"|"done"|"error","label":"<text>","n":<int>,"of":<int>,"message":"<plain error>"}`. Counts and plain words only; no cast content. Transports that already exist: the `chat_stream` SSE `data:` line (the WS leg carries it inside `event.d`) and the `stage` field of `GET /api/orwell/cast-progress`, which is projected through the closed ORW-965 shape.
