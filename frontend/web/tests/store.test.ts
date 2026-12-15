import { beforeEach, describe, expect, it } from 'vitest';
import { initialState, useStore } from '../src/store/gameStore';
import { isSkippableUserPrompt, mergeDelta, mergeHistory, rowsFromHistory } from '../src/store/merge';
import { loadOutbox, pendingFor, releaseSend, trackSend, type KV } from '../src/store/outbox';
import { buildPayload } from '../src/components/DecisionCard';
import { statusView } from '../src/components/format';
import type { ChatRow } from '../src/store/types';

function memKv(): KV {
  const m = new Map<string, string>();
  return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, v) };
}

beforeEach(() => useStore.setState({ ...initialState }));

describe('history rows', () => {
  it('orders by seq, drops housekeeping prompts, empty replies and non-chat roles', () => {
    const rows = rowsFromHistory([
      { role: 'assistant', content: 'Second', metadata: { _db_id: 'b', _seq: 1 } },
      { role: 'user', content: 'First', metadata: { _db_id: 'a', _seq: 0, client_msg_id: 'c-1' } },
      { role: 'user', content: 'Continue where you left off', metadata: { _seq: 2 } },
      { role: 'assistant', content: '   ', metadata: { _seq: 3 } },
      { role: 'tool', content: 'x', metadata: { _seq: 4 } },
    ]);
    expect(rows.map((r) => r.text)).toEqual(['First', 'Second']);
    expect(rows[0]?.clientMsgId).toBe('c-1');
  });

  it('keeps the raw reply; the renderer scrubs the whole reply before splitting it into blocks', () => {
    const [row] = rowsFromHistory([{ role: 'assistant', content: '<think>plan</think>Hello', metadata: { _seq: 0, thinking: 'channel reasoning' } }]);
    expect(row?.text).toBe('<think>plan</think>Hello');
    expect(row?.reasoning).toBe('channel reasoning');
  });

  it('recognises housekeeping prompts', () => {
    expect(isSkippableUserPrompt('(Production cue: x)')).toBe(true);
    expect(isSkippableUserPrompt('I wave.')).toBe(false);
  });
});

describe('mergeHistory (no lost or doubled messages)', () => {
  const sending = { key: 'c-9', id: null, seq: null, role: 'user' as const, text: 'hi', reasoning: '', clientMsgId: 'c-9', moment: null, state: 'sending' as const };

  it('keeps a still-unsent local row after the server rows', () => {
    const server = rowsFromHistory([{ role: 'user', content: 'old', metadata: { _db_id: 'a', _seq: 0 } }]);
    expect(mergeHistory([sending], server).map((r) => r.text)).toEqual(['old', 'hi']);
  });

  it('does not double a local row once the server row carries its clientMsgId', () => {
    const server = rowsFromHistory([{ role: 'user', content: 'hi', metadata: { _db_id: 'a', _seq: 0, client_msg_id: 'c-9' } }]);
    const merged = mergeHistory([sending], server);
    expect(merged).toHaveLength(1);
    expect(merged[0]?.id).toBe('a');
  });
});

