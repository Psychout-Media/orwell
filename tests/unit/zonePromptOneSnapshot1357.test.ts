import { describe, it, expect } from "vitest";

import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { Room, Zone } from "../../src/domain/house";
import type { GameHouse } from "../../src/engine/characterFactory";
import { renderGameContext, renderHardConstraints } from "../../src/engine/momentPrompts";

/**
 * ORW-1357 point 3: the narrator is told who is WITH the player and who is ACROSS the room from one snapshot (the zone named); no name is both with the player and out of earshot, in any line of the world block.
 */
type Priv = { presence: Map<EntityId, Room>; presenceZone: Map<EntityId, Zone> | null; live: { playedGame?: boolean; talkHold?: unknown } };
function scene(zones: Array<[number | "P", Zone]>, optIn = true): { text: string; hard: string; names: string[]; s: GameSessionAdapter } {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "The Player", seed: 31 });
  const house = (s as unknown as { house: GameHouse }).house;
  const npcs = house.npcs.slice(0, 6);
  const p = s as unknown as Priv;
  (s as unknown as { live: { champagneCircle?: string } }).live.champagneCircle = undefined;
  p.live.playedGame = true;
  p.presence = new Map<EntityId, Room>([[PLAYER, "backyard"], ...npcs.map((n) => [n.id, "backyard"] as [EntityId, Room])]);
  p.presenceZone = new Map<EntityId, Zone>(zones.map(([k, z]) => [k === "P" ? PLAYER : npcs[k - 1]!.id, z]));
  if (optIn) (s as unknown as { zoneOptTurn: number }).zoneOptTurn = (s as unknown as { playerTurnNo: number }).playerTurnNo; // the live web tier opts the message in
  const wa = s.whereabouts()!;
  const view = { ...s.getGameState(), whereabouts: wa, discretion: (s as unknown as { discretionForPrompt(): unknown }).discretionForPrompt() } as unknown as Parameters<typeof renderGameContext>[0];
  return { text: renderGameContext(view), hard: renderHardConstraints(view) ?? "", s, names: npcs.map((n) => (wa.present.find((x) => x.id === n.id)?.name ?? n.id) as string) };
}
const line = (text: string, re: RegExp): string => text.split("\n").find((l) => re.test(l)) ?? "";

