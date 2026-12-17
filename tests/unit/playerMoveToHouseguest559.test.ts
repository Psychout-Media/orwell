import { describe, it, expect, afterEach } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { composeRuntime } from "../../src/composition/runtime";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-559: "I go to <houseguest>" walks the player to the room that houseguest is in, when the player can see them; never otherwise. Roles only. */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

type Priv = { presence: Map<string, string>; house: { player: { id: string } }; nameOf(id: string): string; livingIds(): string[] };

function start() {
  const rt = composeRuntime({ saveStore: new FileSaveStore(mkdtempSync(join(tmpdir(), "orw559-"))), clock: new FakeClock() });
  const s = rt.registry.sandboxFor("pm559").session;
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
const say = (s: ReturnType<typeof start>["s"], text: string, who?: string) => {
  s.noteMessage({ messageId: `m${++n}` });
  const { p, plan, others } = planOf.get(s)!;
  others.forEach((id) => p.presence.set(id, "bedroom-c")); // everyone else far away behind a closed door, so only the placed one is sighted
  plan.forEach(([id, room]) => p.presence.set(id, room));
  return s.resolvePlayerMove({ text, ...(who !== undefined ? { search: { who }, decidedBy: "reading" as const } : {}) }); // ORW-1300: the reading names the houseguest by id
};

describe("go to a houseguest by name", () => {
  it("a sighted houseguest in a neighbouring open room: the player walks to that room", () => {
    const { s, put, others } = start();
    const first = put(0, "kitchen");
    const r = say(s, `I go to ${first}`, others[0]);
    expect(r.playerMove).toMatchObject({ from: "living-room", to: "kitchen" });
    expect(s.whereabouts()!.room).toBe("kitchen");
  });
  it("a houseguest already in the player's room: no move", () => {
    const { s, put, others } = start();
    const first = put(0, "living-room");
    expect(say(s, `I go to ${first}`, others[0]).playerMove ?? null).toBeNull();
  });
  it("a room still resolves as a room", () => {
    const { s, put } = start();
    put(0, "backyard");
    s.noteMessage({ messageId: `m${++n}` });
    expect(s.movePlayer("kitchen")).toBeTruthy();
    expect(s.whereabouts()!.room).toBe("kitchen");
  });
});