describe('mergeDelta (a line read before the server stamped its id is never doubled)', () => {
  const held = (over: Partial<ChatRow>): ChatRow => ({ key: 'k', id: null, seq: null, role: 'user', text: 'hi', reasoning: '', clientMsgId: null, moment: null, state: 'sent', ...over });

  it('replaces a sent user row that has no id once the server row with the same clientMsgId arrives with its id', () => {
    // The server appended the line and a history read caught it before the id and seq were stamped: the row is held `sent`, id-less.
    const mine = held({ key: 'c-9', clientMsgId: 'c-9' });
    const old = held({ key: 'a', id: 'a', seq: 0, text: 'old' });
    // The next read carries the same line with its id (the history route ignores `after_seq` for the game build, so it is the whole transcript).
    const fresh = rowsFromHistory([
      { role: 'user', content: 'old', metadata: { _db_id: 'a', _seq: 0 } },
      { role: 'user', content: 'hi', metadata: { _db_id: 'b', _seq: 1, client_msg_id: 'c-9' } },
    ]);
    const merged = mergeDelta([old, mine], fresh);
    expect(merged.map((r) => r.text)).toEqual(['old', 'hi']);
    expect(merged.filter((r) => r.clientMsgId === 'c-9')).toHaveLength(1);
    expect(merged[1]?.id).toBe('b');
  });

  it('still keeps a line the server does not have yet, last', () => {
    const waiting = held({ key: 'c-8', clientMsgId: 'c-8', state: 'sending' });
    const fresh = rowsFromHistory([{ role: 'assistant', content: 'reply', metadata: { _db_id: 'r', _seq: 2 } }]);
    expect(mergeDelta([waiting], fresh).map((r) => r.text)).toEqual(['reply', 'hi']);
  });
});

describe('store actions', () => {
  it('adoptUserMessage marks the optimistic row sent and re-keys it', () => {
    const s = useStore.getState();
    s.addLocalRow({ key: 'c-1', id: null, seq: null, role: 'user', text: 'hi', reasoning: '', clientMsgId: 'c-1', moment: null, state: 'sending' });
    s.addLocalRow({ key: 'c-1', id: null, seq: null, role: 'user', text: 'hi', reasoning: '', clientMsgId: 'c-1', moment: null, state: 'sending' });
    expect(useStore.getState().rows).toHaveLength(1);
    s.adoptUserMessage('c-1', 'srv-1', 4);
    const r = useStore.getState().rows[0];
    expect(r).toMatchObject({ id: 'srv-1', seq: 4, key: 'srv-1', state: 'sent' });
  });

  it('streams reply and reasoning separately and commits only the public text to a row', () => {
    const s = useStore.getState();
    s.beginStream(null, 'c-1');
    s.appendStream('Hello ', 'private ');
    s.appendStream('world', 'thoughts');
    expect(useStore.getState().stream).toMatchObject({ reply: 'Hello world', reasoning: 'private thoughts' });
    s.commitStream({ id: 'a1', moment: null });
    const st = useStore.getState();
    expect(st.stream).toBeNull();
    expect(st.rows[0]?.text).toBe('Hello world');
    expect(st.rows[0]?.reasoning).toBe('private thoughts');
  });

  it('never commits an empty bubble', () => {
    const s = useStore.getState();
    s.beginStream(null, null);
    s.commitStream({ id: 'a1', moment: null });
    expect(useStore.getState().rows).toHaveLength(0);
  });
});

describe('outbox', () => {
  it('survives a reload, drains only into its own session, and releases on delivery', () => {
    const kv = memKv();
    trackSend({ clientMsgId: 'c-1', sessionId: 'S1', text: 'a', ts: 1 }, kv);
    trackSend({ clientMsgId: 'c-2', sessionId: 'S2', text: 'b', ts: 2 }, kv);
    trackSend({ clientMsgId: 'c-1', sessionId: 'S1', text: 'a', ts: 1 }, kv); // idempotent
    expect(loadOutbox(kv)).toHaveLength(2);
    expect(pendingFor('S1', new Set(), kv).map((i) => i.clientMsgId)).toEqual(['c-1']);
    // the server now has c-1: it is released, c-2 (another session) is untouched
    expect(pendingFor('S1', new Set(['c-1']), kv)).toEqual([]);
    expect(loadOutbox(kv).map((i) => i.clientMsgId)).toEqual(['c-2']);
    releaseSend('c-2', kv);
    expect(loadOutbox(kv)).toEqual([]);
  });
});