describe("ORW-1357 the prompt states one snapshot", () => {
  it("no name is both with the player and out of earshot, in any line; the far end is named by zone", () => {
    const { text, hard, names } = scene([["P", "poolside"], [1, "poolside"], [2, "poolside"], [3, "workout"], [4, "workout"], [5, "patio"], [6, "patio"]]);
    const withLine = line(text, /With you:/);
    const farLine = line(text, /OUT OF EARSHOT/);
    const earLine = line(text, /in earshot of the player right now/);
    expect(withLine).toContain(names[0]!);
    expect(farLine).toContain(names[2]!);
    expect(farLine).toContain("workout end");
    expect(farLine).toContain("patio end");
    expect(farLine).toMatch(/only those listed With you hear and answer/);
    expect(farLine).toMatch(/walk over/);
    for (const n of names) {
      const near = withLine.includes(n) || earLine.includes(n);
      const far = farLine.includes(n);
      expect(near && far, `${n} in both`).toBe(false);
    }
    // Version 2 rule G: the binding constraints block uses the same set.
    const onlyLine = (hard.split("\n").find((l) => l.includes("The ONLY people with the player")) ?? "").split("The others in this room")[0]!; // the with-player part of the line; the far people are named after it, as across the room
    expect(onlyLine).toContain(names[0]!);
    for (const n of names.slice(2)) expect(onlyLine, `${n} in the ONLY-people line and out of earshot`).not.toContain(n);
    // The earshot list is built from the same set (2 near, 4 far): never all six.
    expect(earLine).toContain(names[0]!);
    expect(earLine).not.toContain(names[3]!);
  });

  it("when everyone is across the room the With-you line says nobody is at the player's end, and the earshot line is absent", () => {
    const { text, names } = scene([["P", "poolside"], [1, "workout"], [2, "workout"], [3, "workout"], [4, "workout"], [5, "workout"], [6, "workout"]]);
    expect(line(text, /With you:/)).toContain("no one at your end");
    expect(line(text, /in earshot of the player right now/)).toBe("");
    expect(line(text, /With you:/)).not.toContain(names[0]!);
  });

  it("a room without zones is unchanged: everyone is with the player and nobody is far", () => {
    const s = new GameSessionAdapter();
    s.createCharacter({ playerName: "The Player", seed: 31 });
    const house = (s as unknown as { house: GameHouse }).house;
    const p = s as unknown as Priv;
    p.presence = new Map<EntityId, Room>([[PLAYER, "kitchen"], [house.npcs[0]!.id, "kitchen"]]);
    const text = renderGameContext({ ...s.getGameState(), whereabouts: s.whereabouts() } as unknown as Parameters<typeof renderGameContext>[0]);
    expect(text).not.toContain("OUT OF EARSHOT");
    expect(line(text, /With you:/)).toContain("(");
  });

  it("rule F: one distinct fixed sentence per outcome, the right person named, and nothing else (no reason)", () => {
    const render = (t: GameSessionAdapter): string => renderGameContext({ ...t.getGameState(), whereabouts: t.whereabouts() } as unknown as Parameters<typeof renderGameContext>[0]);
    const itemOf = (t: GameSessionAdapter): string => render(t).split("\n").find((l) => l.includes("JUST NOW")) ?? "";
    const allFar = [["P", "poolside"], [1, "workout"], [2, "workout"], [3, "workout"], [4, "workout"], [5, "workout"], [6, "workout"]] as Array<[number | "P", Zone]>;
    const idsOf = (t: GameSessionAdapter): EntityId[] => (t as unknown as { house: GameHouse }).house.npcs.slice(0, 6).map((n) => n.id);
    // X came over to the player
    const a = scene([["P", "poolside"], [1, "poolside"], [2, "workout"], [3, "workout"], [4, "workout"], [5, "workout"], [6, "workout"]]);
    a.s.joinConversation({ messageId: "f1", addressed: idsOf(a.s)[1]! });
    expect(itemOf(a.s)).toContain(`${a.names[1]!} comes over to the player.`);
    // the player walked over to a GROUP
    const b = scene(allFar);
    b.s.joinConversation({ messageId: "f2", addressed: idsOf(b.s)[0]! });
    expect(itemOf(b.s)).toContain("The player walks over to the group at the workout end.");
    // the player walked over to ONE person
    const c = scene([["P", "poolside"], [1, "poolside"], [2, "patio"], [3, "workout"], [4, "workout"], [5, "workout"], [6, "workout"]]);
    c.s.joinConversation({ messageId: "f3", text: `I walk over to ${c.names[1]!.split(" ")[0]}` });
    expect(itemOf(c.s)).toContain(`The player walks over to ${c.names[1]!}.`);
    // rule D: the player said nothing about walking: the engine moved them
    const d = scene([["P", "poolside"], [1, "patio"], [2, "patio"], [3, "patio"], [4, "patio"], [5, "patio"], [6, "patio"]]);
    d.s.joinConversation({ messageId: "f4" });
    expect(itemOf(d.s)).toContain("The player drifts over to where the others are, at the patio end.");
    expect(itemOf(d.s)).not.toContain("walks over");
    // asleep, and the called person (not their talk partner) in the private-talk line
    const e = scene([["P", "poolside"], [1, "poolside"], [2, "workout"], [3, "workout"], [4, "workout"], [5, "workout"], [6, "workout"]]);
    (e.s as unknown as { awakeNow(): Set<EntityId> | null }).awakeNow = () => new Set(idsOf(e.s).filter((id) => id !== idsOf(e.s)[1]));
    e.s.joinConversation({ messageId: "f5", addressed: idsOf(e.s)[1]! });
    expect(itemOf(e.s)).toContain(`${e.names[1]!} is asleep and does not stir.`);
    const f = scene([["P", "poolside"], [1, "poolside"], [2, "workout"], [3, "workout"], [4, "workout"], [5, "workout"], [6, "workout"]]);
    (f.s as unknown as Priv).live.talkHold = { npc: idsOf(f.s)[0]!, room: "backyard", until: 1e9, private: true };
    f.s.joinConversation({ messageId: "f6", addressed: idsOf(f.s)[1]! });
    expect(itemOf(f.s)).toContain(`${f.names[1]!} is in a private talk and does not look up.`);
    expect(itemOf(f.s)).not.toContain(f.names[0]!);
  });

  it("rule F: the item is handed over exactly once, even on a later turn that carries a vote or ceremony beat (no new announcement)", () => {
    const { s } = scene([["P", "poolside"], [1, "patio"], [2, "patio"], [3, "patio"], [4, "patio"], [5, "patio"], [6, "patio"]]);
    s.joinConversation({ messageId: "once" });
    expect(s.whereabouts()!.zoneJoin).toBeDefined();
    s.getMomentPrompt({ moment: "social" }); // the turn's prompt is built: the item is handed over
    expect(s.whereabouts()!.zoneJoin).toBeUndefined();
    const again = renderGameContext({ ...s.getGameState(), whereabouts: s.whereabouts() } as unknown as Parameters<typeof renderGameContext>[0]);
    expect(again).not.toContain("JUST NOW");
  });

  it("rule G (zoned room): the binding line is true: others in this room are across it, and the far people keep their pronoun locks", () => {
    const { hard, names } = scene([["P", "poolside"], [1, "poolside"], [2, "workout"], [3, "workout"], [4, "workout"], [5, "workout"], [6, "workout"]]);
    const only = hard.split("\n").find((l) => l.includes("The ONLY people with the player")) ?? "";
    expect(only).toContain("are across it");
    expect(only).toContain(names[2]!);
    expect(only).not.toContain("everyone else is elsewhere");
    expect(only).toContain("everyone not named in either list is elsewhere");
    for (const n of names.slice(0, 6)) expect(hard, `no pronoun lock for ${n}`).toContain(`PRONOUN LOCK: ${n} uses`);
  });

  it("rule H (inert): with nothing opted in the fixed backyard fixture is deterministic and carries none of the zone-aware additions (same-run comparison, no pinned digest)", () => {
    const zones: Array<[number | "P", Zone]> = [["P", "poolside"], [1, "poolside"], [2, "poolside"], [3, "workout"], [4, "workout"], [5, "patio"], [6, "patio"]];
    const a = scene(zones, false);
    const b = scene(zones, false);
    const waA = JSON.stringify(a.s.whereabouts());
    expect(waA).toBe(JSON.stringify(b.s.whereabouts()));
    expect(a.text).toBe(b.text);
    expect(a.hard).toBe(b.hard);
    // the zone-aware additions (the zone named on the far houseguests, the walk-over steer, the join item) appear only when the live web tier opts the message in
    expect(waA).not.toMatch(/zoneAware|zoneJoin/);
    for (const text of [a.text, a.hard]) expect(text).not.toMatch(/workout end|patio end|walk over/);
    // and the opted-in run of the same fixture does carry them (control)
    expect(scene(zones, true).text).toMatch(/workout end/);
  });
});
