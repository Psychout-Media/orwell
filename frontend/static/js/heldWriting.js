// static/js/heldWriting.js
//
// ORW-1306 (PR 2): the "writing" place-holder of a held game reply (Kevin, 2026-12-01: hold until checked; the player sees a "writing" indicator and the
// checked reply is delivered whole).
//
// During a game turn the server holds the reply until it is checked and sends `held` when the first prose is taken into the hold, then `held_end` and ONE
// delta with the whole reply (frontend/src/agent_loop.py _HeldReply). Between the two the reply bubble shows this place-holder instead of the generic spinner.
// chatWsSplice.js drives it from the socket frames, in the sending window and in every other window alike (the same consumer renders both, ADR 0015).
//
// It is chrome only: it lives in its own element beside the reply container and never writes or reads the reply or reasoning text. The phrase is set once,
// just after the element is placed, so a screen reader hears it once (role=status, polite); the dots are decoration (aria-hidden) and only move when the
// player allows motion (the CSS animates them inside prefers-reduced-motion: no-preference). Dependency-free, so a bare import is inert.

const ATTR = 'data-held-writing';

/** Show the place-holder in a reply holder (idempotent: one per holder). Returns its element, or null when there is nowhere to put it. */
export function mountHeldWriting(holder, text) {
  if (!holder || !text || typeof document === 'undefined') return null;
  const host = (holder.querySelector && holder.querySelector('.body')) || holder;
  const existing = host.querySelector('[' + ATTR + ']');
  if (existing) return existing;
  const el = document.createElement('div');
  el.className = 'ow-held-writing';
  el.setAttribute(ATTR, '1');
  el.setAttribute('role', 'status');
  el.setAttribute('aria-live', 'polite');
  el.setAttribute('aria-atomic', 'true');
  const label = document.createElement('span');
  label.className = 'ow-held-writing-text';
  const dots = document.createElement('span');
  dots.className = 'ow-held-writing-dots';
  dots.setAttribute('aria-hidden', 'true');
  for (let i = 0; i < 3; i++) { const dot = document.createElement('span'); dot.textContent = '.'; dots.appendChild(dot); }
  el.appendChild(label);
  el.appendChild(dots);
  host.appendChild(el);
  // the live region exists before its words, so assistive tech announces the phrase (once) rather than missing a region born with its text
  setTimeout(() => { if (el.isConnected) label.textContent = text; }, 0);
  return el;
}

/** Remove every place-holder under `root` (a holder, or the whole transcript). Safe to call any number of times. */
export function clearHeldWriting(root) {
  if (!root || !root.querySelectorAll) return;
  try { root.querySelectorAll('[' + ATTR + ']').forEach((el) => el.remove()); } catch (_) { /* best-effort DOM cleanup */ }
}
