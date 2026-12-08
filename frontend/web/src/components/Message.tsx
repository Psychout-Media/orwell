import { memo, useMemo } from 'react';
import { reasoningVisible, renderLive, renderReply } from '../markdown/render';
import { retryMessage } from '../store/chat';
import { useStore } from '../store/gameStore';
import type { ChatRow, LiveStream } from '../store/types';
import { Waiting } from './Waiting';
import { Blocks } from './Markdown';
import { ReasoningBox } from './ReasoningBox';
import styles from './Message.module.css';

function joinReasoning(...parts: string[]): string {
  return parts.filter((p) => p.trim()).join('\n\n');
}

export const MessageView = memo(function MessageView({ row }: { row: ChatRow }) {
  const mine = row.role === 'user';
  const rendered = useMemo(() => (mine ? null : renderReply(row.text)), [mine, row.text]);
  const reasoning = joinReasoning(row.reasoning, rendered?.reasoning ?? '');
  // The reasoning box is off in the game build, so a reasoning-only reply is an empty one: no bubble at all, never an empty one.
  const showReasoning = reasoningVisible() && reasoning.trim().length > 0;
  if (!mine && rendered && rendered.blocks.length === 0 && !showReasoning) return null;
  return (
    <article className={`${styles.msg} ${mine ? styles.mine : styles.theirs}`} data-testid={mine ? 'msg-user' : 'msg-ai'} data-state={row.state} data-id={row.id ?? ''}>
      {row.moment && !mine ? <div className={styles.moment}>{row.moment}</div> : null}
      {mine || (rendered && rendered.blocks.length > 0) ? (
        <div className={styles.body}>{mine ? <p className={styles.plain}>{row.text}</p> : <Blocks blocks={rendered?.blocks ?? []} />}</div>
      ) : null}
      {showReasoning ? <ReasoningBox text={reasoning} /> : null}
      {row.state === 'queued' ? (
        <div className={styles.queued} data-testid="msg-queued">
          {row.note ?? 'Waiting for the connection. It goes out by itself.'}
        </div>
      ) : null}
      {row.state === 'failed' && row.clientMsgId ? (
        <div className={styles.failed} role="alert" data-testid="msg-failed" data-surface="msg-failed">
          <span>{row.note ?? "That didn't go through."}</span>
          <button type="button" className={styles.retry} onClick={() => void retryMessage(row.clientMsgId as string)} data-testid="retry">
            Retry
          </button>
        </div>
      ) : null}
    </article>
  );
});

export function LiveMessage({ stream }: { stream: LiveStream }) {
  const conn = useStore((s) => s.conn);
  const rendered = useMemo(() => renderLive(stream.reply), [stream.reply]);
  const allReasoning = joinReasoning(stream.reasoning, rendered.reasoning);
  const hasText = rendered.blocks.length > 0;
  const showReasoning = reasoningVisible() && allReasoning.trim().length > 0;
  return (
    <article className={`${styles.msg} ${styles.theirs}`} data-testid="msg-live" aria-busy="true">
      <div className={styles.body}>
        {hasText ? <Blocks blocks={rendered.blocks} /> : <Waiting stream={stream} conn={conn} />}
        {hasText && stream.working ? <p className={styles.working}>{stream.working}…</p> : null}
      </div>
      {showReasoning ? <ReasoningBox text={allReasoning} /> : null}
    </article>
  );
}
