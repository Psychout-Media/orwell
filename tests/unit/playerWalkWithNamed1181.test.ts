import { describe, it, expect, afterEach } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { composeRuntime } from "../../src/composition/runtime";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";


/** ORW-1181: "I follow <houseguest> ..." is the same walk to the room that houseguest is in, when the player can see them (Fable's week-2 run: "I follow a friend inside to wherever they went" moved the player nowhere, then the narrator placed them in a room the engine did not). Roles only. */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

type Priv = { presence: Map<string, string>; house: { player: { id: string } }; nameOf(id: string): string; livingIds(): string[] };

function start() {
  const rt = composeRuntime({ saveStore: new FileSaveStore(mkdtempSync(join(tmpdir(), "orw1181-"))), clock: new FakeClock() });
  const s = rt.registry.sandboxFor("pm1181").session;
  s.createCharacter({ playerName: "P", seed: 7 });
  (s as unknown as { live: { champagneCircle?: unknown } }).live.champagneCircle = undefined;
  const p = s as unknown as Priv;
  const others = p.livingIds().filter((id) => id !== p.house.player.id);
  // the turn's off-screen tick re-seats everyone on each noted message, so placements are applied AFTER noteMessage (in `say`)
  const plan: Array<[string, string]> = [];
  const put = (i: number, room: string) => { plan.push([others[i]!, room]); return p.nameOf(others[i]!).split(" ")[0]!; };
  s.movePlayer("living-room");
  planOf.set(s, { p, plan, others });
  return { s, p, put, others };
}
let n = 0;
const planOf = new WeakMap<object, { p: Priv; plan: Array<[string, string]>; others: string[] }>();
const say = (s: ReturnType<typeof start>["s"], text: string) => {
  s.noteMessage({ messageId: `m${++n}` });
  const { p, plan, others } = planOf.get(s)!;
  others.forEach((id) => p.presence.set(id, "bedroom-c")); // everyone else far away behind a closed door, so only the placed one is sighted
  plan.forEach(([id, room]) => p.presence.set(id, room));
  return s.resolvePlayerMove({ text });
};

describe("ORW-1181 plain named-target walks commit a move", () => {
  it.each(["walk with NAME", "lets go NAME", "let's go NAME", "go join NAME", "Yeah lets go NAME", "I go join NAME", "sure I'll walk with NAME!"])("%s walks to the room the sighted houseguest is in", (tpl) => {
    const { s, put } = start();
    const first = put(0, "kitchen");
    expect(say(s, tpl.replace("NAME", first)).playerMove).toMatchObject({ from: "living-room", to: "kitchen" });
    expect(s.whereabouts()!.room).toBe("kitchen");
  });
  it("a houseguest in the player's own room: no move, no refusal", () => {
    const { s, put } = start();
    const first = put(0, "living-room");
    expect(say(s, `go join ${first}`).playerMove ?? null).toBeNull();
    expect(s.whereabouts()!.room).toBe("living-room");
  });
  it("hedged or future phrasing still moves nothing", () => {
    const { s, put } = start();
    const first = put(0, "kitchen");
    for (const t of ["go join the alliance", "I go join in", "go with the plan", "I go with the flow", "walk with the group", "I walk with them", `maybe I will join ${first} later`, `should I walk with ${first}?`, `I won't go join ${first}`]) expect(say(s, t).playerMove ?? null).toBeNull();
    expect(s.whereabouts()!.room).toBe("living-room");
  });
  it("true refusals stay: an unknown name and an unseen houseguest (closed bedroom) move nothing", () => {
    const { s, put } = start();
    const first = put(0, "bedroom-a");
    expect(say(s, "go join Zzyzx").playerMove ?? null).toBeNull();
    expect(say(s, `go join ${first}`).playerMove ?? null).toBeNull();
    expect(s.whereabouts()!.room).toBe("living-room");
  });
});
