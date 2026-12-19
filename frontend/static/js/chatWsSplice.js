// static/js/chatWsSplice.js

/**
 * #1414 (R3 PR4): the WebSocket Phase-1 chat live-splice cluster (ADR 0017 /
 * websocket-phase1-protocol.md §3).
 *
 * The next extraction from the chat.js god-object (docs/REFACTOR-ROADMAP.md, R3), building on
 * PR0 (chatState.js) + PR1 (chatScrollEdges.js) + PR2 (chatSubmitButton.js) + PR3
 * (chatAttachments.js). Moved VERBATIM from chat.js — behavior-preserving, no logic change:
 *   - _wsChatActive() — is the socket live? (dormant when the flag is off).
 *   - _wsResetRound() / _wsPinRound(round) — the per-run live-render round lifecycle.
 *   - _wsEnsureRound() — lazily mount/find the live WS bubble to render inbound frames into.
 *   - _onWsChatFrame(frame) — the persistent inbound consumer for `chat` `event` frames.
 *   - _wsRegisterChat() — register the consumer with OrwellWs once it is available.
 *
 * This cluster was already isolated behind `_wsRegisterChat` in chat.js; it holds ONE inbound
 * consumer and the transient live-render round state (`_wsRound`/`_wsRichRun`) — both module-
 * local here. The only cross-cluster hand-off is the SENDER's up-frame pin: chat.js's
 * handleChatSubmit creates the streaming holder, then pins it as the WS render target. An ES
 * imported binding is read-only, so chat.js calls `_wsPinRound({...})` here instead of
 * reassigning `_wsRound` directly (the SSE observer/peer path still mounts its own holder via
 * `_wsEnsureRound`).
 *
 * Deps that STAY in chat.js and are read here through an injected resolver (the same
 * `_setOutboxDispatch` / `_setAttachmentsApiBase` pattern as PR2/PR3 — chat.js calls
 * `_setWsSpliceDeps({...})` once at module-eval):
 *   - `_renderLiveStream` — the SHARED incremental renderer (ADR 0015 / R2 render seam). NOT a
 *     second engine; the socket path renders through the exact same function the SSE path uses.
 *     It lives in chat.js (the R2 seam) — inject, never move.
 *   - `softReloadHistory` — the idempotent, seq-aware settle reconcile (the reconcile cluster,
 *     a later R3 PR) — inject.
 *   - `_senderLabel` — the SINGLE SOURCE for an AI message's sender label (game build ⇒ the
 *     narrator, never the raw model). Inject so the single-source contract holds.
 * `chatState._streamSessionId` (the active-stream lock) is read/written through the shared
 * chatState singleton (PR0). `_shortModel` and the incremental renderer's markdown come from
 * importable modules (chatRenderer / markdown).
 *
 * chat.js imports the four call points it still drives (`_wsChatActive`, `_wsResetRound`,
 * `_wsPinRound`, `_wsRegisterChat`) plus `_setWsSpliceDeps`, and keeps the boot registration
 * (`window.OrwellWs ? _wsRegisterChat() : addEventListener('orwell:ws-ready', …)`) at its own
 * init site exactly as before. None of these functions are on the `chatModule` public API and
 * none are called cross-file, so the export object stays byte-identical.
 *
 * Dual-load idempotent (#1399 generalized): the only module-level mutable state is the transient
 * live-render round (`_wsRound`/`_wsRichRun`), set only during an active WS stream; a second
 * evaluation would start a fresh null round, which is harmless (the same stance as the sibling
 * modules). Imported BY chat.js only (never app.js / an html shell), so there is a single module
 * record in practice.
 */

import sessionModule from './sessions.js';
import uiModule from './ui.js';
import markdownModule from './markdown.js';
import chatRenderer from './chatRenderer.js';
import { chatState } from './chatState.js';
import { createReveal } from './replyReveal.js';   // ORW-1385
import { mountHeldWriting, clearHeldWriting } from './heldWriting.js';   // ORW-1306
import { narratorWaitCopy } from './orwellToolBeats.js';   // ORW-1306: the diegetic copy lives with the other wait copy

// shortModel is a chatRenderer helper (same binding chat.js uses).
const _shortModel = chatRenderer.shortModel;

// ── chat.js-internal deps injected at module-eval (see the header) ────────────────
// _renderLiveStream (R2 render seam) + softReloadHistory (reconcile) + _senderLabel
// (the single-source sender label) all stay in chat.js; chat.js injects them through
// `_setWsSpliceDeps`. Safe no-op defaults keep a bare test import inert.
let _renderLiveStream = () => {};
let _softReloadHistory = async () => {};
let _senderLabel = (modelLabel) => (modelLabel || '');
// Mount a "responding…" thinking spinner into an observer round's holder (best-effort UX). chat.js owns
// the spinner module + label; injected so a bare test import stays inert. Returns a handle with
// `.destroy()` (or null). Default is a no-op → the incremental render is unaffected if it's absent.
let _mountThinkingSpinner = () => null;
// F1 (concurrent-session consistency): render the observer's USER bubble from the run buffer's leading
// `user_message` frame, so window B shows the prompting message before its reply. The renderer lives in
// chat.js (it composes chatRenderer + the reconcile seq/skip helpers); inject it, defaulting to a no-op
// so a bare test import stays inert.
let _renderUserMessage = () => null;
export function _setWsSpliceDeps(deps) {
  if (!deps) return;
  if (deps.renderLiveStream) _renderLiveStream = deps.renderLiveStream;
  if (deps.softReloadHistory) _softReloadHistory = deps.softReloadHistory;
  if (deps.senderLabel) _senderLabel = deps.senderLabel;
  if (deps.mountThinkingSpinner) _mountThinkingSpinner = deps.mountThinkingSpinner;
  if (deps.renderUserMessage) _renderUserMessage = deps.renderUserMessage;
}

