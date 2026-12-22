import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-735 (the voiced-once mark) through the real path: the mood cause is not set by hand. A played game gives a houseguest a cause by itself (a bad night, a goal that fell apart); the narrator is
 * handed it with its opaque reference (`npcVoice`), and the shown reply is recorded through `recordNarrationUse` (the call the front end makes). The first spoken hand-over keeps the line available,
 * the second marks it voiced: later looks keep the mood but not the line. A made-up reference counts for nothing. The hand test (orw735MoodCauseVoicedOnce) writes `live.moodCauses` itself. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

describe("ORW-735 - a played mood cause is told at most twice", () => {
  it("handed over, spoken once (still there), spoken twice (gone, the mood stays); a made-up reference changes nothing", () => {
    let proven = 0;
    for (const seed of [1, 2, 3]) {
      const g = playedGame({ seed, user: `rp735-${seed}` });
      const s = g.s as Any;
      let holder: string | undefined;
      let ref: string | undefined;
      for (let i = 0; i < 40 && !holder; i++) {
        const v = g.turn();
        if (v.finished) break;
        for (const id of s.livingIds() as string[]) {
          if (id === "player") continue;
          const nv = s.npcVoice(id);
          if (nv?.moodCause && nv.moodCauseRef) { holder = id; ref = nv.moodCauseRef; break; }
        }
      }
      expect(holder, `seed ${seed}: a played game hands some houseguest a mood cause`).toBeDefined();
      const text = "A quiet moment passes in the room.";
      const cause = s.npcVoice(holder).moodCause as string;
      s.recordNarrationUse({ text, moodCauses: { [holder!]: "notarealref0000" }, spoke: [holder!] });
      s.recordNarrationUse({ text, moodCauses: { [holder!]: "notarealref0000" }, spoke: [holder!] });
      expect(s.npcVoice(holder).moodCause, "a made-up reference never marks the real cause").toBe(cause);
      s.recordNarrationUse({ text, moodCauses: { [holder!]: ref! }, spoke: [holder!] });
      expect(s.npcVoice(holder).moodCause, "one spoken hand-over: still available").toBe(cause);
      s.recordNarrationUse({ text, moodCauses: { [holder!]: ref! }, spoke: [holder!] });
      const after = s.npcVoice(holder);
      expect(after.moodCause, "the second spoken hand-over marks it voiced").not.toBe(cause);
      expect(after.moodCauseRef).not.toBe(ref);
      expect(after.mood, "the mood itself stays").toBeDefined();
      proven++;
    }
    expect(proven).toBe(3);
  }, 110_000);
});
