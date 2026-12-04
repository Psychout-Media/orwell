// The game WebSocket (ADR 0017; docs/design/fe-api-contract.md section 3). One socket per tab, bound to the canonical
// game session. This module owns the wire only: handshake, subscribe, request/answer by cid, heartbeat, reconnect.
// It renders nothing and decides no game state; it hands `chat` events, edges and connection changes to its listener.
//
// WebSocket only (ADR 0017 amendment 2026-11-12): there is no SSE or poll fallback. A network that cannot hold the
// socket ends in `blocked`, which the page shows as a persistent message.

export type ConnState = 'idle' | 'connecting' | 'live' | 'reconnecting' | 'blocked';

export interface WsFrame {
  t: string;
  ch?: string;
  cid?: string;
  seq?: number;
  d?: Record<string, unknown>;
}

export interface ChatAck {
  fromSeq: number;
  headSeq: number;
  hasRun: boolean;
  runId?: string;
  running?: boolean;
}

export interface HelloAck {
  canonicalId: string;
  adopted: boolean;
  beatSeq: number | null;
  live: boolean;
  build?: string;
}

export class WsRequestError extends Error {
  constructor(public readonly code: string, public readonly detail: Record<string, unknown> = {}) {
    super(code);
    this.name = 'WsRequestError';
  }
}

export interface SocketListener {
  onConn(state: ConnState): void;
  /** The handshake succeeded (first connect and every reconnect). */
  onHello(ack: HelloAck, reconnect: boolean): void;
  /** The `chat` subscribe was acknowledged: which run this tail belongs to. */
  onChatAck(ack: ChatAck): void;
  onChatEvent(seq: number, d: Record<string, unknown>): void;
  onEdge(ch: 'state' | 'hud', d: Record<string, unknown>): void;
  /** The server closed the handshake (policy 1008): signed out or a foreign origin. */
  onRefused(): void;
}

export interface SocketOptions {
  url?: string;
  /** Injected for tests. */
  WebSocketImpl?: typeof WebSocket;
  baseDelayMs?: number;
  maxDelayMs?: number;
  /** Consecutive opens that never reached a hello ack before the page says the network blocks the socket. */
  blockedAfter?: number;
  helloTimeoutMs?: number;
  ackTimeoutMs?: number;
  setTimer?: (cb: () => void, ms: number) => unknown;
  clearTimer?: (h: unknown) => void;
}

const PROTOCOL = 1;

