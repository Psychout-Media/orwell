import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";

/** ORW-735 (W2-7/9): a mood cause voiced once to the player is not handed over again on every later look. Roles only. */
type S = {
  live: { week: number; dayNumber?: number; active: EntityId[]; moodCauses?: Record<string, unknown>; moodCausesVoiced?: Record<string, string[]> };
  rel: { edge(a: EntityId, b: EntityId): { affinity: number } };
  npcVoice(id: EntityId): { moodCause?: string; mood?: string } | undefined;
  recordNarrationUse(r: { text: string }): unknown;
  snapshot(): unknown;
  nameOf(id: EntityId): string;
};

async function setup(seed: number) {
  const reg = new GameSessionRegistry();
  const user = `voiced-once-${seed}-${Math.random()}`;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  await mcp.callTool("noteMessage", { messageId: "first" });
  const s = reg.sandboxFor(user).session as unknown as S;
  const [holder, about, bystander] = s.live.active.filter((x) => x !== PLAYER);
  s.rel.edge(holder!, PLAYER).affinity = 0.95;
  s.live.dayNumber = 2;
  s.live.moodCauses = { [holder!]: { goalKind: "pull-them-in", outcome: "fell-apart", about, line: "{subject} would not come over to their side", week: s.live.week, day: 2 } };
  return { s, holder: holder!, bystander: bystander! };
}

describe("a mood cause is voiced once (ORW-735)", () => {
  it("a reply that carries the cause marks it voiced; later looks keep the mood and drop the line", async () => {
    const { s, holder } = await setup(15);
    expect(s.npcVoice(holder)!.moodCause).toMatch(/would not come over/);
    expect(s.npcVoice(holder)!.moodCause, "a look writes nothing").toMatch(/would not come over/);
    expect(s.live.moodCausesVoiced).toBeUndefined();
    const first = s.nameOf(holder).split(" ")[0]!;
    s.recordNarrationUse({ text: `${first} looks away. "It did not go how I hoped," ${first} says.` });
    expect(s.live.moodCausesVoiced?.[holder]).toHaveLength(1);
    const v = s.npcVoice(holder)!;
    expect(v.moodCause).toBeUndefined();
    expect(v.mood).toBeDefined();
    expect(JSON.stringify(s.live.moodCausesVoiced)).not.toMatch(/\d\.\d/);
  });

  it("a reply that does not name the houseguest voices nothing", async () => {
    const { s, holder, bystander } = await setup(16);
    const other = s.nameOf(bystander).split(" ")[0]!;
    if (s.nameOf(holder).toLowerCase().includes(other.toLowerCase())) return;
    s.recordNarrationUse({ text: `${other} stirs the pot and says nothing.` });
    expect(s.live.moodCausesVoiced?.[holder]).toBeUndefined();
    expect(s.npcVoice(holder)!.moodCause).toMatch(/would not come over/);
  });

  it("the voiced mark survives save and restore", async () => {
    const { s, holder } = await setup(17);
    const first = s.nameOf(holder).split(" ")[0]!;
    s.recordNarrationUse({ text: `${first} shrugs and walks off.` });
    const snap = JSON.parse(JSON.stringify(s.snapshot()));
    const back = new GameSessionAdapter();
    back.restore(snap);
    const b = back as unknown as S;
    expect(b.live.moodCausesVoiced).toEqual(s.live.moodCausesVoiced);
    expect(b.npcVoice(holder)?.moodCause).toBeUndefined();
  });
});
