// The game socket and the chat flow over it, with the test playing the server (tests/helpers/fakeSocket.ts).
// Covers the M1 invariants: hello/subscribe, heartbeat, backoff and the blocked state, the held reply (ADR 0023)
// with its visible wait, resume without doubles (ADR 0017), the outbox (F1) and update-holding.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { bootstrap, retryMessage, sendDecision, sendHiddenCue, sendMessage, _test as chatTest } from '../src/store/chat';
import { stopEdges } from '../src/store/edges';
import { initialState, useStore } from '../src/store/gameStore';
import { loadOutbox, trackSend } from '../src/store/outbox';
import { GameSocket, WsRequestError, backoffDelay, type SocketListener } from '../src/ws/socket';
import { FakeWS, flush } from './helpers/fakeSocket';

let history: unknown[] = [];

function stubFetch() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      const u = String(url);
      const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
      if (u.startsWith('/api/orwell/game-session')) return json({ sessionId: 'S1' });
      if (u.startsWith('/api/history/')) {
        const m = /after_seq=(\d+)/.exec(u);
        const after = m ? Number(m[1]) : -1;
        return json({ history: history.filter((h) => ((h as { seq: number }).seq ?? 0) > after) });
      }
      if (u.startsWith('/api/orwell/status')) return json({ started: true, beatSeq: 3, week: 1 });
      if (u.startsWith('/api/orwell/whereabouts')) return json({ whereabouts: { room: 'kitchen', present: [] } });
      if (u.startsWith('/api/orwell/state')) return json({ started: true, beatSeq: 3, house: [] });
      if (u.startsWith('/api/orwell/roster')) return json({ roster: [] });
      return json({});
    }),
  );
}

function row(role: string, text: string, seq: number, id: string, cmid?: string) {
  return { role, content: text, id, seq, metadata: { _db_id: id, _seq: seq, client_msg_id: cmid } };
}

async function bootLive(): Promise<FakeWS> {
  await bootstrap({ WebSocketImpl: FakeWS as unknown as typeof WebSocket, url: 'ws://test/api/ws/session' });
  const ws = FakeWS.last();
  ws.open();
  ws.helloAck();
  await flush();
  return ws;
}

