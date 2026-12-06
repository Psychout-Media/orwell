// static/js/chatLiveStream.js
/**
 * #1414 (R3 PR13) / ORW-761 slice 5 - the SHARED live-stream renderer (ORW-156 frame coalescer + R2 `_renderLiveStream`), moved out of chat.js with NO logic change.
 * Both the sender (`_renderStreamSoon`) and the mirror/observer (resumeStream, chatWsSplice via the injected `renderLiveStream`) paint through these two functions, so the two windows share one cadence and one renderer.
 * Imported only from chat.js (#1399 single-eval). It holds no module state: the per-stream scratch object is the caller's `state`.
 */
import uiModule from './ui.js';
import markdownModule from './markdown.js';
import chatRenderer from './chatRenderer.js';
import { createStreamRenderer } from './streamingRenderer.js';
import { isGameBuild } from './orwellToolBeats.js';

const stripToolBlocks = (...a) => chatRenderer.stripToolBlocks(...a);

// ORW-156: ONE per-frame coalescer shared by the sender (`_renderStreamSoon`) and the mirror/observer (`_renderLiveStream`), so both
// windows paint on the same cadence. `soon()` schedules `run` once per animation frame with a 100 ms timer backstop (rAF does not fire in a
// hidden/backgrounded window); `now()` runs a pending `run` immediately; `cancel()` drops it. `run` always renders the LATEST buffers.
export function _makeFrameCoalescer(run) {
  let raf = 0;
  let timer = 0;
  const cancel = () => {
    if (raf && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(raf);
    clearTimeout(timer);
    raf = 0;
    timer = 0;
  };
  const fire = () => { cancel(); run(); };
  return {
    soon() { if (raf || timer) return; if (typeof requestAnimationFrame === 'function') raf = requestAnimationFrame(fire); timer = setTimeout(fire, 100); },
    now() { if (raf || timer) fire(); },
    cancel,
  };
}

/**
 * R2 (refactor-roadmap / ADR 0012 §3.3): the SHARED incremental live-stream renderer that BOTH
 * the sender (its `.live-reply-content` path) and the observer (resumeStream) feed, so two windows
 * on one game render the LIVE stream through the SAME machinery — `createStreamRenderer` (freeze
 * finalized blocks, re-render only the growing tail, token-fade) — not a per-delta full repaint.
 * The observer used to `contentDiv.innerHTML = processWithThinking(_combined())` on EVERY delta
 * (renderDelta) — a different live engine that unmounts+remounts the whole subtree per token, the
 * two-window "scratch and grind". This unifies it.
 *
 * The reasoning CHANNEL SPLIT is sacred and preserved BY CONSTRUCTION: `replyText` (the public
 * reply) feeds the incremental renderer into `.live-reply-content`; `reasoningText` lands ONLY in a
 * default-collapsed `.thinking-section` accordion above it — reasoning can NEVER paint in the public
 * reply container. (`stripToolBlocks` keeps not-yet-finalized tool syntax out of the reply, matching
 * the sender's `_renderStream`.)
 *
 * `render` is the canonical reply renderer the CALLER supplies (the same `processWithThinking ∘
 * squashOutsideCode` shape the sender's `_renderStream` feeds `createStreamRenderer`) — so this helper
 * never invents its own markdown path; it shares the caller's. `state` is a per-stream scratch object
 * the caller owns (`{}` initially); the helper hangs the accordion refs + the reply renderer off it
 * across delta calls. Idempotent + self-contained: it only ever writes its own children of
 * `contentDiv`.
 *
 * `wrap` (#828) is the outer `.msg` bubble — passed through to `chatRenderer.applyOocClass` so the
 * OBSERVER's bubble gets the SAME `.msg-ooc`/`.msg-ooc-producer` wrap classification the sender's
 * `_renderStream` applies, live, instead of only picking it up on a later reload.
 */
export function _renderLiveStream(contentDiv, replyText, reasoningText, render, state, wrap) {
  if (!contentDiv) return;
  const reasoning = (reasoningText || '').trim();
  // 1) Reasoning → a default-COLLAPSED live accordion at the top of the content. Created lazily the
  //    first time reasoning arrives; never placed in the reply container (the channel split).
  if (reasoning) {
    if (!state._thinkSection) {
      const sec = document.createElement('div');
      sec.className = 'thinking-section';
      const domId = 'resume-think-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8);
      // M2-7 — game build reads the reasoning accordion as diegetic "Production notes".
      const _thinkLabel = isGameBuild() ? 'Production notes' : 'View thinking process';
      sec.innerHTML =
        '<div class="thinking-header" data-thinking-id="' + domId + '">' +
          '<div class="thinking-header-left"><span class="live-think-header-text">' + _thinkLabel + '</span></div>' +
          '<span class="thinking-toggle live-think-toggle" id="' + domId + '-toggle"></span>' +
        '</div>' +
        '<div class="thinking-content" id="' + domId + '"><div class="thinking-content-inner live-think-inner"></div></div>';
      contentDiv.insertBefore(sec, contentDiv.firstChild);
      state._thinkSection = sec;
      state._thinkInner = sec.querySelector('.live-think-inner');
    }
    if (state._thinkInner) {
      const t = reasoning.replace(/^\s*Thinking(?:\s+Process)?:\s*/i, '');
      state._thinkInner.innerHTML = markdownModule.mdToHtml(t);
    }
  }
  // 2) Reply → the SHARED incremental renderer into a dedicated `.live-reply-content` child (the same
  //    container class the sender's post-thinking reply path mounts), so the gate sees both windows
  //    mount the streaming container and stream through createStreamRenderer.
  const replySrcRaw = stripToolBlocks(replyText || '');
  if (!replySrcRaw.trim()) { uiModule.scrollHistory(); return; }
  // #828: classify the OBSERVER's wrap the SAME way the sender's `_renderStream` does, so a
  // producer/OOC turn picks up `.msg-ooc`/`.msg-ooc-producer` in BOTH windows the instant it
  // streams, not only the sender's — and feed the marker-stripped text through so `render`
  // (processWithThinking) doesn't ALSO wrap it in the inner `.ooc-producer-aside` div.
  const _liveOoc = chatRenderer.applyOocClass(wrap, replySrcRaw.trim(), 'assistant');
  const replySrc = _liveOoc.text;
  let replyEl = state._replyEl;
  if (!replyEl || !replyEl.isConnected || state._replyRendererOoc !== _liveOoc.ooc) {
    if (replyEl && replyEl.isConnected) replyEl.remove();
    replyEl = document.createElement('div');
    replyEl.className = 'live-reply-content';
    contentDiv.appendChild(replyEl);
    state._replyEl = replyEl;
    state._replyRendererOoc = _liveOoc.ooc;
    state._replyRenderer = createStreamRenderer(replyEl, { render, hljs: window.hljs, needsFullRender: markdownModule.createRestatementWatch() });
    // ORW-156: a NEW reply container (first delta, or the OOC wrap flipped and the old one was just removed) paints synchronously, as the
    // sender's re-created renderer does, so the mirror never shows an empty reply for a frame.
    state._replyPainted = false;
  }
  // ORW-156: the first reply paint is synchronous; later deltas are coalesced to one per frame through the SAME coalescer the sender uses.
  state._pendingReplySrc = replySrc;
  if (!state._replyPainted || document.hidden) {
    state._replyPainted = true;
    if (state._replyCo) state._replyCo.cancel();
    state._replyRenderer.update(replySrc);
    uiModule.scrollHistory();
    return;
  }
  if (!state._replyCo) {
    state._replyCo = _makeFrameCoalescer(() => {
      if (state._replyRenderer && state._replyEl && state._replyEl.isConnected) {
        state._replyRenderer.update(state._pendingReplySrc);
        uiModule.scrollHistory();
      }
    });
  }
  state._replyCo.soon();
}