// ── WebSocket Phase-1 chat splice (ADR 0017 / websocket-phase1-protocol.md §3) ──
//
// When OrwellWs is live, the player's turn goes UP as a `turn` frame (the reroute in
// handleChatSubmit) and the reply comes back as `chat` `event` frames — the SAME
// replay-then-tail broadcast both the sender and a peer window receive. We render
// those frames through the SAME shared incremental renderer the SSE path uses
// (`_renderLiveStream` → `createStreamRenderer`, ADR 0015) — NOT a second engine —
// and we keep the reasoning split VERBATIM (§3.4): a delta with `d.thinking` truthy
// lands in the reasoning accordion, never the public reply body.  This is the exact
// `roundReplyText`/`roundReasoningText` contract, socket-side.
//
// Dormant when the flag is off (`isActive()` false): the fetch/SSE path stays
// byte-identical, so F1–F5, g15, and the reasoning-scrub gate are untouched. Full
// live finalize/dedup runs after the server route (claude/ws-phase1-server) lands.
export function _wsChatActive() {
  try { return !!(window.OrwellWs && window.OrwellWs.isActive && window.OrwellWs.isActive()); }
  catch (_) { return false; }
}

// The live WS round render target. When the sender fires a turn we pin its
// already-created streaming holder here (via _wsPinRound) so the inbound consumer renders into
// it — the sender's own turn. A peer/observer window has no pinned holder and mounts
// its own live bubble, exactly as resumeStream does for the SSE mirror.
let _wsRound = null;   // { holder, contentDiv, state, reply, reasoning, sessionId, clientMsgId, _spinner }
// Is the CURRENT run tool-rich (multi-round)? A rich run's narration spans N rounds that history
// reconstructs as N bubbles (chatRenderer "Agent multi-bubble reconstruction"), so its ONE live WS
// holder must never be adopted at settle — it would keep round 1..N merged in a single bubble
// beside (or in place of) the reconstruction, the mirror-toolturn divergence. Same contract as the
// SSE observer's rich resume (resumeStream rich=true: discard the live holder, reload). Reset per
// run at `done` (frames arrive in run order, `done` last).
let _wsRichRun = false;
const _wsLiveRender = (t) => markdownModule.processWithThinking(markdownModule.squashOutsideCode(t));
export function _wsResetRound() { const r = _wsRound; _wsRound = null; _wsRichRun = false; _wsClearWriting(r); if (r && r._reveal) { try { r._reveal.cancel(); } catch (_) { /* best-effort */ } } if (r && r.onRelease) { const f = r.onRelease; r.onRelease = null; setTimeout(f, 0); } }

// ── ORW-1306 (PR 2): the "writing" place-holder of a held reply ───────────────────────────────────────────────────────────────────
// `held` (the first prose went into the hold) swaps the round's waiting spinner for the diegetic place-holder (heldWriting.js). The reply delta that follows
// `held_end` replaces it, at the very point the spinner used to go (clearing it on `held_end` itself would leave the bubble empty between the two frames); an
// error frame and the round's release clear it too (the end of the run, Stop, a resync, a new run, a refused send: every path releases the round through
// _wsResetRound). Chrome only: it never reads or writes round.reply / round.reasoning or the reply container. Game build only; a turn that sends no `held`
// (casting, the non-game build, the hold off) never shows it.
let _wsWritingTimer = null;   // a deferred mount (see _wsShowWriting); module-level so it can be cancelled before any round or bubble exists
function _wsShowWriting() {
  try { if (!(document.body && document.body.hasAttribute && document.body.hasAttribute('data-game-build'))) return; } catch (_) { return; }
  const live = _wsRound;
  if (live && live._spinner && live.holder && live.holder.isConnected) { _wsMountWriting(live); return; }   // a live wait: the place-holder takes over from the spinner at once
  // No waiting spinner on screen: this may be a replay (a reload or a join), where `held`, `held_end`, the reply and the end of the run arrive in one burst. Wait
  // a moment, creating nothing yet, so an already-delivered reply never flashes a place-holder or an empty bubble; a reply really still held gets it a moment later.
  if (_wsWritingTimer) return;
  _wsWritingTimer = setTimeout(() => {
    _wsWritingTimer = null;
    const round = _wsEnsureRound();
    if (round && round.holder) _wsMountWriting(round);
  }, 250);
}
function _wsMountWriting(round) {
  if (!round.holder || !round.holder.isConnected) return;
  if (round._spinner) { round._waited = true; try { round._spinner.destroy(); } catch (_) { /* best-effort */ } round._spinner = null; }   // ORW-1385: a waited-for reply is still revealed
  round._writing = mountHeldWriting(round.holder, narratorWaitCopy('writing') || 'The story is taking shape');
}
function _wsCancelPendingWriting() {
  if (_wsWritingTimer) { clearTimeout(_wsWritingTimer); _wsWritingTimer = null; }
}
function _wsClearWriting(round) {
  _wsCancelPendingWriting();
  if (!round) return;
  round._writing = null;
  if (round.holder) clearHeldWriting(round.holder);
}