describe('decision payloads match the classic client', () => {
  it('nominations need exactly two', () => {
    const p = { kind: 'nominations' };
    expect(buildPayload(p, { sel: ['a'], text: '' })).toBeNull();
    expect(buildPayload(p, { sel: ['a', 'b'], text: '' })).toEqual({ kind: 'nominations', choice: ['a', 'b'] });
  });
  it('veto: use with a save, or decline', () => {
    const p = { kind: 'veto-decision' };
    expect(buildPayload(p, { sel: ['npc:3'], text: '' })).toEqual({ kind: 'veto-decision', use: true, save: 'npc:3' });
    expect(buildPayload(p, { sel: ['__dont__'], text: '' })).toEqual({ kind: 'veto-decision', use: false });
  });
  it('eviction vote rides `vote`; comp intent rides `intent`; goodbye carries tone and words', () => {
    expect(buildPayload({ kind: 'eviction-vote' }, { sel: ['npc:2'], text: '' })).toEqual({ kind: 'eviction-vote', vote: 'npc:2' });
    expect(buildPayload({ kind: 'comp-intent' }, { sel: ['compete'], text: '' })).toEqual({ kind: 'comp-intent', intent: 'compete' });
    expect(buildPayload({ kind: 'goodbye-message' }, { sel: ['warm'], text: 'bye' })).toEqual({ kind: 'goodbye-message', vote: 'warm', statement: 'bye' });
  });
});

describe('status bar view', () => {
  it('shows week, day, time of day and phase when present', () => {
    expect(statusView({ started: true, week: 2, dayNumber: 9, timeOfDay: 'late-night', phase: 'eviction-night' })).toEqual({ week: 'Week 2', day: 'Day 9', timeOfDay: 'Late Night', phase: 'Eviction Night' });
  });
  it('is empty before a game starts', () => {
    expect(statusView({ started: false })).toEqual({ day: null, timeOfDay: null, phase: null, week: null });
  });
});

describe('every engine decision kind has a /play surface', () => {
  it('each kind in DECISION_KINDS is a card, a Continue step, or answered in conversation', async () => {
    const { readFileSync } = await import('node:fs');
    const { resolve } = await import('node:path');
    const { KIND_SURFACE } = await import('../src/components/DecisionCard');
    const py = readFileSync(resolve(process.cwd(), '../src/orwell_engine.py'), 'utf8');
    const block = py.slice(py.indexOf('DECISION_KINDS: frozenset = frozenset({'), py.indexOf('})', py.indexOf('DECISION_KINDS: frozenset')));
    const kinds = [...block.replace(/#.*$/gm, '').matchAll(/"([a-z-]+)"/g)].map((m) => m[1] as string);
    expect(kinds.length).toBeGreaterThan(20);
    expect(kinds.filter((k) => !(k in KIND_SURFACE))).toEqual([]);
    expect(Object.keys(KIND_SURFACE).filter((k) => !kinds.includes(k))).toEqual([]);
  });
  it('every card kind builds a payload once picked (no card the player cannot confirm)', async () => {
    const { KIND_SURFACE, buildPayload } = await import('../src/components/DecisionCard');
    for (const [kind, surface] of Object.entries(KIND_SURFACE)) {
      if (surface !== 'card') continue;
      const sel = kind === 'nominations' ? ['a', 'b'] : kind === 'veto-decision' ? ['__dont__'] : kind === 'secret-veto' ? ['__hold__'] : ['a'];
      expect(buildPayload({ kind }, { sel, text: 'x' }), kind).not.toBeNull();
    }
  });
});

describe('decision errors are told in the player\'s words', () => {
  it('maps the server codes', async () => {
    const { decisionError } = await import('../src/components/DecisionCard');
    const { WsRequestError } = await import('../src/ws/socket');
    expect(decisionError(new WsRequestError('stale-beat'))).toMatch(/board moved/);
    expect(decisionError(new WsRequestError('unknown-kind'))).toMatch(/isn't legal/);
    expect(decisionError({ timedOut: true })).toMatch(/too long/);
    expect(decisionError(new WsRequestError('ws-closed'))).toMatch(/Connection problem/);
  });
});
