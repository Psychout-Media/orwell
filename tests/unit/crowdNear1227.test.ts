import { describe, it, expect } from "vitest";
import { buildWorldBlock, renderWorldBlock, crowdAcross, CROWD_FROM, CROWD_NEAR_CAP } from "../../src/engine/worldBlock";

const ids = (n: number): string[] => Array.from({ length: n }, (_, i) => `h${i}`);
const input = (n: number, across?: string[]) => ({
  snapshotId: "s:1", room: "living-room", roomName: "the living room",
  here: ids(n).map((id) => ({ id, name: `Role ${id}` })),
  asleep: [], moves: [], ...(across ? { acrossCrowd: across } : {}),
});

describe("ORW-1227: who is near the player in a crowded un-zoned room", () => {
  it("under the threshold everyone is near (nothing across)", () => {
    expect(crowdAcross(ids(CROWD_FROM - 1), new Map(), new Set())).toEqual([]);
  });
  it("at the threshold the near set is capped; the rest are across, in list order", () => {
    const a = crowdAcross(ids(CROWD_FROM), new Map(), new Set());
    expect(a).toHaveLength(CROWD_FROM - CROWD_NEAR_CAP);
    expect(a).toEqual(ids(CROWD_FROM).slice(CROWD_NEAR_CAP));
  });
  it("approaching comes first, then the longest-lingering companions", () => {
    const tenure = new Map([["h5", 9], ["h4", 5], ["h3", 1]]);
    const a = crowdAcross(ids(8), tenure, new Set(["h7"]));
    const near = ids(8).filter((x) => !a.includes(x));
    expect(near).toHaveLength(CROWD_NEAR_CAP);
    expect(near).toContain("h7");
    expect(near).toContain("h5");
    expect(near).toContain("h4");
    expect(near).toContain("h3");
  });
  it("is deterministic", () => {
    const t = new Map([["h2", 3]]);
    expect(crowdAcross(ids(9), t, new Set(["h8"]))).toEqual(crowdAcross(ids(9), t, new Set(["h8"])));
  });
  it("the block lists the near ones With you and the rest across, with no lines for them; every name is still in `here`", () => {
    const across = crowdAcross(ids(9), new Map(), new Set());
    const b = buildWorldBlock(input(9, across));
    expect(Array.isArray(b.here) && b.here).toHaveLength(9);
    const text = renderWorldBlock(b);
    const withYou = text.split("\n").find((l) => l.startsWith("Here with you:")) ?? "";
    const acrossLine = text.split("\n").find((l) => l.startsWith("ACROSS THE ROOM")) ?? "";
    for (const id of ids(9)) {
      const inNear = withYou.includes(`Role ${id}`);
      const inFar = acrossLine.includes(`Role ${id}`);
      expect(inNear !== inFar, id).toBe(true);
    }
    expect(acrossLine).toMatch(/give them no lines/);
    expect(acrossLine).toMatch(/addresses by name steps in/);
  });
  it("a block without an across set renders exactly as before", () => {
    const text = renderWorldBlock(buildWorldBlock(input(9)));
    expect(text).not.toMatch(/ACROSS THE ROOM/);
    expect(text).toMatch(/Here with you: Role h0, /);
  });
});

import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import { resolvePending } from "../../features/support/answerPending";

describe("ORW-1227 real path: the narrator's world block in a crowded living room", () => {
  function played() {
    for (let seed = 1; seed <= 40; seed++) {
      const s = new GameSessionRegistry().sandboxFor(`crowd1227-${seed}`).session as any;
      s.createCharacter({ playerName: "P", seed });
      for (let i = 0; i < 4000; i++) {
        const v = s.advanceGame();
        if (s.getGameState().phase === "nominations" && s.livingIds().length >= 14) return s;
        if (v.pending) resolvePending(v.pending, (req: any) => void s.submitDecision(req));
        if (v.finished) break;
      }
    }
    throw new Error("no season");
  }
  const seat = (s: any, n: number) => {
    const npcs: EntityId[] = s.livingIds().filter((id: EntityId) => id !== PLAYER);
    s.live.playedGame = true; s.live.pending = undefined; s.live.competition = undefined; s.live.ceremony = undefined; s.live.champagneCircle = undefined; s.ceremonyBeat = undefined;
    const map = new Map<EntityId, string>(s.presence);
    for (const id of npcs) map.set(id, "bedroom-c");
    map.set(PLAYER, "living-room");
    for (const id of npcs.slice(0, n)) map.set(id, "living-room");
    s.presence = map;
    s.awakeNow = () => new Set<EntityId>([PLAYER, ...npcs.slice(0, n)]);
    return npcs.slice(0, n);
  };
  const block = (s: any, id: string): string => {
    s.noteMessage({ messageId: id, worldFirst: true });
    const v = s.settleWorld({ messageId: id, worldFirst: true });
    return s.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId }).worldBlock as string;
  };
  it("eight present: a few are With you, the rest are across the room", () => {
    const s = played();
    seat(s, 8);
    const text = block(s, "c1");
    const near = (text.split("\n").find((l) => l.startsWith("Here with you:")) ?? "").split(",").length;
    expect(near).toBeLessThanOrEqual(CROWD_NEAR_CAP);
    expect(text).toMatch(/ACROSS THE ROOM \(engine truth, a crowd\)/);
  });
  it("three present: everyone is With you, as before", () => {
    const s = played();
    seat(s, 3);
    const text = block(s, "c2");
    expect(text).not.toMatch(/ACROSS THE ROOM/);
  });
});