// ── ORW-1379: the sender's turn after the hand-off ───────────────────────────
// The sender's pinned round lives until its run's end-of-run signal; chat.js keeps the Stop button for exactly that long (`onRelease` runs when the round is released by any teardown path).
export function _wsSenderRound() { return (_wsRound && _wsRound.clientMsgId) ? _wsRound : null; }
export function _wsHoldRound(round, onRelease) {
  if (!round || round !== _wsRound || !round.ownRunId) return false;   // already settled, or a server that names no run
  round.onRelease = onRelease;
  return true;
}
// The turn ack names the run this turn started. A synthesized ack (the run already ended) names none.
export function _wsBindRun(round, ack) {
  const d = (ack && ack.d) || {};
  if (!round || d.runId == null) return;
  round.runId = round.ownRunId = d.runId;
  if (round.priorRunId === d.runId) round.priorRunId = null;   // a duplicate ack for the run we were already tailing
  if (round.stopRequested) _wsStopRound(round);                 // Stop was pressed before the server had named the run
}
// Stop THIS turn's run, never a later or earlier one. A turn stopped while still queued behind another never runs: `onNeverRan` gives the line back.
export function _wsStopRound(round) {
  if (!round) return;
  _wsSkipReveal();   // ORW-1385: Stop shows the rest of a reply being revealed at once
  if (!round.ownRunId) { round.stopRequested = true; return; }
  const sid = (window.OrwellWs && window.OrwellWs.canonicalId && window.OrwellWs.canonicalId()) || round.sessionId;
  fetch('/api/chat/stop/' + encodeURIComponent(sid) + '?run_id=' + encodeURIComponent(round.ownRunId), { method: 'POST', credentials: 'same-origin' })
    .then((r) => (r.ok ? r.json() : null))
    .then((j) => { if (j && j.queued && round.onNeverRan) round.onNeverRan(); })
    .catch((e) => console.warn('stop failed:', e));
}
export function _onWsRunAttached(ev) {
  const id = ev && ev.detail && ev.detail.runId;
  if (_wsRound && id != null && id !== _wsRound.priorRunId) _wsRound.runId = id;
}

// Pin the sender's already-created streaming holder as the live WS render target. chat.js's
// handleChatSubmit calls this (an ES imported binding is read-only, so it can't reassign _wsRound
// itself). The inbound consumer then renders reply frames into the pinned holder and runs the
// settle on `done`.
export function _wsPinRound(round) {
  _wsSkipReveal();   // ORW-1385: a new turn shows the rest of the previous reply at once
  // ORW-1235: a window reloaded during a held reply mounts an OBSERVER waiting holder (the in-flight signal) and, on a slow boot, its outbox can then re-send the
  // same turn, which pins a SENDER holder: two waiting bubbles for one reply. An observer round that has shown nothing yet gives way to the pinned one (its
  // spinner and holder go, its render lock is released); one with text is left alone.
  const prior = _wsRound;
  if (prior && prior !== round) _wsClearWriting(prior);   // ORW-1306: a new turn ends any earlier wait
  if (prior && prior !== round && !prior.clientMsgId && !prior.reply && !prior.reasoning) {
    try { if (prior._spinner) prior._spinner.destroy(); } catch (_) { /* best-effort */ }
    try { if (prior.holder) prior.holder.remove(); } catch (_) { /* best-effort DOM cleanup */ }
    try { if (prior.sessionId) chatState._resumingStreams.delete(prior.sessionId); } catch (_) { /* Set may be absent in a bare import */ }
  }
  _wsRound = round;
}

export function _wsEnsureRound() {
  // ORW-1727: a run that had already ended when this window subscribed (a window opened or reloaded within the run's buffer window) is saved, and the history
  // paint shows its reply. An observer holder for its replay painted that reply a second time until the run's settle; if the next turn started first, the copy
  // sat above the next reply until ITS settle removed it, and that reply moved up. Such a replay gets no observer holder (a waiting one mounted for it, e.g. by
  // a ring-replayed `run-started` edge, is taken down): its end-of-run settle reconciles from history. The sender's own round is never touched.
  try {
    if (window.OrwellWs && window.OrwellWs.isFinishedReplay && window.OrwellWs.isFinishedReplay() && !(_wsRound && _wsRound.clientMsgId)) {
      const r = _wsRound;
      if (r) {
        if (r._spinner) { try { r._spinner.destroy(); } catch (_) { /* best-effort */ } }
        if (r.holder) { try { r.holder.remove(); } catch (_) { /* best-effort DOM cleanup */ } }
        if (r.sessionId) { try { chatState._resumingStreams.delete(r.sessionId); } catch (_) { /* Set may be absent in a bare import */ } }
        _wsResetRound();
      }
      return null;
    }
  } catch (_) { /* no socket module: as before */ }
  if (_wsRound && _wsRound.holder && _wsRound.holder.isConnected) return _wsRound;
  const box = document.getElementById('chat-history');
  if (!box) return null;
  // ORW-21 (mid-gen join, two live holders): a late joiner can be attached by BOTH the SSE `resumeStream` (selectSession ->
  // _checkServerStream) and this WS replay. The SSE reader already owns the session's live render (it holds `_resumingStreams`
  // and its own `data-live-holder` bubble), so mounting a second live holder here paints the same run twice and the settled
  // reconcile then sees two bubbles for one message. Yield to the SSE reader: no round of ours is live, so the lock is not ours.
  try {
    const _sid = sessionModule.getCurrentSessionId && sessionModule.getCurrentSessionId();
    if (_sid && chatState._resumingStreams.has(_sid) && !_wsRound) return null;
  } catch (_) { /* Set may be absent in a bare test import */ }
  // ORW-1427: a repaint can take the SENDER's holder off the page while its turn is still running. That round carries the turn's `onRelease` (the only thing that
  // ends the sender's streaming state), so it gets a new holder and stays the same object; replacing it left the page "streaming" for good and every later send queued.
  const sender = (_wsRound && _wsRound.clientMsgId) ? _wsRound : null;   // inline, not _wsSenderRound(): harnesses run this function body alone
  const holder = document.createElement('div');
  holder.className = 'msg msg-ai';
  holder.dataset.liveHolder = '1'; // S17: an observer's streamed holder is never finalized in place - chatReconcile rebuilds it from history at settle
  const roleLabel = _senderLabel(_shortModel(sessionModule.getCurrentModel && sessionModule.getCurrentModel()));
  const roleTs = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  // ORW-365: in a game seed with the last in-world moment on screen (as chat.js `_stampSpanHtml`, ORW-259), never the real wall clock.
  var _lastMoment = '';
  try {
    var _ms = document.querySelectorAll('#chat-history .role-timestamp-moment');
    _lastMoment = _ms.length ? (_ms[_ms.length - 1].textContent || '').trim() : '';
  } catch (_) {}
  const _tsHtml = _lastMoment
    ? '<span class="role-timestamp role-timestamp-moment" data-wall-clock="' + uiModule.esc(roleTs) + '">' + uiModule.esc(_lastMoment) + '</span>'
    : '<span class="role-timestamp">' + (((document.body && document.body.hasAttribute && document.body.hasAttribute('data-zero-clocks'))) ? '' : roleTs) + '</span>';
  holder.innerHTML = '<div class="role">' + uiModule.esc(roleLabel) +
    ' ' + _tsHtml + '</div>' +
    '<div class="body"><div class="stream-content"></div></div>';
  box.appendChild(holder);
  if (sender) {
    Object.assign(sender, { holder: holder, contentDiv: holder.querySelector('.stream-content'), state: {} });
    uiModule.scrollHistory();
    return sender;
  }
  _wsRound = { holder: holder, contentDiv: holder.querySelector('.stream-content'),
               state: {}, reply: '', reasoning: '',
               sessionId: (sessionModule.getCurrentSessionId && sessionModule.getCurrentSessionId()) || null };
  // #1570 — the OBSERVER/peer live render (window B mirroring a peer's turn) mounts ITS OWN holder
  // here; the SENDER pins its holder via `_wsPinRound` and already holds `chatState._streamSessionId`.
  // Without a lock on B, `hasActiveStream(sid)` is FALSE, so a racing `softReloadHistory` (fired by a
  // `state` edge / `orwell:gamechanged`) REBUILDS the turn destructively and B lands on the static
  // reconcile path instead of this shared incremental renderer — the mirror-parity race that trips
  // `bUsesIncrementalRenderer=false`. Register the session as an active resume stream so the reconcile
  // DEFERS to the live render; released at `done` (and on a resync teardown). Mirrors resumeStream's
  // `_resumingStreams` re-attach lock (both are "a live reader owns this session's render right now").
  try { if (_wsRound.sessionId) chatState._resumingStreams.add(_wsRound.sessionId); } catch (_) {}
  uiModule.scrollHistory();
  return _wsRound;
}