beforeEach(() => {
  sessionStorage.clear();
  FakeWS.all = [];
  history = [row('assistant', 'Welcome to the house.', 0, 'a0')];
  chatTest.reset();
  useStore.setState({ ...initialState });
  stubFetch();
});
afterEach(() => {
  chatTest.reset();
  stopEdges();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('the socket', () => {
  it('binds with hello (perTabId + protocol 1), subscribes chat from 0 and the edges, and answers ping with pong', async () => {
    const ws = await bootLive();
    expect(ws.lastOf('hello').d).toEqual({ perTabId: 'S1', protocol: 1 });
    expect(useStore.getState().conn).toBe('live');
    expect(ws.lastOf('subscribe', 'chat').d).toEqual({ fromSeq: 0 });
    expect(ws.sentOf('subscribe', 'state')).toHaveLength(1);
    expect(ws.sentOf('subscribe', 'hud')).toHaveLength(1);
    ws.recv({ t: 'ping' });
    expect(ws.sentOf('pong')).toHaveLength(1);
  });

  it('backs off 0.5 s doubling to 15 s, and says blocked after six opens that never bind (still retrying)', () => {
    expect([0, 1, 2, 3, 4, 5, 6].map((a) => backoffDelay(a, 500, 15_000))).toEqual([500, 1000, 2000, 4000, 8000, 15_000, 15_000]);
    const timers: Array<() => void> = [];
    const states: string[] = [];
    const l: SocketListener = {
      onConn: (s) => states.push(s),
      onHello: () => {},
      onChatAck: () => {},
      onChatEvent: () => {},
      onEdge: () => {},
      onRefused: () => {},
    };
    const s = new GameSocket(l, {
      WebSocketImpl: FakeWS as unknown as typeof WebSocket,
      url: 'ws://x',
      setTimer: (cb) => (timers.push(cb), timers.length),
      clearTimer: () => {},
    });
    s.connect('S1');
    for (let i = 0; i < 6; i++) {
      FakeWS.last().drop();
      timers.shift()?.();
    }
    expect(states).toContain('blocked');
    expect(FakeWS.all.length).toBe(7); // blocked is a state, not an end: it kept trying
  });

  it('a stale-beat decision answered only by the decision-reconciled edge rejects instead of hanging', async () => {
    const ws = await bootLive();
    const p = sendDecision({ kind: 'eviction-vote', vote: 'npc:2' }, 'dec:k');
    const f = ws.lastOf('decision', 'chat');
    expect(f.d).toMatchObject({ kind: 'eviction-vote', vote: 'npc:2', expectedBeatSeq: 3, idempotencyKey: 'dec:k' });
    ws.recv({ t: 'state', ch: 'state', d: { beatSeq: 9, reason: 'decision-reconciled' } });
    await expect(p).rejects.toMatchObject({ code: 'stale-beat' });
    expect(new WsRequestError('x')).toBeInstanceOf(Error);
  });
});

describe('ORW-1585: Confirm pressed before the socket is up', () => {
  it('waits for the socket and then sends the decision, instead of failing', async () => {
    await bootstrap({ WebSocketImpl: FakeWS as unknown as typeof WebSocket, url: 'ws://test/api/ws/session' });
    const ws = FakeWS.last();
    const p = sendDecision({ kind: 'deal-offer', vote: 'accept' }, 'dec:early');
    await flush();
    expect(ws.sentOf('decision', 'chat')).toHaveLength(0);
    ws.open();
    ws.helloAck();
    await vi.waitFor(() => expect(ws.sentOf('decision', 'chat')).toHaveLength(1));
    ws.ack(ws.lastOf('decision', 'chat'), { accepted: true });
    await expect(p).resolves.toMatchObject({ accepted: true });
  });
});

describe('a held game turn (hold ON, the default)', () => {
  it('shows "checking the scene" during keepalives, then the whole reply at once, and settles from history', async () => {
    const ws = await bootLive();
    ws.chatAck({ fromSeq: 0, headSeq: -1, hasRun: false });
    await flush();
    void sendMessage('I walk into the kitchen');
    const turn = ws.lastOf('turn', 'chat');
    const cmid = (turn.d as { clientMsgId: string }).clientMsgId;
    expect(turn.d).toMatchObject({ message: 'I walk into the kitchen', attachments: [], mode: 'agent' });
    expect(loadOutbox().map((i) => i.clientMsgId)).toEqual([cmid]);
    expect(useStore.getState().stream?.phase).toBe('waiting'); // the wait shows from the send, not the first frame
    ws.ack(turn, { accepted: true, beatSeq: 3, runId: 'r1' });
    await flush();
    ws.chatAck({ fromSeq: 0, headSeq: 0, hasRun: true, runId: 'r1', running: true });
    ws.event(0, { type: 'user_message', id: 'u1', seq: 1, clientMsgId: cmid, role: 'user', content: 'I walk into the kitchen' });
    expect(loadOutbox()).toEqual([]); // the server holds the line (F1)
    ws.event(1, { type: 'keepalive' });
    ws.event(2, { type: 'keepalive' });
    expect(useStore.getState().stream).toMatchObject({ phase: 'checking', reply: '' });
    ws.event(3, { delta: 'Marcus looks up from the stove.' });
    ws.event(4, { type: 'message_saved', id: 'a2', moment: 'Week 1' });
    history.push(row('user', 'I walk into the kitchen', 1, 'u1', cmid), row('assistant', 'Marcus looks up from the stove.', 2, 'a2'));
    ws.event(5, { done: true, runId: 'r1' });
    await flush();
    await flush();
    const st = useStore.getState();
    expect(st.stream).toBeNull();
    expect(st.rows.map((r) => [r.role, r.text, r.state])).toEqual([
      ['assistant', 'Welcome to the house.', 'sent'],
      ['user', 'I walk into the kitchen', 'sent'],
      ['assistant', 'Marcus looks up from the stove.', 'sent'],
    ]);
  });

  it('a hold that ends without a reply shows an error with Retry; Retry re-sends the same clientMsgId', async () => {
    const ws = await bootLive();
    ws.chatAck({ fromSeq: 0, headSeq: -1, hasRun: false });
    void sendMessage('Hello?');
    const turn = ws.lastOf('turn', 'chat');
    const cmid = (turn.d as { clientMsgId: string }).clientMsgId;
    ws.ack(turn, { accepted: true, runId: 'r2' });
    await flush();
    ws.chatAck({ fromSeq: 0, headSeq: 0, hasRun: true, runId: 'r2', running: true });
    ws.event(0, { type: 'keepalive' });
    ws.event(1, { done: true, runId: 'r2' });
    await flush();
    const failed = useStore.getState().rows.find((r) => r.clientMsgId === cmid);
    expect(failed?.state).toBe('failed');
    expect(failed?.note).toMatch(/Retry/);
    expect(useStore.getState().stream).toBeNull();
    void retryMessage(cmid);
    const again = ws.lastOf('turn', 'chat');
    expect(again.cid).not.toBe(turn.cid);
    expect((again.d as { clientMsgId: string }).clientMsgId).toBe(cmid);
  });

  it('a dropped socket resumes from the last applied seq, and replayed frames are never doubled', async () => {
    const ws = await bootLive();
    ws.chatAck({ fromSeq: 0, headSeq: 3, hasRun: true, runId: 'r3', running: true });
    ws.event(0, { type: 'keepalive' });
    ws.event(1, { type: 'keepalive' });
    ws.event(2, { delta: 'One reply.' });
    ws.drop();
    await new Promise((r) => setTimeout(r, 600));
    const ws2 = FakeWS.last();
    expect(ws2).not.toBe(ws);
    ws2.open();
    ws2.helloAck();
    await flush();
    expect(ws2.lastOf('subscribe', 'chat').d).toEqual({ fromSeq: 3 });
    ws2.chatAck({ fromSeq: 3, headSeq: 4, hasRun: true, runId: 'r3', running: true });
    ws2.event(2, { delta: 'One reply.' }); // a replay of an applied frame
    ws2.event(3, { type: 'message_saved', id: 'a9' });
    ws2.event(4, { done: true, runId: 'r3' });
    await flush();
    const texts = useStore.getState().rows.filter((r) => r.role === 'assistant').map((r) => r.text);
    expect(texts).toEqual(['Welcome to the house.', 'One reply.']);
  });
});

describe('the outbox over the socket (F1)', () => {
  it('a send while the socket is down is queued on screen and goes out on reconnect with the same clientMsgId', async () => {
    await bootstrap({ WebSocketImpl: FakeWS as unknown as typeof WebSocket, url: 'ws://t' });
    await sendMessage('Are you there?');
    const r = useStore.getState().rows.find((x) => x.role === 'user');
    expect(r?.state).toBe('queued');
    const cmid = r?.clientMsgId;
    const ws = FakeWS.last();
    ws.open();
    ws.helloAck();
    await flush();
    ws.chatAck({ fromSeq: 0, headSeq: -1, hasRun: false });
    await flush();
    const turn = ws.lastOf('turn', 'chat');
    expect((turn.d as { clientMsgId: string }).clientMsgId).toBe(cmid);
  });

  it('a line in the outbox from before a reload shows at once and is re-sent; one the server already has is dropped', async () => {
    trackSend({ clientMsgId: 'c-old', sessionId: 'S1', text: 'stored already', ts: 1 });
    trackSend({ clientMsgId: 'c-new', sessionId: 'S1', text: 'never arrived', ts: 2 });
    history.push(row('user', 'stored already', 1, 'u1', 'c-old'));
    const ws = await bootLive();
    expect(useStore.getState().rows.filter((r) => r.role === 'user').map((r) => r.text)).toEqual(['stored already', 'never arrived']);
    ws.chatAck({ fromSeq: 0, headSeq: -1, hasRun: false });
    await flush();
    expect(ws.sentOf('turn', 'chat').map((f) => (f.d as { clientMsgId: string }).clientMsgId)).toEqual(['c-new']);
  });

  it('update-holding queues the line with the wait in words and re-sends it by itself', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    const ws = await (async () => {
      await bootstrap({ WebSocketImpl: FakeWS as unknown as typeof WebSocket, url: 'ws://t' });
      const w = FakeWS.last();
      w.open();
      w.helloAck();
      await vi.advanceTimersByTimeAsync(0);
      return w;
    })();
    ws.chatAck({ fromSeq: 0, headSeq: -1, hasRun: false });
    await vi.advanceTimersByTimeAsync(0);
    void sendMessage('Hi');
    const turn = ws.lastOf('turn', 'chat');
    ws.error(turn, { code: 'update-holding', retryAfterMs: 4000 });
    await vi.advanceTimersByTimeAsync(0);
    const r = useStore.getState().rows.find((x) => x.role === 'user');
    expect(r?.state).toBe('queued');
    expect(r?.note).toMatch(/updating.*4 s/);
    await vi.advanceTimersByTimeAsync(4000);
    const again = ws.lastOf('turn', 'chat');
    expect(again.cid).not.toBe(turn.cid);
    expect((again.d as { clientMsgId: string }).clientMsgId).toBe((turn.d as { clientMsgId: string }).clientMsgId);
  });

  it('a duplicate+finished ack (the server already answered this line) runs nothing and releases it', async () => {
    const ws = await bootLive();
    ws.chatAck({ fromSeq: 0, headSeq: -1, hasRun: false });
    void sendMessage('Hi');
    const turn = ws.lastOf('turn', 'chat');
    ws.ack(turn, { duplicate: true, finished: true });
    await flush();
    await flush();
    expect(loadOutbox()).toEqual([]);
    expect(useStore.getState().stream).toBeNull();
  });
});

describe('the two-window mirror (ADR 0012)', () => {
  it("another window's turn shows here: its line, the wait, then the reply, with no Retry of someone else's line", async () => {
    const ws = await bootLive();
    ws.chatAck({ fromSeq: 0, headSeq: -1, hasRun: false });
    await flush();
    ws.recv({ t: 'state', ch: 'state', d: { beatSeq: 4, reason: 'run-started' } }); // no runId: not yet registered
    ws.chatAck({ fromSeq: 0, headSeq: 0, hasRun: true, runId: 'peer-1', running: true });
    ws.event(0, { type: 'user_message', id: 'u7', seq: 1, clientMsgId: 'c-peer', role: 'user', content: 'Sent from the other window' });
    ws.event(1, { type: 'keepalive' });
    let st = useStore.getState();
    expect(st.rows.filter((r) => r.role === 'user').map((r) => [r.text, r.state])).toEqual([['Sent from the other window', 'sent']]);
    expect(st.stream?.phase).toBe('checking');
    ws.event(2, { delta: 'The other window gets its answer.' });
    ws.event(3, { type: 'message_saved', id: 'a7' });
    ws.event(4, { done: true, runId: 'peer-1' });
    await flush();
    st = useStore.getState();
    expect(st.rows.map((r) => r.text)).toEqual(['Welcome to the house.', 'Sent from the other window', 'The other window gets its answer.']);
    expect(st.rows.some((r) => r.state === 'failed')).toBe(false);
  });

  it("a production cue from the other window never shows as a line, and its failed run marks nothing here", async () => {
    const ws = await bootLive();
    ws.chatAck({ fromSeq: 0, headSeq: 0, hasRun: true, runId: 'peer-2', running: true });
    ws.event(0, { type: 'user_message', id: 'u8', seq: 1, clientMsgId: 'c-cue', role: 'user', content: '(Production cue — the player locked in their decision on the card.)' });
    ws.event(1, { event: 'error', error: 'boom' });
    ws.event(2, { done: true, runId: 'peer-2' });
    await flush();
    const st = useStore.getState();
    expect(st.rows.filter((r) => r.role === 'user')).toEqual([]);
    expect(st.stream).toBeNull();
  });
});

describe('a hidden production cue (ORW-1652)', () => {
  const cues = (ws: FakeWS) => ws.sentOf('turn', 'chat').filter((f) => String((f.d as { message?: string }).message).startsWith('(Production cue'));

  it('raised while a reply is on its way is held and goes out when the stream ends, never dropped', async () => {
    const ws = await bootLive();
    ws.chatAck({ fromSeq: 0, headSeq: 0, hasRun: true, runId: 'run-1', running: true });
    expect(useStore.getState().stream).not.toBeNull();
    sendHiddenCue('(Production cue: the player locked in their decision.)');
    expect(cues(ws)).toHaveLength(0);
    ws.event(0, { delta: 'The house answers.' });
    ws.event(1, { done: true, runId: 'run-1' });
    await flush();
    await flush();
    expect(cues(ws)).toHaveLength(1);
    expect((cues(ws)[0]?.d as { message: string }).message).toMatch(/locked in their decision/);
  });

  it('raised before the socket is bound goes out once it is', async () => {
    await bootstrap({ WebSocketImpl: FakeWS as unknown as typeof WebSocket, url: 'ws://test/api/ws/session' });
    const ws = FakeWS.last();
    ws.open();
    sendHiddenCue('(Production cue: first)');
    expect(ws.sentOf('turn', 'chat')).toHaveLength(0);
    ws.helloAck();
    await flush();
    expect(cues(ws)).toHaveLength(1);
  });

  it('keeps only the latest cue while held, and drops it when the player speaks first', async () => {
    const ws = await bootLive();
    ws.chatAck({ fromSeq: 0, headSeq: 0, hasRun: true, runId: 'run-1', running: true });
    sendHiddenCue('(Production cue: older)');
    sendHiddenCue('(Production cue: newer)');
    ws.event(0, { done: true, runId: 'run-1' });
    await flush();
    await flush();
    expect(cues(ws).map((f) => (f.d as { message: string }).message)).toEqual(['(Production cue: newer)']);

    ws.ack(cues(ws)[0]!, { duplicate: true, finished: true }); // the first cue is answered: nothing else of ours is in flight
    await flush();
    await flush();
    expect(useStore.getState().stream).toBeNull();

    // A second cue held behind a reply, then the player's own line goes first: the cue is moot.
    ws.chatAck({ fromSeq: 0, headSeq: 0, hasRun: true, runId: 'run-2', running: true });
    sendHiddenCue('(Production cue: moot)');
    void sendMessage('I say something');
    ws.event(0, { done: true, runId: 'run-2' });
    await flush();
    await flush();
    expect(cues(ws)).toHaveLength(1);
  });
});
