/**
 * ORW-279 slice 2 (Showrunner memory, part 5 of 5: the PREVIOUSLY-ON recap). When the player comes back to a season in progress (the re-entry moment), the narrator is handed the public
 * result of each recent completed week, one plain line per week, and told it MAY open with one short in-fiction "previously" beat made only from those lines. Public broadcast facts only
 * (who held power, who sat on the block, the veto, who left): no relationship, soul, hidden or Vault state, no rng, no pacing target, no outcome. It needs neither product decision (3)
 * nor (4) of ORW-279, touches no 0103 foreshadow code, and ships ON (`ORWELL_PREVIOUSLY_ON=0` is the kill switch).
 */
import { flagDefaultOn } from "../domain/flagDefaults";

export const PREVIOUSLY_ON_WEEKS = 4;
export const PREVIOUSLY_ON_MAX_CHARS = 700;

export interface PreviouslyWeek { week: number; hoh: string | null; nominees: readonly string[]; vetoHolder: string | null; vetoUsed: boolean; evicted: string | null }

export function previouslyOnEnabled(env: Readonly<Record<string, string | undefined>> = process.env): boolean {
  return flagDefaultOn("ORWELL_PREVIOUSLY_ON", env);
}

const list = (xs: readonly string[]): string => (xs.length <= 1 ? (xs[0] ?? "") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);

/** One line per week for the most recent completed weeks (oldest first), or undefined when no week has completed. */
export function previouslyOnBlock(weeks: readonly PreviouslyWeek[]): string | undefined {
  const rows = weeks.slice(-PREVIOUSLY_ON_WEEKS);
  if (rows.length === 0) return undefined;
  const lines = rows.map((w) => {
    const parts = [
      w.hoh ? `${w.hoh} held power` : "",
      w.nominees.length ? `${list(w.nominees)} sat on the block` : "",
      w.vetoHolder ? `${w.vetoHolder} won the veto and ${w.vetoUsed ? "used it" : "did not use it"}` : "",
      w.evicted ? `${w.evicted} went home` : "",
    ].filter(Boolean);
    return `  - Week ${w.week}: ${parts.join("; ")}.`;
  });
  const head = "PREVIOUSLY (the public result of each recent week; you MAY open with one short in-fiction \"previously\" beat in the show's voice made ONLY from these lines, never a list, never anything not here):";
  return [head, ...lines].join("\n").slice(0, PREVIOUSLY_ON_MAX_CHARS);
}
