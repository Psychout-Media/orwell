import { useState } from 'react';
import { decisionKey, type DecisionPayload } from '../api/game';
import type { Pending, PendingOption } from '../api/types';
import { sendDecision, sendHiddenCue } from '../store/chat';
import { onEdge } from '../store/edges';
import { useStore } from '../store/gameStore';
import { WsRequestError } from '../ws/socket';
import styles from './DecisionCard.module.css';

/** N-12: a server that never answers must not wedge Confirm. Retrying is safe (stable idempotency key). */
export const DECISION_TIMEOUT_MS = 30_000;

/**
 * How each engine pending kind (DECISION_KINDS, frontend/src/orwell_engine.py) is answered on /play.
 * `card`: the decision card below. `continue`: the ceremony watch step (Continue -> POST /ceremony-continue).
 * `chat`: an open state the player answers in conversation; never a card (ORW-596, ORW-743, classic does the same).
 */
export const KIND_SURFACE: Record<string, 'card' | 'continue' | 'chat'> = {
  nominations: 'card',
  'veto-decision': 'card',
  'comp-intent': 'card',
  'comp-round': 'card',
  'houseguests-choice': 'card',
  replacement: 'card',
  'eviction-vote': 'card',
  'tie-break': 'card',
  'final-eviction': 'card',
  'goodbye-message': 'card',
  'finale-statement': 'card',
  'finale-answer': 'card',
  'juror-question': 'card',
  'juror-vote': 'card',
  'exit-interview': 'card',
  'spectator-choice': 'card',
  'finale-interview': 'card',
  'self-evict': 'card',
  'secret-veto': 'card',
  'deal-offer': 'card',
  'meeting-answer': 'chat',
  'say-it-first': 'chat',
  'ceremony-step': 'continue',
};

// ORW-919: hidden production cues (no player bubble). The server arms each one and recognises it by this text.
export const DECISION_BEAT_CUE =
  "(Production cue \u2014 the player locked in their decision on the card. Voice what the game's facts now show, short; never speak for the player and add no outcome the facts do not show.)";
export const VOTE_BEAT_CUE =
  "(Production cue \u2014 the player pressed Continue through the eviction vote. Voice the beat the game's facts hand you, short, with no ballot content.)";
export const DRAW_BEAT_CUE =
  "(Production cue \u2014 the player pressed Continue through the veto draw. Voice the beat the game's facts hand you, short, and name no veto winner and no result.)";
export const CEREMONY_RESULT_BEAT_CUE =
  "(Production cue \u2014 the player pressed Continue through a ceremony result. Voice the beat the game's facts hand you, short: the result exactly as the game states it, with any count it gives.)";

// Mirrors buildPayload / SINGLE_PICK_FIELD in frontend/static/js/orwellDecision.js.
const SINGLE_PICK_FIELD: Record<string, 'vote' | 'replacement'> = {
  'houseguests-choice': 'vote',
  'eviction-vote': 'vote',
  'tie-break': 'vote',
  'final-eviction': 'vote',
  'juror-vote': 'vote',
  'goodbye-message': 'vote',
  'exit-interview': 'vote',
  'spectator-choice': 'vote',
  'finale-interview': 'vote',
  'deal-offer': 'vote',
  replacement: 'replacement',
};
const COMP_INTENTS = ['compete', 'throw', 'play-safe'];
const WITH_TEXT = new Set(['goodbye-message', 'exit-interview', 'finale-interview', 'finale-statement', 'juror-question']);
const TEXT_ONLY = new Set(['finale-statement', 'juror-question']);
const HIGH_STAKES = new Set(['eviction-vote', 'final-eviction', 'juror-vote', 'nominations', 'replacement', 'tie-break', 'veto-decision', 'self-evict']);

export interface Selection {
  sel: string[];
  text: string;
}

export function pickCount(p: Pending): number {
  return p.kind === 'nominations' ? 2 : typeof p.pick === 'number' ? Math.max(1, p.pick) : 1;
}

