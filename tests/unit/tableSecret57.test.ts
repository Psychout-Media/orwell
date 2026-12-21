import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-57: the player lays a secret they hold about one houseguest on the table in front of the whole house (a meeting that is neither an accusation nor a plea). Roles only; step prefix "table:". */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
let n = 0;
function season() {
  const reg = new GameSessionRegistry();
  const sb = reg.sandboxFor(`table-${++n}`);
  const s = sb.session as unknown as GameSessionAdapter;
  s.setNpcBeliefsEnabled(true);
  s.createCharacter({ playerName: "The Player", seed: 7 });
  const x = s as unknown as Any;
  x.live.playedGame = true;
  const npcs = s.livingIds().filter((id) => id !== PLAYER) as EntityId[];
  return { sb, s, x, npcs };
}
const learn = (sb: ReturnType<typeof season>["sb"], about: EntityId, factId: string, pathway = "witnessed") =>
  sb.engine.knowledge.seedBelief(PLAYER, { content: `held fact ${factId}`, factId, subject: about, distortion: 0, confidence: 1 }, pathway);
const table = (s: GameSessionAdapter, about: EntityId) => s.resolvePlayerMove({ text: "everyone, here is what I know", meeting: { table: true, accused: about } });
const line = (s: GameSessionAdapter) => s.getMomentPrompt({}).systemPrompt.split("\n").find((l) => l.includes("HOUSE MEETING"));

describe("table: a held secret put on the table", () => {
  it("everyone awake in the house hears it with the player as the source; the one about hears it too and the fact is spent", () => {
    const { sb, s, x, npcs } = season();
    const [subject, a, b] = npcs as [EntityId, EntityId, EntityId];
    learn(sb, subject, "fact:t1");
    const before = [a, b].map((id) => sb.engine.knowledge.knownTo(id).length);
    table(s, subject);
    const plea = x.live.housePleas?.[0];
    expect(plea?.caller).toBe(PLAYER);
    expect(plea?.tabledAbout).toBe(subject);
    expect(plea?.attendees).toEqual(expect.arrayContaining([PLAYER, subject, a, b]));
    const after = [a, b].map((id) => sb.engine.knowledge.knownTo(id).length);
    expect(after[0]).toBeGreaterThan(before[0]!);
    expect(after[1]).toBeGreaterThan(before[1]!);
    expect(x.secretUsedAs["fact:t1"]).toBe("traded");
    expect(line(s)).toMatch(/put a secret about .* on the table/);
    expect(line(s)).not.toContain("fact:t1");
    expect(line(s)).not.toContain("held fact");
  });
  it("uses the week's one meeting and costs what any plea costs", () => {
    const { sb, s, x, npcs } = season();
    const [subject, other] = npcs as [EntityId, EntityId];
    learn(sb, subject, "fact:t2");
    x.rel.edge(other, PLAYER).trust = 0.1; x.rel.edge(other, PLAYER).affinity = 0.1;
    const threat = x.rel.edge(other, PLAYER).threat;
    table(s, subject);
    expect(x.rel.edge(other, PLAYER).threat).toBeGreaterThan(threat);
    expect(s.holdHousePlea(PLAYER), "one meeting a week").toBeUndefined();
  });
  it("nothing is held, and nothing is invented, when the player holds no such fact, two of them, a booth note, or the fact is spent", () => {
    const none = season();
    const sub = none.npcs[0]!;
    table(none.s, sub);
    expect(none.x.live.housePleas?.length ?? 0).toBe(0);

    const two = season();
    learn(two.sb, two.npcs[0]!, "fact:a"); learn(two.sb, two.npcs[0]!, "fact:b");
    table(two.s, two.npcs[0]!);
    expect(two.x.live.housePleas?.length ?? 0, "two facts fit: the player must name which").toBe(0);
    expect(two.s.getMomentPrompt({}).systemPrompt, "the narrator is told why, so it improvises no meeting").toMatch(/HOUSE MEETING REFUSED.*more than one secret/);
    const empty = season(); table(empty.s, empty.npcs[0]!);
    expect(empty.s.getMomentPrompt({}).systemPrompt).toMatch(/HOUSE MEETING REFUSED.*holds no secret about that houseguest/);

    const dr = season();
    learn(dr.sb, dr.npcs[0]!, "fact:dr", "diary-room");
    table(dr.s, dr.npcs[0]!);
    expect(dr.x.live.housePleas?.length ?? 0, "a booth note is never wieldable").toBe(0);

    const spent = season();
    learn(spent.sb, spent.npcs[0]!, "fact:sp");
    spent.s.exposeSecret({ factId: "fact:sp" });
    table(spent.s, spent.npcs[0]!);
    expect(spent.x.live.housePleas?.length ?? 0).toBe(0);
  });
  it("a houseguest who already holds it is not told again, and one in another room does not hear it", () => {
    const { sb, s, x, npcs } = season();
    const [subject, away] = npcs as [EntityId, EntityId];
    learn(sb, subject, "fact:t4");
    const awake = new Set(s.livingIds().filter((id) => id !== away));
    x.awakeNow = () => awake;
    const before = sb.engine.knowledge.knownTo(away).length;
    table(s, subject);
    expect(sb.engine.knowledge.knownTo(away).length).toBe(before);
    expect(x.live.housePleas?.[0]?.attendees).not.toContain(away);
  });
  it("a secret nobody newly took in is not spent", () => {
    const { sb, s, x, npcs } = season();
    const subject = npcs[0]!;
    learn(sb, subject, "fact:t6");
    for (const id of npcs) if (id !== subject) sb.engine.knowledge.seedBelief(id, { content: "held fact fact:t6", factId: "fact:t6", subject, distortion: 0, confidence: 1 }, "witnessed");
    table(s, subject);
    expect(x.live.housePleas?.[0]?.tabledAbout).toBe(subject);
    expect(x.secretUsedAs["fact:t6"]).toBeUndefined();
  });
});
