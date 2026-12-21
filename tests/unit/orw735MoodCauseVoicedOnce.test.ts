import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";

/** ORW-735 (W2-7/9): a mood cause voiced once to the player is not handed over again on every later look. Roles only. */
type S = {
  live: { moodCauseHandovers?: Record<string, Record<string, number>>; week: number; dayNumber?: number; active: EntityId[]; moodCauses?: Record<string, unknown>; moodCausesVoiced?: Record<string, string[]> };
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

describe("a mood cause is handed over spoken at most twice (ORW-735)", () => {
  const say = (n: string) => `${n} looks away. "It did not go how I hoped," ${n} says.`;
  it("the first spoken hand-over does not mark it; the second does; later looks keep the mood and drop the line", async () => {
    const { s, holder } = await setup(15);
    const first = s.nameOf(holder).split(" ")[0]!;
    expect(s.npcVoice(holder)!.moodCause).toMatch(/would not come over/);
    expect(s.live.moodCausesVoiced).toBeUndefined();
    s.recordNarrationUse({ text: say(first) });
    expect(s.live.moodCausesVoiced?.[holder]).toBeUndefined();
    expect(s.npcVoice(holder)!.moodCause, "still available after one").toMatch(/would not come over/);
    s.recordNarrationUse({ text: say(first) });
    expect(s.live.moodCausesVoiced?.[holder]).toHaveLength(1);
    const v = s.npcVoice(holder)!;
    expect(v.moodCause).toBeUndefined();
    expect(v.mood).toBeDefined();
    expect(JSON.stringify([s.live.moodCausesVoiced, s.live.moodCauseHandovers])).not.toMatch(/\d\.\d/);
  });

  it("a name-only mention, or a name with no spoken line, never counts", async () => {
    const { s, holder } = await setup(16);
    const first = s.nameOf(holder).split(" ")[0]!;
    for (let i = 0; i < 3; i++) s.recordNarrationUse({ text: `${first} stirs the pot and says nothing.` });
    for (let i = 0; i < 3; i++) s.recordNarrationUse({ text: `${first} nods at you and looks away.` });
    for (let i = 0; i < 3; i++) s.recordNarrationUse({ text: `You turn to the room. "Are you all right, ${first}?" The room is quiet.` }); // the name is inside someone else's line
    expect(s.live.moodCauseHandovers?.[holder]).toBeUndefined();
    expect(s.live.moodCausesVoiced?.[holder]).toBeUndefined();
    expect(s.npcVoice(holder)!.moodCause).toMatch(/would not come over/);
  });

  it("the counter and the mark survive save and restore", async () => {
    const { s, holder } = await setup(17);
    const first = s.nameOf(holder).split(" ")[0]!;
    s.recordNarrationUse({ text: say(first) });
    const mid = new GameSessionAdapter();
    mid.restore(JSON.parse(JSON.stringify(s.snapshot())));
    const m = mid as unknown as S;
    expect(m.live.moodCauseHandovers).toEqual(s.live.moodCauseHandovers);
    m.rel.edge(holder, PLAYER).affinity = 0.95; // the test's own edge is set by hand, so it is set again on the restored session
    m.recordNarrationUse({ text: say(first) }); // the second, after the restore
    expect(m.live.moodCausesVoiced?.[holder]).toHaveLength(1);
    const back = new GameSessionAdapter();
    back.restore(JSON.parse(JSON.stringify(m.snapshot())));
    const b = back as unknown as S;
    expect(b.live.moodCausesVoiced).toEqual(m.live.moodCausesVoiced);
    expect(b.npcVoice(holder)?.moodCause).toBeUndefined();
  });
});