export function optionsFor(p: Pending): Array<{ value: string; label: string }> {
  const k = p.kind;
  if (k === 'comp-intent' || k === 'comp-round') return COMP_INTENTS.map((i) => ({ value: i, label: i }));
  if (k === 'finale-answer') return (p.appeals ?? []).map((a) => ({ value: String(a), label: String(a) }));
  if (k === 'spectator-choice') {
    const labels: Record<string, string> = { skip: 'Skip ahead to the finale', watch: 'Keep watching (a condensed season)' };
    return (p.options ?? []).map((o) => ({ value: o.id, label: labels[o.id] ?? o.name ?? o.id }));
  }
  if (k === 'veto-decision') return [{ value: '__dont__', label: "Don't use the veto" }, ...(p.options ?? []).map((o: PendingOption) => ({ value: o.id, label: 'Save ' + (o.name ?? o.id) }))];
  if (k === 'secret-veto') return [{ value: '__play__', label: 'Play the secret veto' }, { value: '__hold__', label: 'Hold it' }];
  return (p.options ?? []).map((o) => ({ value: o.id, label: o.name ?? o.id }));
}

/** The wire payload for the current selection, or null while the selection is incomplete. */
export function buildPayload(p: Pending, s: Selection): DecisionPayload | null {
  const kind = p.kind;
  const { sel, text } = s;
  if (kind === 'nominations') return sel.length === 2 ? { kind, choice: sel } : null;
  if (TEXT_ONLY.has(kind)) return { kind, statement: text };
  if (kind === 'goodbye-message' || kind === 'exit-interview' || kind === 'finale-interview') return sel.length === 1 && sel[0] ? { kind, vote: sel[0], statement: text } : null;
  if (kind === 'finale-answer') return sel.length === 1 && sel[0] ? { kind, appeal: sel[0] } : null;
  if (kind === 'comp-intent' || kind === 'comp-round') return sel.length === 1 && sel[0] ? { kind, intent: sel[0] } : null;
  if (kind === 'self-evict') return { kind, confirmed: true };
  if (kind === 'veto-decision') {
    if (sel[0] === '__dont__') return { kind, use: false };
    return sel.length === 1 && sel[0] ? { kind, use: true, save: sel[0] } : null;
  }
  if (kind === 'secret-veto') return sel[0] === '__play__' ? { kind, use: true } : sel[0] === '__hold__' ? { kind, use: false } : null;
  const field = SINGLE_PICK_FIELD[kind];
  if (field && sel.length === 1 && sel[0]) return { kind, [field]: sel[0] };
  return null;
}

/** Context the player must see before a binding choice: who, what offer, which round, what the jurors said. */
export function ContextBlock({ p }: { p: Pending }) {
  const rows: string[] = [];
  if (p.kind === 'juror-question' && p.finalist?.name) rows.push(`Asking: ${p.finalist.name}`);
  if (p.kind === 'goodbye-message' && p.evictee?.name) rows.push(`Saying goodbye: ${p.evictee.name}`);
  if (p.kind === 'comp-round' && typeof p.round === 'number' && p.round > 0) rows.push(`Round ${p.round}`);
  if (p.kind === 'deal-offer' && p.offer) {
    rows.push(`Offer from ${p.offer.from?.name ?? 'a houseguest'}${p.offer.kind ? ` (${p.offer.kind})` : ''}`);
    if (p.offer.terms) rows.push(p.offer.terms);
  }
  if (p.kind === 'juror-vote' && p.jurorBrief?.length) {
    rows.push('What the jurors told you:');
    p.jurorBrief.forEach((b) => rows.push(`${b.finalist?.name ?? ''} — ${(b.heard ?? []).join('; ')}`));
  }
  if (!rows.length) return null;
  return (
    <div className={styles.context} data-testid="decision-context" tabIndex={0} role="region" aria-label="decision details">
      {rows.map((r, i) => (
        <div key={i}>{r}</div>
      ))}
    </div>
  );
}

