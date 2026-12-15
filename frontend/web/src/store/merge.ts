import type { HistoryRow } from '../api/types';
import type { ChatRow } from './types';

/** Housekeeping prompts the engine injects as user turns; never the player's own words. */
export function isSkippableUserPrompt(text: string): boolean {
  const t = text.trim();
  return (
    t === 'Continue where you left off' ||
    t.startsWith('Your message was cut off.') ||
    t.startsWith('Your previous response was interrupted.') ||
    t.includes('[Instruction: Rewrite') ||
    t.includes('[Instruction: Explain') ||
    t.toLowerCase().startsWith('(production cue')
  );
}

function rowText(content: HistoryRow['content']): string {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) return content.filter((p) => p.type === 'text').map((p) => p.text ?? '').join('\n').trim();
  return '';
}

/** Server history -> display rows. Drops tool/system rows, housekeeping prompts and empty replies. */
export function rowsFromHistory(history: HistoryRow[]): ChatRow[] {
  const out: ChatRow[] = [];
  history.forEach((h, i) => {
    if (h.role !== 'user' && h.role !== 'assistant') return;
    const raw = rowText(h.content);
    if (h.role === 'user' && isSkippableUserPrompt(raw)) return;
    // Raw text is kept: the renderer scrubs the WHOLE reply (inline <think>, machinery, OOC) before it is split into blocks.
    const text = raw.trim();
    if (!text) return; // never render an empty bubble
    const meta = h.metadata ?? {};
    // ADR 0008: the authoritative {id, seq} ride at the top level (history_routes) and in metadata.
    const id = (typeof h.id === 'string' ? h.id : null) ?? meta._db_id ?? null;
    const cmid = meta.client_msg_id ?? null;
    const seq = typeof h.seq === 'number' ? h.seq : typeof meta._seq === 'number' ? meta._seq : null;
    out.push({
      key: id ?? cmid ?? `h${i}`,
      id,
      seq,
      role: h.role,
      text,
      reasoning: typeof meta.thinking === 'string' ? meta.thinking : '',
      clientMsgId: cmid,
      moment: typeof meta.game_moment === 'string' ? meta.game_moment : null,
      state: 'sent',
    });
  });
  return out.sort((a, b) => (a.seq ?? Number.MAX_SAFE_INTEGER) - (b.seq ?? Number.MAX_SAFE_INTEGER));
}

/**
 * Reconcile local rows with a fresh history read. Server rows are truth and are ordered by seq. A local
 * row still waiting on the server (sending/failed) survives, unless the server now has a row carrying
 * its clientMsgId, in which case the server row wins and nothing is doubled.
 */
export function mergeHistory(local: ChatRow[], server: ChatRow[]): ChatRow[] {
  const serverIds = new Set(server.map((r) => r.id).filter((x): x is string => !!x));
  const serverCmids = new Set(server.map((r) => r.clientMsgId).filter((x): x is string => !!x));
  const waiting = local.filter(
    (r) => r.state !== 'sent' && !(r.clientMsgId && serverCmids.has(r.clientMsgId)) && !(r.id && serverIds.has(r.id)),
  );
  return server.concat(waiting);
}

const isWaiting = (r: ChatRow) => r.state !== 'sent';

/** The highest server seq held: the `after_seq` cursor for the next reconcile. */
export function highestSeq(rows: ChatRow[]): number | null {
  let m: number | null = null;
  for (const r of rows) if (typeof r.seq === 'number' && (m === null || r.seq > m)) m = r.seq;
  return m;
}

/**
 * Merge rows read with `after_seq` (all newer than the rows held). A held row is replaced when the server now has it
 * (same id, or a user row whose clientMsgId the server stored); nothing is doubled, and text already shown is
 * never edited except by its own server row. Waiting rows stay last.
 *
 * A user line is matched by clientMsgId in EVERY state, not only while it waits (ORW-1652). A history read can land in
 * the instant the server has appended the line but not yet stamped its id and seq, and the `user_message` replay can
 * carry no id either: the held row is then `sent` with no id, and the next read (the same line, now with its id) would
 * not match it by id, leaving the line twice, the first copy ahead of the whole transcript.
 */
export function mergeDelta(local: ChatRow[], fresh: ChatRow[]): ChatRow[] {
  if (!fresh.length) return local;
  const ids = new Set(fresh.map((r) => r.id).filter((x): x is string => !!x));
  const cmids = new Set(fresh.map((r) => r.clientMsgId).filter((x): x is string => !!x));
  const kept = local.filter((r) => !(r.id && ids.has(r.id)) && !(r.role === 'user' && r.clientMsgId && cmids.has(r.clientMsgId)));
  const settled = kept.filter((r) => !isWaiting(r));
  const waiting = kept.filter(isWaiting);
  // A user row adopted live (state sent, server id known) whose server copy is in `fresh` was dropped above by id.
  return settled.concat(fresh).concat(waiting);
}