// #1596 — the engine restarted mid-stream (power outage): `orwellWs` detected its committed beatSeq
// went BACKWARDS, or a reconnect found the run we were tailing GONE, and emitted `orwell:ws-resync`.
// A wedged live render will NEVER receive its `done` (the run is dead), so its holder sits half-painted
// and its active-stream lock keeps a reconcile permanently deferred. Break the wedge: tear the stale
// holder down, RELEASE the lock (so the reconcile below is not deferred by `hasActiveStream`), then
// rebuild from the authoritative history (idempotent — a converged session is a cheap no-op). This is a
// DISTINCT window event, not `orwell:gamechanged`, so the g15 single-dispatcher rule is untouched.
export function _onWsResync(ev) {
  const reason = (ev && ev.detail && ev.detail.reason) || 'unknown';
  const sid = (ev && ev.detail && ev.detail.canonicalId) ||
              (window.OrwellWs && window.OrwellWs.canonicalId && window.OrwellWs.canonicalId()) ||
              (sessionModule.getCurrentSessionId && sessionModule.getCurrentSessionId()) || null;
  const round = _wsRound;
  const wasWedged = !!(round && round.holder);
  // ORW-272: two reasons are ROUTINE by design and must not raise the RED health event. 'run-started-empty' is the speculative holder torn down when the state channel's <=8-event ring REPLAYS a stale
  // run-started edge on every (re)subscribe (documented in orwellWs.js); 'reconnect-run-gone' is already reported, once, by its own ws:reconnect-run-gone site, so this heal would double-count it (the
  // 11-06 live session logged both for every reconnect: 7 run-gone + 17 heals). Both are still logged; only an unexplained resync (engine restart, beat-backwards, ...) is RED.
  // ORW-1023: a 'run-started-empty' teardown is benign ONLY while the torn-down holder is still the speculative one (no reply or reasoning text streamed into it); a holder that already carried text is a real loss.
  const _holderHadText = !!(round && (round.reply || round.reasoning));
  const _benignEmpty = reason === 'run-started-empty' && !_holderHadText;
  const _routineResync = _benignEmpty || reason === 'reconnect-run-gone';
  // #1599 — a resync is the AUTO-CORRECTION of a real interruption (engine restart mid-stream). It is
  // not a routine event: log it at WARN with disposition (reason + whether a wedged holder was torn
  // down) so the heal is observable, never silent. A42: it also raises the RED health event (a correction is not a cloak).
  // ORW-1023: the benign speculative-holder teardown (a stale ring replay on a page reload with no turn in flight) is COUNTED, never a fe-fail/soft-fail line; real cases still report below.
  if (_benignEmpty) {
    try { if (window.OrwellReport && window.OrwellReport.count) window.OrwellReport.count('ws:resync-heal-benign', 'run-started-empty', wasWedged ? 'speculative holder torn down' : 'no holder'); } catch (_) {}
  } else
  try { if (window.OrwellReport) window.OrwellReport.fail('ws:resync-heal', String(reason), wasWedged ? 'tore down a wedged live holder' : 'no wedged holder', { red: !_routineResync, corrected: 'history reconcile' }); } catch (_) {}
  try {
    console.warn('[chatWsSplice #1596] ws-resync (' + reason + ') — reconciling from history' +
      (wasWedged ? '; tore down a wedged live holder' : '') + ' (auto-corrected).');
  } catch (_) {}
  if (round && round._spinner) { try { round._spinner.destroy(); } catch (_) { /* best-effort DOM cleanup */ } }
  if (round && round.holder) { try { round.holder.remove(); } catch (_) { /* best-effort DOM cleanup */ } }
  _wsResetRound();
  // Release the active-stream lock whether it was pinned to the canonical id OR the tab's OWN
  // round.sessionId (Greptile #1609): after canonical adoption those DIFFER, and the sender lock in
  // `chatState._streamSessionId` holds `round.sessionId` (from `_wsPinRound`). Clearing only on `sid`
  // would leave `hasActiveStream(round.sessionId)` true, so the history reconcile keeps deferring and
  // the wedge remains. Release both, and drop both from the resuming-streams set.
  const pinnedSid = round && round.sessionId;
  if (sid) { try { chatState._resumingStreams.delete(sid); } catch (_) { /* Set may be absent in a bare test import */ } }
  if (pinnedSid && pinnedSid !== sid) { try { chatState._resumingStreams.delete(pinnedSid); } catch (_) { /* best-effort */ } }
  if (chatState._streamSessionId && (chatState._streamSessionId === sid || chatState._streamSessionId === pinnedSid)) {
    chatState._streamSessionId = null;
  }
  if (sid) {
    // A reconcile that THROWS is a real render failure — surface it (never swallow), then let the next
    // reconcile trigger retry. A42: it also raises the RED health event (uncorrected until a later reconcile succeeds).
    Promise.resolve().then(() => _softReloadHistory(sid)).catch((e) => {
      try { if (window.OrwellReport) window.OrwellReport.fail('ws:resync-reconcile-failed', 'ReconcileThrew', (e && e.message) || String(e), { red: true }); } catch (_) {}
      try { console.error('[chatWsSplice #1596] ws-resync history reconcile FAILED for ' + sid + ':', e); } catch (_) {}
    });
  }
}

