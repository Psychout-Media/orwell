import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1326 (TC-6.9), the wall half: two houseguests who are in the player's room and have a hidden edge between them (a rivalry or an alliance) must not have that edge reach the narrator in any form.
 * The edge is set to a sentinel value; every player-facing projection and prompt the narrator reads is scanned for it (as a number or digits), and for any trust / affinity / threat word placed next to a pair.
 * A positive control proves the scan can see a value that is there. Roles only.
 */
const SENTINEL = 0.31415926;
describe("a hidden edge between two houseguests in the room never reaches the narrator", () => {
  it("no sentinel number and no pair tone from the hidden graph in the state, whereabouts, brief, world block or prompt", () => {
    const s = new GameSessionRegistry().sandboxFor("banter-1326").session as any;
    s.createCharacter({ playerName: "P", seed: 4 });
    for (let i = 0; i < 4000; i++) {
      const v = s.advanceGame();
      if (s.getGameState().phase === "nominations" && s.livingIds().length >= 14) break;
      if (v.pending) resolvePending(v.pending, (r: any) => void s.submitDecision(r));
    }
    s.live.playedGame = true; s.live.pending = undefined; s.live.competition = undefined; s.live.ceremony = undefined; s.ceremonyBeat = null;
    const npcs: string[] = s.livingIds().filter((x: string) => x !== PLAYER);
    const [a, b, c] = npcs;
    s.presence = new Map([[PLAYER, "kitchen"], [a, "kitchen"], [b, "kitchen"], [c, "kitchen"]] as any);
    for (const id of npcs.slice(3)) s.presence.set(id, "bedroom-c");
    s.awakeNow = () => new Set([PLAYER, a, b, c]);
    // a hidden rivalry one way and a hidden alliance the other, both at the sentinel's digits
    for (const [x, y] of [[a, b], [b, a], [a, c], [c, a]] as const) { const e = s.rel.edge(x, y); e.affinity = SENTINEL; e.trust = SENTINEL; e.threat = SENTINEL; }
    s.noteMessage({ messageId: "w1" });
    const mp = s.getMomentPrompt({ moment: "social", brief: {} });
    const everything = JSON.stringify([s.getGameState(), s.whereabouts(), s.presentKnowledgeForPrompt(), mp.systemPrompt, mp.showBrief, mp.worldBlock]);
    expect(everything).not.toMatch(/0\.31415|31415926/);
    // positive control: the edge really holds the sentinel, so a leak would carry it
    expect(JSON.stringify(s.rel.edge(a, b))).toMatch(/0\.31415926/);
    // the only inter-houseguest relation words handed over are the player's own reads (`toward the player`), never a pair
    const names = [a, b, c].map((id) => String(s.nameOf(id)));
    for (const line of everything.split("\\n")) {
      const hits = names.filter((n) => line.includes(n)).length;
      if (hits >= 2) expect(line, "a line naming two houseguests in the room states no hidden relation").not.toMatch(/\b(trust|affinity|threat|rival|enemy|nemesis|best friend|ally of|hates|despises)\b/i);
    }
  });
});
