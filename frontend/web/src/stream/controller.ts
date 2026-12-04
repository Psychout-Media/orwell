// Turns one run's `chat` event bodies into store updates. Pure of any network code so it is unit-testable.
//
// What a game turn looks like on the socket (docs/design/fe-api-contract.md section 3.4; BDD Auditor on ORW-1468):
//  - hold ON (the default for game turns, ADR 0023): `keepalive` about every 2 s and tool events, then EXACTLY ONE
//    non-thinking `delta` carrying the whole checked reply, then `metrics`, `message_saved`, `{done}`;
//  - hold OFF (casting before its finalize, or the setting off): many `delta` pieces, and `realign_body` may replace the body.
// Invariants (classic "Front-end client conventions"):
//  - Only non-thinking deltas feed the public reply. Reasoning has its own buffer (never painted in the game build).
//  - The store is written at most once per animation frame.
//  - Nothing shown is taken back, except by the server's own `realign_body`.
import type { Pending, StreamEvent } from '../api/types';
import { FrameBatcher, type Scheduler } from './frameBatcher';

export interface StreamSink {
  appendStream(reply: string, reasoning: string): void;
  replaceStreamReply(text: string): void;
  setWorking(label: string | null): void;
  setStreamPhase(phase: 'waiting' | 'checking' | 'rewriting' | 'writing'): void;
  beat(): void;
  adoptUserMessage(clientMsgId: string, id: string | null, seq: number | null): void;
  commitStream(saved: { id: string | null; moment: string | null }): void;
  setPending(p: Pending | null): void;
  setNotice(n: string | null): void;
}

export interface StreamOutcome {
  sawDone: boolean;
  sawSaved: boolean;
  sawReply: boolean;
  failed: boolean;
  /** The server's error text for a failed turn (shown to the player, never a stack). */
  error: string | null;
  paused: boolean;
  /** The user line this run stored (the `user_message` event). */
  clientMsgId: string | null;
}

const TOOL_LABEL = 'The house is moving';

export class StreamController {
  readonly outcome: StreamOutcome = { sawDone: false, sawSaved: false, sawReply: false, failed: false, error: null, paused: false, clientMsgId: null };
  private readonly batcher: FrameBatcher;
  private saved: { id: string | null; moment: string | null } = { id: null, moment: null };

  constructor(private readonly sink: StreamSink, sched?: Scheduler) {
    this.batcher = new FrameBatcher((f) => this.sink.appendStream(f.reply, f.reasoning), sched);
  }

  handle(ev: StreamEvent): void {
    if (this.outcome.sawDone) return;
    if (ev.done) {
      this.finish();
      return;
    }
    if (ev.event === 'error' || (typeof ev.status === 'number' && ev.status >= 400 && !ev.type)) {
      this.outcome.failed = true;
      const msg = typeof ev.error === 'string' ? ev.error : ev.error?.message;
      this.outcome.error = typeof msg === 'string' && msg.trim() ? msg : null;
      return;
    }
    if (typeof ev.delta === 'string' && !ev.type) {
      if (ev.delta) {
        if (!ev.thinking) this.outcome.sawReply = true;
        this.batcher.add(ev.delta, !!ev.thinking);
      }
      return;
    }
    switch (ev.type) {
      case 'user_message':
        if (ev.clientMsgId) {
          this.outcome.clientMsgId = ev.clientMsgId;
          this.sink.adoptUserMessage(ev.clientMsgId, ev.id ?? null, typeof ev.seq === 'number' ? ev.seq : null);
        }
        this.sink.setStreamPhase('checking');
        break;
      case 'keepalive':
        this.sink.beat();
        break;
      // B1 (proposed on ORW-1331, optional): explicit hold events. Used when present; keepalives cover their absence.
      case 'held':
        this.sink.setStreamPhase('checking');
        break;
      case 'held_end':
        if (typeof ev.redo === 'number' && ev.redo > 0) this.sink.setStreamPhase('rewriting');
        break;
      case 'realign_body':
        this.batcher.flush();
        if (typeof ev.text === 'string' && ev.text.trim()) this.sink.replaceStreamReply(ev.text);
        break;
      case 'message_saved':
        this.outcome.sawSaved = true;
        this.saved = { id: ev.id ?? null, moment: ev.moment ?? null };
        break;
      case 'orwell_pending':
        this.sink.setPending(ev.pending && ev.pending.kind ? ev.pending : null);
        break;
      case 'narrator_paused':
        this.outcome.paused = true;
        this.sink.setNotice(typeof ev.message === 'string' && ev.message.trim() ? ev.message : 'The house has gone quiet for a moment. Try again shortly.');
        break;
      case 'tool_start':
      case 'tool_progress':
      case 'agent_step':
      case 'status':
        this.sink.setWorking(TOOL_LABEL);
        break;
      default:
        this.sink.beat();
        break;
    }
  }

  /** Settle: flush the last partial frame, then turn the live text into a stored row. */
  finish(): void {
    if (this.outcome.sawDone) return;
    this.outcome.sawDone = true;
    this.batcher.flush();
    this.sink.commitStream(this.saved);
  }

  /** Stop without committing (the socket dropped). Keeps what was flushed on screen; the resume continues it. */
  abandon(): void {
    this.batcher.flush();
  }
}