// orwellWs re-attached to a genuinely-NEW run (`orwell:ws-run-boundary`; reconcile-by-id already applied
// upstream, so this fires ONCE per new run, never on a stale replay). The OBSERVER must start a FRESH
// live round for it: the server started a new per-run buffer and cancelled the old chat channel, so the
// new run's replayed deltas are about to arrive — if the PRIOR run's holder is still `_wsRound`, those
// deltas render into it (`_wsEnsureRound` reuses a connected holder) and B never mounts a fresh streaming
// container → the mirror-parity WS-leg `incrementalStream=false` divergence, AND a mid-stream "responding…"
// gap where the mirror sits blank until the first delta. Reset the round here so the new run mounts its
// OWN holder, and mount that holder + a thinking spinner IMMEDIATELY so window B shows live feedback the
// instant the peer's turn starts (bounding the blank window to edge-propagation, not first-delta time).
//
// Guard: skip when THIS window is the active SENDER — it pinned its own round via `_wsPinRound` and
// settles it on its own `done`; resetting here would tear the sender's own live bubble down. The sender
// holds `chatState._streamSessionId`; the observer never does. Mirrors the SSE observer's `!_isOwnRun`
// filter (sessionSync.js), which is why the SSE leg never had this divergence.
export function _onWsRunBoundary() {
  try { if (_wsRound && _wsRound._reveal) _wsRound._reveal.skip(); } catch (_) { /* best-effort */ }   // inline (not _wsSkipReveal): ORW-259's harness runs this function body alone   // ORW-1385: a new run shows the rest of the previous reply at once (the settle that waited for it runs first)
  try { if (chatState._streamSessionId) return; } catch (_) { /* observer path only */ }
  // ORW-259 (doubled header): the `_streamSessionId` guard above can be CLEARED while this window is
  // still the sender - the PRIOR run's late `done` releases it AFTER the new turn pinned its holder
  // (back-to-back turns). Falling through would reset the pin and mount a SECOND holder via
  // `_wsEnsureRound`, leaving the sender's pinned holder as an empty header-only bubble beside the one
  // that receives the content ("PRProduction hh:mm PRProduction hh:mm"). A pinned sender round (it
  // carries its `clientMsgId`) that is still connected and has received no content yet IS the render
  // target for the run now starting: keep it.
  if (_wsRound && _wsRound.clientMsgId && _wsRound.holder && _wsRound.holder.isConnected &&
      !_wsRound.reply && !_wsRound.reasoning) return;
  const prior = _wsRound;
  const priorRich = _wsRichRun;   // capture BEFORE _wsResetRound() clears it
  if (prior && prior.holder) {
    // Settle the PRIOR observer round like a synthetic `done`: release the #1570 live-render lock (so a
    // reconcile of the prior run isn't deferred) and reset.
    const priorSid = prior.sessionId ||
                     (window.OrwellWs && window.OrwellWs.canonicalId && window.OrwellWs.canonicalId()) || null;
    if (prior._spinner) { try { prior._spinner.destroy(); } catch (_) { /* best-effort */ } }
    // A RICH (multi-round tool) run's live holder holds rounds 1..N MERGED — never adoptable (history
    // reconstructs the run as N bubbles). Discard it, mirroring the `done` branch: otherwise
    // softReloadHistory's orphan detection sees the merged holder mismatch the N-bubble reconstruction
    // and forces a full DESTRUCTIVE rebuild instead of the cheap adopt path (avoidable churn — exactly
    // the case this PR's interrupt-mid-tail scenario can hit). A plain (single-round) run's holder is
    // adoptable by {id, seq}, so it stays in the DOM and its own settle/history reconcile adopts it.
    // ORW-1725: a prior observer holder that never received a reply or reasoning (the speculative holder a stale ring-replayed `run-started` edge mounted, whose
    // empty-ack teardown was skipped because this new run's edge came first) has nothing to adopt: it would sit as an empty bubble above the new reply until the
    // settle removed it (the reply moved up after it was shown). Discard it too.
    const priorEmpty = !prior.clientMsgId && !prior.reply && !prior.reasoning;
    if (priorRich || priorEmpty) { try { prior.holder.remove(); } catch (_) { /* best-effort DOM cleanup */ } }
    _wsResetRound();
    if (priorSid) { try { chatState._resumingStreams.delete(priorSid); } catch (_) { /* Set may be absent in a bare import */ } }
  }
  // Mount the fresh round NOW (before the first delta) so the mirror shows immediate "responding…"
  // feedback instead of a blank window; the new run's deltas then render into this same holder.
  const round = _wsEnsureRound();
  if (round && round.holder && !round._spinner) {
    try { round._spinner = _mountThinkingSpinner(round.holder); } catch (_) { /* best-effort UX only */ }
  }
}

