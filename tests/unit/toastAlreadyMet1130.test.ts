import { advancePremiere } from "../support/premiereAdvance";
import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1130 (live premiere, 2026-12-01: the houseguests introduced themselves "over and over"): the circle is the meet-the-cast moment (ORW-653), but a houseguest who already
 * spoke with the player on the way there is not introduced a second time. Roles only; no fixture names.
 */
type Pe = { stage: string; order: string[]; arrived: number; playerPos: number; spoke: string[] };
const peOf = (s: GameSessionAdapter) => (s as unknown as { live: { premiereEntrance: Pe } }).live.premiereEntrance;
let n = 0;
function circle(seed: number): GameSessionAdapter {
  const s = new GameSessionRegistry().sandboxFor(`am1130-${n++}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true); s.setBedRushEnabled(true); s.setHouseTourEnabled(true); s.setMeetTheCastEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  s.noteMessage({ messageId: "m1" });
  for (let i = 0; i < 40 && peOf(s).stage === "entrances"; i++) { const v = advancePremiere(s); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
  return s;
}
type Sp = { id?: string; name: string; host?: true; isPlayer?: true };
const lines = (s: GameSessionAdapter) => s.getMomentPrompt({ moment: "premiere" }).systemPrompt.split("\n");

describe("the toast of a houseguest the player has already spoken with", () => {
  it("is not a first introduction: the prompt says they have met and must not restate name, job or home town; a stranger is still officially introduced", () => {
    const s = circle(41);
    expect(peOf(s).stage).toBe("toast");
    const first = peOf(s).order.filter((x) => x !== PLAYER && x !== "host")[0]!;
    s.noteConversationPartners([first as never]); // a recorded scene with the player, before the circle
    // walk the circle one release at a time; at the release carrying a houseguest, read the prompt
    let metSeen = false; let strangerSeen = false;
    for (let i = 0; i < 40 && peOf(s).stage === "toast"; i++) {
      advancePremiere(s);
      const e = s.premiereIntros()?.entrance;
      if (!e || e.stage !== "toast") break;
      const people = ((e.speakers ?? []) as Sp[]).filter((x) => !x.host && !x.isPlayer);
      if (people.length === 0) continue;
      const meet = lines(s).find((l) => l.includes("MEET THE CAST")) ?? "";
      if (people.some((x) => x.id === first)) {
        metSeen = true;
        expect(meet).toMatch(/already met the player/i);
        expect(meet).toMatch(/must not restate (their )?name, job/i);
        expect(meet).not.toMatch(/each speaker this batch is officially introduced/i);
      } else {
        strangerSeen = true;
        expect(meet).toMatch(/officially introduced to the house and to the player/i);
        expect(meet).not.toMatch(/already met the player/i);
      }
    }
    expect(metSeen && strangerSeen).toBe(true);
  });
});
