// The visible wait for a reply (Kevin 12-01: "no indicator of progress or error status on anything").
// A game turn is held until it is checked (ADR 0023): the socket sends keepalives and tool beats, then the whole
// reply at once. This shows that wait honestly: what is happening, how long it has run, and when the line has gone
// quiet. A turn that ends without a reply becomes a failed bubble with Retry (Message.tsx), never a silent stop.
import { useEffect, useState } from 'react';
import type { ConnState } from '../ws/socket';
import type { LiveStream } from '../store/types';
import styles from './Waiting.module.css';

/** No frame (not even a keepalive, about every 2 s) for this long: say the line is quiet. */
export const QUIET_MS = 12_000;

export function waitingLabel(s: Pick<LiveStream, 'phase' | 'working'>, conn: ConnState): string {
  if (conn === 'reconnecting' || conn === 'connecting') return 'Reconnecting. Your turn is safe';
  if (conn === 'blocked') return 'This network is blocking the game connection. Still trying';
  if (s.working) return s.working;
  if (s.phase === 'rewriting') return 'Rewriting a line that did not fit the scene';
  if (s.phase === 'checking') return 'Checking the scene';
  return 'Sending';
}

export function Waiting({ stream, conn }: { stream: LiveStream; conn: ConnState }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const secs = Math.max(0, Math.floor((now - stream.since) / 1000));
  const quiet = conn === 'live' && now - stream.lastBeat > QUIET_MS;
  return (
    <div className={styles.wait} role="status" data-testid="waiting" data-phase={stream.phase}>
      <span className={styles.dot} aria-hidden="true" />
      <span>{waitingLabel(stream, conn)}…</span>
      <span className={styles.secs} aria-label={`${secs} seconds`}>
        {secs} s
      </span>
      {quiet ? <span className={styles.quiet}>The line has gone quiet. It is still open; the reply arrives here.</span> : null}
    </div>
  );
}