// ORW-1235 (hold until checked): a window that joins, reloads or reconnects while a game reply is being written gets no delta until the whole checked
// reply lands, so the chat subscribe ack's `running` flag (orwellWs → `orwell:ws-run-inflight`) is its only sign a reply is coming. Mount the observer's
// holder + the same "Responding" spinner the run boundary mounts; the first delta destroys it as usual. The sender keeps its own spinner (guard as above).
export function _onWsRunInFlight() {
  try { if (chatState._streamSessionId) return; } catch (_) { /* observer path only */ }
  const round = _wsEnsureRound();
  if (round && round._writing && round._writing.isConnected) { round._waited = true; return; }   // ORW-1306: the "writing" place-holder is already the waiting state
  if (round && round.holder && !round._spinner && !round.reply) {
    try { round._spinner = _mountThinkingSpinner(round.holder); } catch (_) { /* best-effort UX only */ }
  }
}

// The persistent inbound consumer — registered ONCE, drives every `chat` event frame.
// F-2/F-4/T0-3 — the production CHYRON on the WebSocket leg. The SSE loop (chat.js) dispatches
// `orwell:announcements` from (a) the OWED `{"announcements":[…]}` event the agent loop emits for a beat the
// FE pre-resolved and (b) an advanceGame/submitDecision tool result. This consumer is the default transport
// (ORWELL_WS_TRANSPORT default-ON, #1357) and had NO branch for either, so on WS the engine's authoritative
// chyron never rendered — while the T0-3 hard-drop rail had already removed the model's restatement of the
// same fact (A-15 rehearsal 2026-11-03: 0 announcement events over ~40 turns). `_renderChyronBatch` dedups
// by announcement id, so a frame seen on both legs can never double-render.
function _dispatchAnnouncements(list) {
  if (!Array.isArray(list) || !list.length) return;
  try { window.dispatchEvent(new CustomEvent('orwell:announcements', { detail: { announcements: list } })); } catch (_) {}
}

// ── ORW-1385: the checked reply is revealed progressively ────────────────────────────────────────────────────────────────────────────────────────────
// A game reply is held until checked and then arrives as ONE delta. The reveal (replyReveal.js) paints a growing word-boundary prefix of that final text, so it
// feels like streaming. Only the painting is paced: the text, the checks and the settle are unchanged (the settle simply waits for the reveal to end).
// Not animated: real streaming (small deltas, hold off), a reply nobody waited for (history, reload and reconnect replays: the round had no waiting spinner),
// reduced-motion users, a hidden tab, and anything outside the game build.
function _revealAllowed() {
  try {
    if (!(document.body && document.body.hasAttribute && document.body.hasAttribute('data-game-build'))) return false;
    if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return false;
    if (document.hidden) return false;
  } catch (_) { return false; }
  return true;
}
// Screen readers: the animated copy is aria-hidden and a visually hidden copy carries the FULL text from the first moment; both go when the reveal ends.
function _revealA11yText(round, text) {
  try {
    let plain = text;
    try { const t = document.createElement('div'); t.innerHTML = _wsLiveRender(text); plain = t.textContent || text; } catch (_) { /* raw text is the fallback */ }
    let sr = round.holder.querySelector('[data-reveal-sr]');
    if (!sr) {
      sr = document.createElement('span');
      sr.className = 'a11y-visually-hidden';
      sr.dataset.revealSr = '1';
      round.holder.appendChild(sr);
    }
    sr.textContent = plain;
    const el = round.state && round.state._replyEl;
    if (el) el.setAttribute('aria-hidden', 'true');
  } catch (_) { /* best-effort a11y */ }
}
function _revealA11yDone(round) {
  try {
    const sr = round.holder && round.holder.querySelector('[data-reveal-sr]');
    if (sr) sr.remove();
    const el = round.state && round.state._replyEl;
    if (el) el.removeAttribute('aria-hidden');
  } catch (_) { /* best-effort a11y */ }
}
function _revealFor(round) {
  if (round._reveal) return round._reveal;
  round._reveal = createReveal({
    apply: (text) => {
      _renderLiveStream(round.contentDiv, text, round.reasoning, _wsLiveRender, round.state, round.holder);
      // the animated copy is hidden from assistive tech for as long as the reveal runs (the reply element exists only after the first paint)
      try { const el = round.state && round.state._replyEl; if (el && round._reveal && round._reveal.active()) el.setAttribute('aria-hidden', 'true'); } catch (_) { /* best-effort a11y */ }
    },
    onTarget: (text) => _revealA11yText(round, text),
    onEnd: () => {
      try { if (round.state && round.state._replyCo) round.state._replyCo.now(); } catch (_) { /* the last paint goes out now, not on the next frame */ }
      _revealA11yDone(round);
    },
    instant: () => !_revealAllowed(),
  });
  return round._reveal;
}
/** Show the rest of any reply being revealed, at once (Stop, a click, a key, a hidden tab, a new turn or run). */
export function _wsSkipReveal() {
  try { if (_wsRound && _wsRound._reveal) _wsRound._reveal.skip(); } catch (_) { /* best-effort */ }
}
let _revealSkipWired = false;
function _wireRevealSkip() {
  if (_revealSkipWired || typeof document === 'undefined' || !document.addEventListener) return;
  _revealSkipWired = true;
  document.addEventListener('keydown', _wsSkipReveal, true);
  document.addEventListener('pointerdown', _wsSkipReveal, true);   // a tap or click anywhere, the Stop button included
  document.addEventListener('visibilitychange', () => { if (document.hidden) _wsSkipReveal(); });
}

