import { useStore } from '../store/gameStore';
import { hueFor, initials } from '../markdown/faces';
import styles from './RoomStrip.module.css';

export function roomLabel(room: string, names?: Record<string, string>): string {
  const named = names?.[room];
  if (named) return named;
  return room.replace(/[-_]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

export function RoomStrip() {
  const w = useStore((s) => s.whereabouts);
  if (!w || !w.room) return null;
  const present = w.present ?? [];
  return (
    <section className={styles.strip} aria-label="Who is in the room" data-testid="room-strip" data-surface="room-strip">
      <span className={styles.room}>{roomLabel(w.room, w.roomNames)}</span>
      <ul className={styles.list}>
        {present.map((p) => (
          <li key={p.id} className={styles.person} title={p.tell ? `${p.name}: ${p.tell}` : p.name}>
            <span className={`ow-chip ow-hue-${hueFor(p.id) % 12}`} aria-hidden="true">
              {initials(p.name)}
            </span>
            <span className={styles.name}>{p.name}</span>
          </li>
        ))}
        {present.length === 0 ? <li className={styles.empty}>Just you.</li> : null}
      </ul>
    </section>
  );
}