function title(p: Pending): string {
  const names: Record<string, string> = {
    nominations: 'Nominate two houseguests',
    'veto-decision': 'Use the veto?',
    'secret-veto': 'Secret veto',
    'eviction-vote': 'Cast your eviction vote',
    'comp-intent': 'Competition: set your approach',
    'comp-round': 'Competition round',
    'goodbye-message': 'Say your goodbye',
    'self-evict': 'Leave the game',
    'juror-vote': 'Cast your jury vote',
  };
  return names[p.kind] ?? p.kind.replace(/-/g, ' ').replace(/^\w/, (c) => c.toUpperCase());
}

export function DecisionCard() {
  const pending = useStore((s) => s.pending);
  const [dismissedKey, setDismissedKey] = useState<string | null>(null);
  if (!pending || !pending.kind) return null;
  const surface = KIND_SURFACE[pending.kind] ?? 'card';
  if (surface === 'chat') return null;
  const key = decisionKey(pending) + '|' + (pending.ceremony?.step ?? '');
  if (dismissedKey === key) return null;
  // `key` remounts the form whenever the engine's pending changes, so a stale selection never survives.
  if (surface === 'continue') return <CeremonyStep key={key} pending={pending} />;
  return <Card key={key} pending={pending} onDismiss={() => setDismissedKey(key)} />;
}

function withTimeout<T>(p: Promise<T>, ms: number): Promise<T> {
  return Promise.race([p, new Promise<never>((_, reject) => setTimeout(() => reject(Object.assign(new Error('timeout'), { timedOut: true })), ms))]);
}

function ceremonyTitle(kind: string | undefined): string {
  const t: Record<string, string> = { nominations: 'Nomination ceremony', veto: 'Veto ceremony', 'veto-draw': 'Veto draw', eviction: 'Eviction', 'eviction-vote': 'Eviction vote' };
  return (kind && t[kind]) || 'Ceremony';
}

/** ORW-281 4b: a staged-ceremony WATCH step. Not a decision: one line and a Continue that moves the ceremony one step. */
function CeremonyStep({ pending }: { pending: Pending }) {
  const [state, setState] = useState<'idle' | 'sending' | 'error'>('idle');
  const setPending = useStore((s) => s.setPending);
  const cer = pending.ceremony ?? {};
  const stepOf = cer.step && cer.of ? ` · ${cer.step} of ${cer.of}` : '';
  const press = async () => {
    setState('sending');
    try {
      const r = await withTimeout(fetch('/api/orwell/ceremony-continue', { method: 'POST', credentials: 'same-origin' }), DECISION_TIMEOUT_MS);
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const res = (await r.json().catch(() => ({}))) as Record<string, unknown> & { pending?: Pending | null };
      setPending(res.pending && res.pending.kind ? res.pending : null);
      onEdge();
      const ev = res.eviction as { voteBeat?: { sealed?: boolean } } | undefined;
      if (res.voteBeatCue === true && ev?.voteBeat?.sealed) sendHiddenCue(VOTE_BEAT_CUE);
      else if (res.drawBeatCue === true && res.vetoDrawBeat) sendHiddenCue(DRAW_BEAT_CUE);
      else if (res.ceremonyResultBeatCue === true) sendHiddenCue(CEREMONY_RESULT_BEAT_CUE);
    } catch {
      setState('error');
    }
  };
  return (
    <section className={styles.card} data-testid="ceremony-step" data-surface="ceremony-step" data-kind="ceremony-step" aria-label={ceremonyTitle(cer.kind)}>
      <div className={styles.head}>
        <strong>
          {ceremonyTitle(cer.kind)}
          {stepOf}
        </strong>
      </div>
      {pending.text || pending.prompt ? <p className={styles.prompt}>{pending.text || pending.prompt}</p> : null}
      <div className={styles.row}>
        <span className={styles.note} role="status">
          {state === 'sending' ? 'Moving the ceremony along…' : state === 'error' ? "Continue didn't go through. Your place is kept." : ''}
        </span>
        <button type="button" className={styles.confirm} disabled={state === 'sending'} onClick={() => void press()} data-testid="ceremony-continue">
          {state === 'error' ? 'Continue (try again)' : 'Continue'}
        </button>
      </div>
    </section>
  );
}