export function defaultWsUrl(): string {
  const loc = window.location;
  return (loc.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + loc.host + '/api/ws/session';
}

export function backoffDelay(attempt: number, base: number, max: number): number {
  return Math.min(max, base * 2 ** Math.max(0, attempt));
}

interface Pending {
  t: string;
  /** Called in the same task as the ack frame (before any frame after it), unlike a promise continuation. */
  sync?: (d: Record<string, unknown>) => void;
  resolve(d: Record<string, unknown>): void;
  reject(e: WsRequestError): void;
  timer: unknown;
}

export class GameSocket {
  private ws: WebSocket | null = null;
  private state: ConnState = 'idle';
  private cidN = 0;
  private pending = new Map<string, Pending>();
  private perTabId: string | null = null;
  private attempts = 0;
  private everLive = false;
  private failedOpens = 0;
  private reconnectTimer: unknown = null;
  private helloTimer: unknown = null;
  private closedByUs = false;
  private hadHello = false;
  private readonly o: Required<Omit<SocketOptions, 'url' | 'WebSocketImpl'>> & { url: string; WS: typeof WebSocket };

  constructor(private readonly listener: SocketListener, opts: SocketOptions = {}) {
    this.o = {
      url: opts.url ?? defaultWsUrl(),
      WS: opts.WebSocketImpl ?? WebSocket,
      baseDelayMs: opts.baseDelayMs ?? 500,
      maxDelayMs: opts.maxDelayMs ?? 15_000,
      blockedAfter: opts.blockedAfter ?? 6,
      helloTimeoutMs: opts.helloTimeoutMs ?? 8_000,
      ackTimeoutMs: opts.ackTimeoutMs ?? 20_000,
      setTimer: opts.setTimer ?? ((cb, ms) => setTimeout(cb, ms)),
      clearTimer: opts.clearTimer ?? ((h) => clearTimeout(h as ReturnType<typeof setTimeout>)),
    };
  }

  get conn(): ConnState {
    return this.state;
  }

  get isLive(): boolean {
    return this.state === 'live';
  }

  /** Open (or re-point) the socket for this tab's session id. */
  connect(perTabId: string): void {
    this.perTabId = perTabId;
    this.closedByUs = false;
    if (this.ws && (this.ws.readyState === 0 || this.ws.readyState === 1)) {
      if (this.state === 'live') void this.hello(true);
      return;
    }
    this.open();
  }

  close(): void {
    this.closedByUs = true;
    if (this.reconnectTimer) this.o.clearTimer(this.reconnectTimer);
    this.reconnectTimer = null;
    this.rejectAll('ws-closed');
    try {
      this.ws?.close();
    } catch {
      // already closed
    }
    this.ws = null;
    this.setState('idle');
  }

  /** Reconnect now (the tab came back, the network came back). No-op while connected. */
  kick(): void {
    if (this.closedByUs || !this.perTabId) return;
    if (this.ws && (this.ws.readyState === 0 || this.ws.readyState === 1)) return;
    if (this.reconnectTimer) this.o.clearTimer(this.reconnectTimer);
    this.reconnectTimer = null;
    this.open();
  }

  /** The ack is handled synchronously: the run's frames follow it at once, and must find the tail already set up. */
  subscribeChat(fromSeq: number): void {
    void this.request('subscribe', 'chat', { fromSeq }, (d) => this.listener.onChatAck(d as unknown as ChatAck)).catch(() => {
      /* not-bound or a dropped socket: the reconnect subscribes again */
    });
  }

  subscribeEdges(): void {
    for (const ch of ['state', 'hud']) this.sendRaw({ t: 'subscribe', ch, cid: this.nextCid(), d: {} });
  }

  /** Request/answer by cid. Rejects on an `error` frame, a dead socket, or no answer within the ack bound. */
  request(t: string, ch: string | null, d: Record<string, unknown>, sync?: (d: Record<string, unknown>) => void): Promise<Record<string, unknown>> {
    return new Promise((resolve, reject) => {
      if (!this.ws || this.ws.readyState !== 1) {
        reject(new WsRequestError('ws-not-open'));
        return;
      }
      const cid = this.nextCid();
      const timer = this.o.setTimer(() => {
        if (this.pending.delete(cid)) reject(new WsRequestError('ws-ack-timeout'));
      }, t === 'hello' ? this.o.helloTimeoutMs : this.o.ackTimeoutMs);
      this.pending.set(cid, { t, resolve, reject, timer, sync });
      const frame: WsFrame = { t, cid, d };
      if (ch) frame.ch = ch;
      if (!this.sendRaw(frame)) {
        this.pending.delete(cid);
        this.o.clearTimer(timer);
        reject(new WsRequestError('ws-send-failed'));
      }
    });
  }

  // ── internals ──────────────────────────────────────────────────────────────────────────────

  private nextCid(): string {
    this.cidN += 1;
    return 'p' + this.cidN;
  }

  private setState(s: ConnState): void {
    if (this.state === s) return;
    this.state = s;
    this.listener.onConn(s);
  }

  private sendRaw(frame: WsFrame): boolean {
    try {
      if (this.ws && this.ws.readyState === 1) {
        this.ws.send(JSON.stringify(frame));
        return true;
      }
    } catch {
      // fall through
    }
    return false;
  }

  private open(): void {
    this.setState(this.everLive ? 'reconnecting' : 'connecting');
    this.hadHello = false;
    let ws: WebSocket;
    try {
      ws = new this.o.WS(this.o.url);
    } catch {
      this.scheduleReconnect();
      return;
    }
    this.ws = ws;
    ws.onopen = () => {
      if (this.ws !== ws) return;
      void this.hello(this.everLive);
    };
    ws.onmessage = (ev: MessageEvent) => {
      if (this.ws !== ws) return;
      let f: WsFrame;
      try {
        f = JSON.parse(String(ev.data)) as WsFrame;
      } catch {
        return;
      }
      this.onFrame(f);
    };
    ws.onclose = (ev: CloseEvent) => {
      if (this.ws !== ws) return;
      this.ws = null;
      if (this.helloTimer) this.o.clearTimer(this.helloTimer);
      this.rejectAll('ws-closed');
      if (this.closedByUs) return;
      if (!this.hadHello) this.failedOpens += 1;
      // 1008 before any hello: the server refused the handshake itself (no user, or a foreign origin).
      if (ev.code === 1008 && !this.hadHello) this.listener.onRefused();
      this.scheduleReconnect();
    };
    ws.onerror = () => {
      /* onclose follows */
    };
  }

  private async hello(reconnect: boolean): Promise<void> {
    if (!this.perTabId) return;
    try {
      const d = await this.request('hello', null, { perTabId: this.perTabId, protocol: PROTOCOL });
      this.hadHello = true;
      this.everLive = true;
      this.attempts = 0;
      this.failedOpens = 0;
      this.setState('live');
      this.listener.onHello(d as unknown as HelloAck, reconnect);
    } catch (e) {
      // `forbidden` closes the socket server-side; a timeout closes it here so the backoff runs.
      if (e instanceof WsRequestError && e.code === 'forbidden') this.listener.onRefused();
      try {
        this.ws?.close();
      } catch {
        // ignore
      }
    }
  }

  private scheduleReconnect(): void {
    if (this.closedByUs) return;
    if (this.failedOpens >= this.o.blockedAfter) {
      this.setState('blocked');
    } else {
      this.setState(this.everLive ? 'reconnecting' : 'connecting');
    }
    const delay = backoffDelay(this.attempts, this.o.baseDelayMs, this.o.maxDelayMs);
    this.attempts += 1;
    if (this.reconnectTimer) this.o.clearTimer(this.reconnectTimer);
    // Blocked is a state, not an end: the socket keeps trying at the slowest pace, so a network that recovers plays again.
    this.reconnectTimer = this.o.setTimer(() => {
      this.reconnectTimer = null;
      this.open();
    }, delay);
  }

  private rejectAll(code: string): void {
    for (const [cid, p] of this.pending) {
      this.pending.delete(cid);
      this.o.clearTimer(p.timer);
      p.reject(new WsRequestError(code));
    }
  }

  private onFrame(f: WsFrame): void {
    const d = (f.d ?? {}) as Record<string, unknown>;
    if (f.t === 'ping') {
      this.sendRaw({ t: 'pong' });
      return;
    }
    if (f.t === 'pong') return;
    if ((f.t === 'ack' || f.t === 'error') && f.cid && this.pending.has(f.cid)) {
      const p = this.pending.get(f.cid)!;
      this.pending.delete(f.cid);
      this.o.clearTimer(p.timer);
      if (f.t === 'ack') {
        p.sync?.(d);
        p.resolve(d);
      }
      else p.reject(new WsRequestError(String(d.code ?? 'error'), d));
      return;
    }
    if (f.t === 'event' && f.ch === 'chat' && typeof f.seq === 'number') {
      this.listener.onChatEvent(f.seq, d);
      return;
    }
    if ((f.t === 'state' || f.t === 'hud') && (f.ch === 'state' || f.ch === 'hud')) {
      // A stale-beat decision is reconciled server-side and answered by this edge, not by an ack or an error for its
      // cid (ws_routes `_handle_decision`, CON-4): end the waiting decision request here so Confirm never hangs.
      if (d.reason === 'decision-reconciled') {
        for (const [cid, p] of this.pending) {
          if (p.t !== 'decision') continue;
          this.pending.delete(cid);
          this.o.clearTimer(p.timer);
          p.reject(new WsRequestError('stale-beat', d));
        }
      }
      this.listener.onEdge(f.ch, d);
    }
  }
}