export function _onWsChatFrame(frame) {
  const d = (frame && frame.d) || {};
  // ORW-1306 (PR 3): did the frame just before this one end the hold (`held_end`)? The server sends the checked reply as ONE delta right behind it. Kept on the
  // function itself (not a module variable) so the harnesses that run this function body alone still run it.
  const afterHeldEnd = !!_onWsChatFrame._afterHeldEnd;
  _onWsChatFrame._afterHeldEnd = false;
  if (Array.isArray(d.announcements)) { _dispatchAnnouncements(d.announcements); return; }
  // F1 (concurrent-session consistency): the run buffer leads with the prompting USER turn (seq 0),
  // so it arrives BEFORE any assistant delta. Render the observer's user bubble AHEAD of the reply
  // holder (`_wsRound.holder` if a run-boundary already pre-mounted it, else it lands in seq order and
  // the reply holder mounts after). The SENDER's own bubble already exists → the renderer dedups by
  // clientMsgId and only stamps {id, seq} (never a duplicate). Cause-before-effect on the WS leg too.
  // ORW-408: the server's "still working" beat while a sentence is being re-voiced; nothing to render (the socket stays warm, the idle timers see traffic).
  if (d.type === 'keepalive') return;
  // ORW-1331 B1 / ORW-1306: the hold's start and end markers drive the "writing" place-holder (the same in every window: this one consumer renders them all).
  // PR 3: `held_end` also marks the next delta as the whole checked reply (`_heldWhole` below), so the settle keeps its bubble.
  if (d.type === 'held') { _wsShowWriting(); _onWsChatFrame._afterHeldEnd = false; return; }
  if (d.type === 'held_end') { _wsCancelPendingWriting(); _onWsChatFrame._afterHeldEnd = true; return; }   // the reply delta right behind it replaces the place-holder (below)
  if (d.error || (typeof d.status === 'number' && d.status >= 400)) _wsClearWriting(_wsRound);   // ORW-1306: a failed turn is not still being written
  if (d.type === 'user_message') {
    try { _renderUserMessage(d, { beforeEl: (_wsRound && _wsRound.holder) || null }); } catch (_) {}
    return;
  }
  // A tool/agent-round marker ⇒ this run is RICH (multi-round). The WS splice renders the whole
  // run into one holder (it has no per-round bubble machinery), so flag it — the `done` branch
  // discards the merged holder and lets softReloadHistory rebuild the N-bubble reconstruction.
  if (d.type === 'agent_step' || d.type === 'tool_start' || d.type === 'tool_output' || d.type === 'tool_progress') {
    _wsRichRun = true;
    // The model's own advanceGame/submitDecision result carries the same Vault-free `announcements` (chat.js seam).
    if (d.type === 'tool_output' && (d.tool === 'advanceGame' || d.tool === 'submitDecision')) {
      try { const _adv = JSON.parse(d.output || '{}'); _dispatchAnnouncements(_adv && _adv.announcements); } catch (_) {}
    }
    return;
  }
  if (typeof d.delta === 'string') {
    const round = _wsEnsureRound();
    if (!round) return;
    // ORW-1385: only a reply somebody WAITED for is revealed; a replay (history, reload, reconnect) arrives with no waiting spinner and is shown at once.
    if (round._spinner) round._waited = true;
    if (!d.thinking && round._revealOk === undefined) round._revealOk = !!round._waited;
    if (round._spinner) { try { round._spinner.destroy(); } catch (_) {} round._spinner = null; }
    if (!d.thinking && (round._writing || _wsWritingTimer)) _wsClearWriting(round);   // ORW-1306: the reply itself replaces the place-holder (reasoning leaves it up)
    // The reasoning CHANNEL SPLIT is sacred (§3.4): thinking → the accordion, the
    // clean reply → the body. `_renderLiveStream` places reasoning in a default-
    // collapsed `.thinking-section` and the reply in `.live-reply-content` — reasoning
    // can NEVER paint in the public reply container, by construction.
    if (d.thinking) round.reasoning += d.delta;
    else            round.reply += d.delta;
    // ORW-1306 (PR 3): a reply delivered whole = the round's only reply delta, the one right behind `held_end`. Any other reply delta (unheld streaming, a second
    // delivery) clears it, so only the held reply keeps its node at the settle (below); everything else settles exactly as before.
    if (!d.thinking) { round._replyDeltas = (round._replyDeltas || 0) + 1; round._heldWhole = afterHeldEnd && round._replyDeltas === 1; }
    if (!d.thinking && (round._revealOk || (round._reveal && round._reveal.active()))) {
      _wireRevealSkip();
      _revealFor(round).update(round.reply, !!round._revealOk);   // paints (paced, or at once when it is real streaming)
      return;
    }
    _renderLiveStream(round.contentDiv, round.reply, round.reasoning, _wsLiveRender, round.state, round.holder);
    return;
  }
  if (d.type === 'message_saved') {
    // Stamp the server db id so the settle reconcile adopts THIS bubble with zero
    // churn (mirrors resumeStream's savedDbId — no db-id-less duplicate).
    // ORW-1427: our own reply's text always precedes its save, so a save reaching a sender round that has shown nothing is the PREVIOUS run replayed (a reload). Stamping
    // its row id on the new holder let the history repaint remove that holder as an old message while the turn was still running.
    if (_wsRound && _wsRound.clientMsgId && !_wsRound.reply && !_wsRound.reasoning) return;
    if (_wsRound && _wsRound.holder && d.id != null) _wsRound.holder.dataset.dbId = String(d.id);
    // M2-6: the beat's IN-WORLD moment rides the same event (chat_routes) — show it on the
    // LIVE mirror bubble too, so window B reads "Week 1 · Eviction night" during the stream
    // exactly like the sender + the reload render (chatRenderer.roleTimestamp), instead of the
    // wall clock until the settle reconcile. Wall clock demoted to hover/dataset (parity, ADR
    // 0012). Absent moment ⇒ untouched (neutral wall-clock stamp). Timestamps are excluded from
    // the mirror-parity transcript diff, so this is presentation-only.
    if (_wsRound && _wsRound.holder && typeof d.moment === 'string' && d.moment.trim()) {
      var _ts = _wsRound.holder.querySelector('.role-timestamp');
      if (_ts) {
        // Demote the wall clock to hover/dataset BEFORE swapping the visible text to the moment,
        // the SAME way chat.js _applyServerTimestamp / chatRenderer.js roleTimestamp do: prefer the
        // SERVER-minted `d.ts` (the message_saved frame carries it) so the hover reads identically
        // across windows; fall back to the bubble's existing wall-clock text if `ts` is absent/bad.
        var _wd = d.ts ? new Date(d.ts) : null;
        if ((document.body && document.body.hasAttribute && document.body.hasAttribute('data-zero-clocks'))) {
          // ORW-379: no real time anywhere on screen
        } else if (_wd && !isNaN(_wd.getTime())) {
          _ts.title = _wd.toLocaleString();
          _ts.dataset.wallClock = _wd.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        } else if (!_ts.dataset.wallClock && !_ts.classList.contains('role-timestamp-moment')) {
          // review of ORW-365: a holder seeded with the in-world moment already carries its wall clock; never store the moment text as one
          _ts.dataset.wallClock = _ts.textContent;
        }
        _ts.textContent = d.moment.trim();
        _ts.classList.add('role-timestamp-moment');
      }
    }
    return;
  }
  if (d.done) {
    // ORW-1379: a late end-of-run signal for an older run must not clear this round's spinner or settle it.
    if (d.runId != null && _wsRound && ((_wsRound.runId != null && d.runId !== _wsRound.runId) || d.runId === _wsRound.priorRunId)) return;
    // ORW-1385: the end-of-run signal follows the held reply within milliseconds; the settle waits until the reveal has shown the whole reply (or was skipped).
    if (_wsRound && _wsRound._reveal && _wsRound._reveal.active()) {
      if (!_wsRound._settleQueued) { _wsRound._settleQueued = true; const r = _wsRound; r._reveal.whenEnded(() => { if (_wsRound === r) _onWsChatFrame(frame); }); }
      return;
    }
    // Terminal sentinel (maps `[DONE]`, §3.2). Release the live holder and run the
    // settle reconcile from history — the SAME idempotent, seq-aware softReloadHistory
    // the SSE path settles through; it adopts the streamed bubble by {id, seq}.
    const round = _wsRound;
    const rich = _wsRichRun;
    const sid = (round && round.sessionId) ||
                (window.OrwellWs && window.OrwellWs.canonicalId && window.OrwellWs.canonicalId()) ||
                (sessionModule.getCurrentSessionId && sessionModule.getCurrentSessionId());
    if (round && round._spinner) { try { round._spinner.destroy(); } catch (_) {} }
    try { clearHeldWriting(document.getElementById('chat-history')); } catch (_) { /* ORW-1306: the run is over: no "writing" place-holder outlives it, in any bubble */ }
    // ORW-1306 (PR 3): a reply delivered whole (held until checked) stays on screen and keeps its node: the reconcile below builds the saved row INTO this bubble
    // (chatReconcile, `_orwKeepOnSettle`), never a new one, and never removes it first. It needs the saved row's id to be matched (message_saved stamps it).
    const keepWhole = !!(round && round.holder && round._heldWhole && round.holder.dataset && round.holder.dataset.dbId);
    if (keepWhole) round.holder._orwKeepOnSettle = true;
    // A RICH (multi-round) run's live holder holds rounds 1..N MERGED — never adoptable (history
    // reconstructs the turn as N bubbles). Discard it; the reload below rebuilds the real shape.
    // Mirrors the SSE observer's rich resume contract (mirror-toolturn parity, #1087).
    // ORW-1306: except a reply delivered whole: removing it here blanked the reply until the history fetch came back; it is rebuilt in place (or, when its row
    // renders as several text bubbles, replaced by them) by the same reconcile.
    if (rich && round && round.holder && !keepWhole) { try { round.holder.remove(); } catch (_) {} }
    _wsResetRound();
    // #1570 — release the OBSERVER live-render lock (added in _wsEnsureRound) so the settle reconcile
    // below can actually rebuild. Harmless no-op for the SENDER (it never took the resuming lock).
    // ORW-21: only release the lock if THIS splice took it (a round existed). With no round the lock is the SSE resumeStream's,
    // and dropping it would let the settle reconcile rebuild under a reader that is still painting (-> a second, finalized bubble).
    if (sid && round) { try { chatState._resumingStreams.delete(sid); } catch (_) {} }
    if (sid && chatState._streamSessionId === sid) chatState._streamSessionId = null; // release the active-stream lock
    if (sid) { try { _softReloadHistory(sid); } catch (_) {} }
    return;
  }
}

export function _wsRegisterChat() {
  try { if (window.OrwellWs && window.OrwellWs.onFrame) window.OrwellWs.onFrame('chat', _onWsChatFrame); }
  catch (_) {}
}
