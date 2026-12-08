// A scripted stand-in for the browser WebSocket: the test plays the server, frame by frame.
import type { WsFrame } from '../../src/ws/socket';

export class FakeWS {
  static all: FakeWS[] = [];
  static last(): FakeWS {
    const w = FakeWS.all[FakeWS.all.length - 1];
    if (!w) throw new Error('no socket opened');
    return w;
  }
  readyState = 0;
  sent: WsFrame[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: ((ev: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public url: string) {
    FakeWS.all.push(this);
  }
  send(data: string): void {
    this.sent.push(JSON.parse(data) as WsFrame);
  }
  close(): void {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.onclose?.({ code: 1000 });
  }
  // ── the test's side ──
  open(): void {
    this.readyState = 1;
    this.onopen?.();
  }
  recv(f: WsFrame): void {
    this.onmessage?.({ data: JSON.stringify(f) });
  }
  drop(code = 1006): void {
    this.readyState = 3;
    this.onclose?.({ code });
  }
  sentOf(t: string, ch?: string): WsFrame[] {
    return this.sent.filter((f) => f.t === t && (ch === undefined || f.ch === ch));
  }
  lastOf(t: string, ch?: string): WsFrame {
    const all = this.sentOf(t, ch);
    const f = all[all.length - 1];
    if (!f) throw new Error(`no ${t} frame sent`);
    return f;
  }
  /** Answer the pending hello. */
  helloAck(canonicalId = 'S1', beatSeq = 3): void {
    const h = this.lastOf('hello');
    this.recv({ t: 'ack', cid: h.cid, d: { canonicalId, adopted: false, beatSeq, live: true } });
  }
  /** Answer the last chat subscribe. */
  chatAck(d: Record<string, unknown>): void {
    const s = this.lastOf('subscribe', 'chat');
    this.recv({ t: 'ack', ch: 'chat', cid: s.cid, d });
  }
  ack(f: WsFrame, d: Record<string, unknown>): void {
    this.recv({ t: 'ack', ch: f.ch, cid: f.cid, d });
  }
  error(f: WsFrame, d: Record<string, unknown>): void {
    this.recv({ t: 'error', ch: f.ch, cid: f.cid, d });
  }
  event(seq: number, d: Record<string, unknown>): void {
    this.recv({ t: 'event', ch: 'chat', seq, d });
  }
}

export const flush = () => new Promise((r) => setTimeout(r, 0));