function Card({ pending, onDismiss }: { pending: Pending; onDismiss: () => void }) {
  const [sel, setSel] = useState<string[]>([]);
  const [text, setText] = useState('');
  const [state, setState] = useState<'idle' | 'sending' | 'done' | 'error'>('idle');
  const [err, setErr] = useState('');
  const pick = pickCount(pending);
  const opts = optionsFor(pending);
  const payload = buildPayload(pending, { sel, text });
  const risky = HIGH_STAKES.has(pending.kind);
  const single = pick === 1;

  const toggle = (v: string) =>
    setSel((cur) => {
      if (cur.includes(v)) return cur.filter((x) => x !== v);
      if (single) return [v];
      return cur.length >= pick ? cur : [...cur, v];
    });

  const confirm = async () => {
    if (!payload) return;
    setState('sending');
    try {
      // The `decision` up-frame (contract section 3.5): the classic body plus expectedBeatSeq and the idempotency key.
      await withTimeout(sendDecision(payload as unknown as Record<string, unknown>, decisionKey(pending)), DECISION_TIMEOUT_MS);
      setState('done');
      onEdge();
      // ORW-919: the play continues at once. A hidden cue has the narrator voice the locked-in beat; the composer is left alone.
      sendHiddenCue(DECISION_BEAT_CUE);
    } catch (e) {
      setState('error');
      setErr(decisionError(e));
      onEdge();
    }
  };

  if (state === 'done') {
    return (
      <section className={styles.card} data-testid="decision-card" data-surface="decision-card" data-done="true">
        <strong>Locked in.</strong>
      </section>
    );
  }
  return (
    <section className={`${styles.card} ${risky ? styles.risk : ''}`} data-testid="decision-card" data-surface="decision-card" data-kind={pending.kind} aria-label={title(pending)}>
      <div className={styles.head}>
        <strong>{title(pending)}</strong>
        {risky ? <span className={styles.badge}>Binding. No taking it back.</span> : null}
        <button type="button" className={styles.x} onClick={onDismiss} aria-label="Dismiss and decide in conversation instead">
          ×
        </button>
      </div>
      {pending.prompt ? <p className={styles.prompt}>{pending.prompt}</p> : null}
      <ContextBlock p={pending} />
      {pending.stillIn?.length ? <p className={styles.note}>Still in: {pending.stillIn.map((r) => r.name).join(', ')}</p> : null}
      <div className={styles.opts}>
        {opts.map((o) => (
          <button key={o.value} type="button" className={styles.opt} aria-pressed={sel.includes(o.value)} onClick={() => toggle(o.value)}>
            {o.label}
          </button>
        ))}
      </div>
      {WITH_TEXT.has(pending.kind) ? (
        <textarea className={styles.text} rows={3} aria-label="Your words (optional)" placeholder="Your words (optional)…" value={text} onChange={(e) => setText(e.target.value)} />
      ) : null}
      <div className={styles.row}>
        <span className={styles.note}>{single ? 'Pick one, then confirm.' : `Pick ${pick}, then confirm.`}</span>
        <button type="button" className={styles.confirm} disabled={!payload || state === 'sending'} onClick={() => void confirm()} data-testid="decision-confirm">
          {state === 'sending' ? 'Locking in…' : 'Confirm'}
        </button>
      </div>
      {state === 'error' ? <p className={styles.err}>{err}</p> : null}
    </section>
  );
}

/** The player's words for a refused or lost decision (codes from ws_routes `_handle_decision`). */
export function decisionError(e: unknown): string {
  if (e && typeof e === 'object' && 'timedOut' in e) return 'That is taking too long. It may not have reached the house. Tap Confirm to try again (it is safe).';
  const code = e instanceof WsRequestError ? e.code : '';
  if (code === 'stale-beat') return 'The board moved since this card appeared. Refreshing the latest state.';
  if (code === 'unknown-kind' || code === 'no-game' || code === 'engine-error' || code === 'debounced')
    return "That move isn't legal right now. Pick another, or decide in conversation.";
  return "Connection problem. That didn't reach the house. Try again, or decide in conversation.";
}
