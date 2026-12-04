import { useStore } from '../store/gameStore';
import { refName, statusView } from './format';
import styles from './StatusBar.module.css';

const CONN_LABEL: Record<string, string> = {
  connecting: 'Connecting…',
  reconnecting: 'Reconnecting…',
  blocked: 'Connection blocked. Still trying',
};

export function StatusBar() {
  const status = useStore((s) => s.status);
  const healthy = useStore((s) => s.readsHealthy);
  const conn = useStore((s) => s.conn);
  const v = statusView(status);
  const hoh = refName(status?.hoh);
  const noms = (status?.nominees ?? []).map(refName).filter((x): x is string => !!x);
  const chips = [v.week, v.day, v.timeOfDay, v.phase].filter((x): x is string => !!x);
  const connText = CONN_LABEL[conn] ?? (!healthy ? 'Reconnecting…' : null);
  return (
    <header className={styles.bar} data-testid="status-bar" data-surface="status-bar">
      <strong className={styles.brand}>Orwell</strong>
      <div className={styles.chips}>
        {chips.map((c) => (
          <span key={c} className={styles.chip}>
            {c}
          </span>
        ))}
        {hoh ? <span className={styles.chip}>HOH: {hoh}</span> : null}
        {noms.length ? <span className={styles.chip}>On the block: {noms.join(', ')}</span> : null}
      </div>
      {connText ? (
        <span className={styles.stale} role="status" data-testid="conn" data-conn={conn}>
          {connText}
        </span>
      ) : null}
      <a className={styles.link} href="/">
        Full classic UI
      </a>
    </header>
  );
}
