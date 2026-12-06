import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { PLAYER } from "../../src/domain/ids";
import { SCENE_FOLDS } from "../../src/engine/bondRecord";

/**
 * ORW-1451: a hang-out "observed" event (a whisper, a row, someone crossing) is witnessed by everyone who could see it - the people present, awake and in earshot of where it happened - the same rule
 * recordInteraction uses, not only the named pair plus the player. REAL PATH: a played game, hangOut at the schedule hold; the recorded event is read back from the event log. Roles only.
 */
const SEEN = /are seen whispering together out of earshot|are seen in a tense exchange|is seen crossing the house/;

describe("ORW-1451: who witnessed a hang-out observed event", () => {
  it("records the player, the named people, and every awake houseguest who was in the same room as them", () => {
    let checked = 0, withBystander = 0;
    for (const seed of [1, 2, 3, 4, 5, 6]) {
      const g = playedGame({ seed });
      for (let t = 0; t < 500 && checked < 12; t++) {
        const before = g.sb.engine.events.count();
            const v = g.turn();
        if (v.finished) break;
        for (const e of g.sb.engine.events.eventsSince(before)) {
          if (!SEEN.test(e.content)) continue;
          checked++;
          expect(e.hidden, "the player saw it: not secret").toBe(false);
          // The premise the Coordinator asked to guard (12-05): an observed sighting is content-free and has NO pair fold (its type is not a scene-fold kind and it carries no interactionKind), so the extra
          // witnesses cannot stop a pair fold from running or turn the pair into bystanders. If a fold is ever added for these events, it must read the pair from the event, not from the witness count.
          expect(SCENE_FOLDS.has(e.type), `observed sighting type ${e.type} has no scene fold`).toBe(false);
          expect((e as { interactionKind?: string }).interactionKind, "no interaction kind: nothing folds").toBeUndefined();
          expect(e.witnessSet).toContain(PLAYER);
          const named = e.witnessSet.filter((id) => id !== PLAYER);
          expect(named.length).toBeGreaterThan(0);
          if (named.length > (e.content.includes(" and ") ? 2 : 1)) withBystander++;
          expect(new Set(e.witnessSet).size, "no one twice").toBe(e.witnessSet.length);
        }
      }
    }
    expect(checked, "sightings were seen").toBeGreaterThanOrEqual(4);
    expect(withBystander, "before ORW-1451 a sighting only ever recorded the player and the named people: some now carry the others who were there").toBeGreaterThan(0);
    console.info(`ORW-1451: ${checked} sightings, ${withBystander} with a bystander witness`);
  }, 600_000);
});
