import { advancePremiere } from "../support/premiereAdvance";
import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { firstImpressionLean, meetAttention, playerGaveFor, profileFit } from "../../src/engine/premiereEntrances";
import { resolvePending } from "../../features/support/answerPending";

/** ORW-1567 / 0205: an introduction answers the player's own, and the first read takes more of the player's public profile. Roles only. */
type Sp = { id?: string; isPlayer?: true; playerGave?: Array<{ kind: string; value: string }> };
let n = 0;
let promptSeen = "";
function play(seed: number): { seenBefore: Sp[]; seenAfter: Sp[]; s: GameSessionAdapter } {
  const s = new GameSessionRegistry().sandboxFor(`ans-${n++}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true); s.setBedRushEnabled(true); s.setHouseTourEnabled(true); s.setMeetTheCastEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  const ch = (s as unknown as { house: { player: { character: { hometown?: string; vocation?: string } } } }).house.player.character;
  ch.hometown = "Springfield, OH"; ch.vocation = "dental hygienist";
  s.noteMessage({ messageId: "m1" });
  const seenBefore: Sp[] = [], seenAfter: Sp[] = [];
  let playerDone = false;
  for (let i = 0; i < 60; i++) {
    const v = advancePremiere(s);
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
    const ent = s.premiereIntros()?.entrance as { stage: string; speakers?: Sp[] } | undefined;
    if (ent?.stage === "toast" && (ent.speakers ?? []).some((x) => x.playerGave?.length)) { promptSeen = s.getMomentPrompt({ moment: "premiere" }).systemPrompt; }
    if (ent?.stage === "toast") for (const sp of ent.speakers ?? []) { if (sp.isPlayer) playerDone = true; else (playerDone ? seenAfter : seenBefore).push(sp); }
    if (ent?.stage === "done") break;
  }
  return { seenBefore, seenAfter, s };
}

describe("the introduction answers the player's own", () => {
  it("speakers after the player's slot carry public things the player gave (never before it), only hometown and job values from the player's card, and attentive ones carry more", () => {
    let any = 0, two = 0, none = 0;
    for (const seed of [3, 7, 11, 13, 17, 19]) {
      const { seenBefore, seenAfter } = play(seed);
      for (const sp of seenBefore) expect(sp.playerGave, "before the player's slot nothing to answer").toBeUndefined();
      for (const sp of seenAfter) {
        for (const g of sp.playerGave ?? []) expect(["Springfield, OH", "dental hygienist"]).toContain(g.value);
        const k = sp.playerGave?.length ?? 0; if (k > 0) any++; if (k === 2) two++; if (k === 0) none++;
      }
    }
    expect(promptSeen, "the narrator is handed what the player gave").toMatch(/The player has introduced themselves, and .* picked up on: their (hometown|job) \((Springfield, OH|dental hygienist)\)/);
    expect(any, "some answer").toBeGreaterThan(0);
    expect(two, "an attentive houseguest picks up more").toBeGreaterThan(0);
    expect(none, "a guarded or self-absorbed one picks up less").toBeGreaterThan(0);
  });
  it("the pick is keyed: same seed and houseguest, same pick; low attention gives nothing, high gives both", () => {
    const me = { hometown: "A, OH", vocation: "baker" };
    expect(playerGaveFor(5, "x", 0.9, me)).toEqual(playerGaveFor(5, "x", 0.9, me));
    expect(playerGaveFor(5, "x", 0.1, me)).toEqual([]);
    expect(playerGaveFor(5, "x", 0.9, me)).toHaveLength(2);
    expect(playerGaveFor(5, "x", 0.4, me)).toHaveLength(1);
    expect(playerGaveFor(5, "x", 0.9, {})).toEqual([]);
  });
});

describe("the first impression reads more of the public profile", () => {
  it("a shared home state or job warms the read, scaled by attention; with no fit or no attention it is byte-identical to before", () => {
    const fit = profileFit({ hometown: "Dayton, OH", vocation: "Baker" }, { hometown: "Akron, OH", vocation: "baker" });
    expect(fit).toBe(1);
    expect(profileFit({ hometown: "Dayton, OH" }, { hometown: "Reno, NV" })).toBe(0);
    for (const id of ["a", "b", "c"]) {
      const base = firstImpressionLean(4, id, 30, 28, 50);
      expect(firstImpressionLean(4, id, 30, 28, 50, 0, 0.9)).toBe(base);
      expect(firstImpressionLean(4, id, 30, 28, 50, 1, 0)).toBe(base);
      expect(firstImpressionLean(4, id, 30, 28, 50, 1, 0.9)).toBeGreaterThan(base - 1e-12);
      if (base < 0.7) expect(firstImpressionLean(4, id, 30, 28, 50, 1, 0.9), "a shared public fact warms the read").toBeGreaterThan(base);
    }
    expect(firstImpressionLean(4, "a", 30, 28, 50, 1, 1)).toBeGreaterThan(firstImpressionLean(4, "a", 30, 28, 50, 1, 0.2) - 1e-12);
    expect(meetAttention(4, "a", 90)).toBeGreaterThan(meetAttention(4, "a", 10));
  });
});
