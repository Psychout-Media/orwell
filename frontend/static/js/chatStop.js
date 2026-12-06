// static/js/chatStop.js
/**
 * #1414 (R3 PR9) / ORW-761 slice 1 — the Stop/cancel path's self-contained pieces, moved out of chat.js with NO logic change.
 * handleChatSubmit still owns the per-turn locals (currentHolder / currentSpinner / currentAccumulated are reassigned there), so it keeps those assignments and calls these.
 * Imported only from chat.js (never app.js / an html shell), so #1399 single-eval holds.
 */
import chatRenderer from './chatRenderer.js';
import { _wsSenderRound, _wsResetRound } from './chatWsSplice.js';

const createMsgFooter = (...a) => chatRenderer.createMsgFooter(...a);

/** Show a "Cancelled by user" record in `holder` for THIS tab's live view only.
 *
 *  #1728 (D1/T2) — cancel = discard: a generation cancelled before any tokens streamed must
 *  NOT persist a durable assistant row. This used to `inject_messages` an empty
 *  `{stopped:true, cancelled:true}` placeholder "so the turn survives a refresh" — which is
 *  exactly the bug (a fresh bundle showed TWO such zero-length rows at one timestamp). There is
 *  nothing to survive a refresh WITH: the turn produced no content, so discarding it entirely
 *  (no DB row at all) is the correct "cancel" — not persisting an empty stand-in for it. The
 *  local indicator below is purely transient UI feedback for the tab that clicked Stop. */
export function _renderCancelledBubble(holder) {
  if (!holder) return;
  // ORW-1427: "cancelled" means NOTHING was shown. A reply that is already on screen (a held reply being revealed word by word, or one the socket round no longer owns) is kept as shown:
  // Stop must never replace text the player has read with "[Cancelled by user]".
  const _shown = holder.querySelector('.body');
  if (_shown && (_shown.textContent || '').trim()) { holder.classList.remove('streaming'); return; }
  holder.dataset.raw = '';
  const body = holder.querySelector('.body');
  if (body) {
    body.innerHTML = '';
    const indicator = document.createElement('div');
    indicator.className = 'stopped-indicator';
    const label = document.createElement('span');
    label.style.fontStyle = 'italic';
    label.style.opacity = '0.7';
    label.textContent = '[Cancelled by user]';
    indicator.appendChild(label);
    body.appendChild(indicator);
  }
  if (typeof createMsgFooter === 'function' && !holder.querySelector('.msg-footer')) {
    holder.appendChild(createMsgFooter(holder));
  }
}


/** Stop: stop the agent-thread wave animations, mark the threads "stopped", and drop any thinking spinners. */
export function _cleanStoppedAgentUi() {
  // Clean up any running agent thread nodes (stop wave animation, remove "running" state)
  document.querySelectorAll('.agent-thread-node.running').forEach(node => {
    if (node._waveInterval) { clearInterval(node._waveInterval); node._waveInterval = null; }
    if (node._elapsedTicker) { clearInterval(node._elapsedTicker); node._elapsedTicker = null; }
    node.classList.remove('running');
    // The timeline dot is the SINGLE state marker (no separate glyph): dropping
    // `.running` settles it to the solid done fill, and the "stopped" status below
    // labels the halt.
    const wave = node.querySelector('.agent-thread-wave');
    if (wave) wave.textContent = '';
    const statusEl = node.querySelector('.agent-thread-status');
    if (!statusEl) {
      const header = node.querySelector('.agent-thread-header');
      if (header) {
        const s = document.createElement('span');
        s.className = 'agent-thread-status';
        s.textContent = 'stopped';
        header.appendChild(s);
      }
    }
  });
  document.querySelectorAll('.agent-thread.streaming').forEach(t => t.classList.remove('streaming'));

  // Clean up any thinking spinners
  document.querySelectorAll('.agent-thinking-dots').forEach(el => {
    if (el._spinner) el._spinner.destroy();
    el.remove();
  });
}

/** Stop on a socket-rendered turn (ORW-1379): release its pinned round. Returns the round (or null when the turn was not on the socket); the caller clears its own per-turn locals. */
export function _releaseStoppedRound() {
  const _stopRound = _wsSenderRound();
  if (_stopRound) {
    if (_stopRound._spinner) { try { _stopRound._spinner.destroy(); } catch (_) {} }
    if (!_stopRound.reply && !_stopRound.reasoning) { _renderCancelledBubble(_stopRound.holder); _stopRound.holder.classList.remove('streaming'); }
    try { if (_stopRound._reveal) _stopRound._reveal.skip(); } catch (_) { /* best-effort */ }   // ORW-1427: Stop shows the REST of a held reply at once (the full saved text), never cancels the reveal half done; skip() paints the whole reply before the round is released
    _wsResetRound();   // releases the hold: the turn's own settle runs (it drains anything queued meanwhile)
  }
  return _stopRound;
}
