import { describe, expect, it } from 'vitest';
import { FrameBatcher, type Scheduler } from '../src/stream/frameBatcher';
import { StreamController, type StreamSink } from '../src/stream/controller';

function manualScheduler() {
  let cb: (() => void) | null = null;
  const sched: Scheduler = {
    request(f) {
      cb = f;
      return 1;
    },
    cancel() {
      cb = null;
    },
  };
  return { sched, frame: () => { const f = cb; cb = null; f?.(); }, pending: () => cb !== null };
}

function fakeSink() {
  const calls = {
    append: [] as Array<[string, string]>,
    replace: [] as string[],
    commit: [] as Array<{ id: string | null; moment: string | null }>,
    adopt: [] as string[],
    pending: [] as unknown[],
    working: [] as Array<string | null>,
    phase: [] as string[],
    beats: 0,
    notice: [] as Array<string | null>,
  };
  const sink: StreamSink = {
    appendStream: (r, t) => calls.append.push([r, t]),
    replaceStreamReply: (t) => calls.replace.push(t),
    setWorking: (l) => calls.working.push(l),
    setStreamPhase: (p) => calls.phase.push(p),
    beat: () => void calls.beats++,
    adoptUserMessage: (c) => calls.adopt.push(c),
    commitStream: (s) => calls.commit.push(s),
    setPending: (p) => calls.pending.push(p),
    setNotice: (n) => calls.notice.push(n),
  };
  return { sink, calls };
}

describe('FrameBatcher', () => {
  it('writes once per frame no matter how many deltas arrive', () => {
    const m = manualScheduler();
    const out: Array<[string, string]> = [];
    const b = new FrameBatcher((f) => out.push([f.reply, f.reasoning]), m.sched);
    for (let i = 0; i < 100; i++) b.add('x', false);
    b.add('think', true);
    expect(out).toHaveLength(0);
    m.frame();
    expect(out).toEqual([['x'.repeat(100), 'think']]);
    m.frame();
    expect(out).toHaveLength(1);
  });

  it('flush pushes the partial frame immediately', () => {
    const m = manualScheduler();
    const out: string[] = [];
    const b = new FrameBatcher((f) => out.push(f.reply), m.sched);
    b.add('abc', false);
    b.flush();
    expect(out).toEqual(['abc']);
    expect(m.pending()).toBe(false);
  });
});

describe('StreamController', () => {
  it('renders only non-thinking deltas into the reply; reasoning stays on its own channel', () => {
    const m = manualScheduler();
    const { sink, calls } = fakeSink();
    const c = new StreamController(sink, m.sched);
    c.handle({ delta: 'secret plan', thinking: true });
    c.handle({ delta: 'Hello ' });
    c.handle({ delta: 'world' });
    m.frame();
    expect(calls.append).toEqual([['Hello world', 'secret plan']]);
  });

  it('hold ON (the default): keepalives keep the wait alive, then ONE whole delta, saved, done', () => {
    const m = manualScheduler();
    const { sink, calls } = fakeSink();
    const c = new StreamController(sink, m.sched);
    c.handle({ type: 'user_message', id: 'u1', seq: 4, clientMsgId: 'c-1' });
    c.handle({ type: 'keepalive' });
    c.handle({ type: 'tool_start', name: 'getGameState' });
    c.handle({ type: 'keepalive' });
    c.handle({ delta: 'The kitchen goes quiet. Marcus looks up.' });
    c.handle({ type: 'metrics' });
    c.handle({ type: 'message_saved', id: 'a1', moment: 'Week 1 · Premiere' });
    c.handle({ done: true, runId: 'r1' });
    expect(calls.adopt).toEqual(['c-1']);
    expect(calls.phase).toEqual(['checking']);
    expect(calls.beats).toBeGreaterThanOrEqual(2);
    expect(calls.working).toEqual(['The house is moving']);
    expect(calls.append).toEqual([['The kitchen goes quiet. Marcus looks up.', '']]);
    expect(calls.commit).toEqual([{ id: 'a1', moment: 'Week 1 · Premiere' }]);
    expect(c.outcome).toMatchObject({ sawDone: true, sawSaved: true, sawReply: true, failed: false, clientMsgId: 'c-1' });
  });

  it('uses the optional B1 hold events when present', () => {
    const { sink, calls } = fakeSink();
    const c = new StreamController(sink, manualScheduler().sched);
    c.handle({ type: 'held' });
    c.handle({ type: 'held_end', redo: 1 });
    expect(calls.phase).toEqual(['checking', 'rewriting']);
  });

  it('hold OFF: streamed pieces, then realign_body replaces the body with the server correction', () => {
    const m = manualScheduler();
    const { sink, calls } = fakeSink();
    const c = new StreamController(sink, m.sched);
    c.handle({ delta: 'Draft one' });
    c.handle({ type: 'realign_body', text: 'Checked text' });
    expect(calls.append).toEqual([['Draft one', '']]);
    expect(calls.replace).toEqual(['Checked text']);
  });

  it('a hold that ends with no reply is visible in the outcome (the bubble becomes a Retry)', () => {
    const { sink } = fakeSink();
    const c = new StreamController(sink, manualScheduler().sched);
    c.handle({ type: 'keepalive' });
    c.handle({ done: true });
    expect(c.outcome).toMatchObject({ sawDone: true, sawReply: false, failed: false });
  });

  it('an error event marks the turn failed with the server text', () => {
    const { sink } = fakeSink();
    const c = new StreamController(sink, manualScheduler().sched);
    c.handle({ event: 'error', error: 'The narrator could not answer.' });
    expect(c.outcome).toMatchObject({ failed: true, error: 'The narrator could not answer.' });
  });

  it('narrator_paused shows the pause line and is not a failure', () => {
    const { sink, calls } = fakeSink();
    const c = new StreamController(sink, manualScheduler().sched);
    c.handle({ type: 'narrator_paused', reason: 'budget', message: 'The house is resting.' });
    c.handle({ done: true });
    expect(calls.notice).toEqual(['The house is resting.']);
    expect(c.outcome).toMatchObject({ paused: true, failed: false });
  });

  it('finish is idempotent (a double done never commits twice) and ignores frames after it', () => {
    const { sink, calls } = fakeSink();
    const c = new StreamController(sink, manualScheduler().sched);
    c.handle({ done: true });
    c.handle({ done: true });
    c.handle({ delta: 'late' });
    expect(calls.commit).toHaveLength(1);
    expect(calls.append).toHaveLength(0);
  });

  it('surfaces a pending decision pushed by the stream', () => {
    const { sink, calls } = fakeSink();
    const c = new StreamController(sink, manualScheduler().sched);
    c.handle({ type: 'orwell_pending', pending: { kind: 'nominations', options: [] } });
    expect(calls.pending).toEqual([{ kind: 'nominations', options: [] }]);
  });
});
