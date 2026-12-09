import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import { untrueRecapLines } from "../support/recapTextTruth";

/** ORW-1559: the day in review states only what could be seen. No reading of the relationship, no record that was not a talk, no silently cut arrivals or toasts. Roles only. */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

function setup(user: string) {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const sb = new GameSessionRegistry().sandboxFor(user);
  const s = sb.session as any;
  s.createCharacter({ playerName: "P", seed: 11 });
  const npcs: string[] = s.livingIds().filter((id: string) => id !== PLAYER);
  const name = (id: string): string => s.nameOf(id);
  const room = (ids: string[]) => sb.commands.setPresenceProvider(() => new Map([PLAYER, ...ids].map((id) => [id, "kitchen"])) as never);
  sb.commands.setAwakeProvider(() => null);
  sb.commands.setZoneProvider(() => undefined);
  const digest = (): Array<{ kind: string; text: string; eventCursor: string[] }> => s.turnIn().dailyRecap?.digest ?? [];
  return { sb, s, npcs, name, room, digest };
}

describe("ORW-1559 - the recap states only observable facts", () => {
  it("a talk is who took part and who started it, never how it went", () => {
    const { sb, npcs, name, room, digest } = setup("recap-1559-kinds");
    const [a, b, c, d, e] = npcs as [string, string, string, string, string];
    const say = (initiator: string, who: string, kind: string) => {
      room([who]);
      sb.commands.recordInteraction({ initiator, witnessSet: [PLAYER, who], content: "a scene", kind } as never);
    };
    say(PLAYER, a, "bonding");
    say(PLAYER, a, "bonding"); // two records of one pairing are one line, with no record count
    say(PLAYER, b, "conflict");
    say(PLAYER, c, "strategy");
    say(PLAYER, d, "gossip");
    say(e, e, "showmance");
    const lines = digest();
    const truth = (l: any[]) => untrueRecapLines(l, sb.engine.events.queryAll() as never, name);
    expect(truth(lines)).toEqual([]);
    // the check itself reads the words: a reading of the relationship, or a partner the record does not carry, is caught
    const first = lines.find((x) => x.kind === "talk")!;
    expect(truth([{ ...first, text: `You grew closer to ${name(a)}` }])).toHaveLength(1);
    expect(truth([{ ...first, text: `You talked with ${name(a)} and ${name(b)}` }])).toHaveLength(1);
    const talks = lines.filter((x) => x.kind !== "bed");
    expect(talks.map((x) => x.kind)).toEqual(["talk", "talk", "talk", "talk", "talk"]);
    expect(talks.map((x) => x.text)).toEqual([...[a, b, c, d].map((x) => `You talked with ${name(x)}`), `${name(e)} came to talk with you`]);
  });

  it("a record that names no houseguest (the others only heard it) is not a talk; bystanders are never named as partners", () => {
    const { sb, npcs, name, room, digest } = setup("recap-1559-floor");
    const [a, b, c] = npcs as [string, string, string];
    room([a, b, c]);
    sb.commands.recordInteraction({ initiator: PLAYER, witnessSet: [], content: "Scene (auto-recorded): the player said something to the room" } as never);
    expect(digest().filter((x) => x.kind === "talk")).toEqual([]);
    sb.commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, a], content: "a quiet word", kind: "bonding" } as never);
    expect(digest().filter((x) => x.kind === "talk").map((x) => x.text)).toEqual([`You talked with ${name(a)}`]);
  });

  it("every witnessed arrival and every toast speaker is listed", () => {
    const { s, npcs, name, digest } = setup("recap-1559-premiere");
    const orig = s.record;
    const mk = (i: number, type: string, content: string) => ({ id: `x:${i}`, ts: 9000 + i, type, initiator: PLAYER, witnessSet: [PLAYER, ...npcs], hidden: false, content });
    const extra = [...npcs.map((id, i) => mk(i, "premiere-entrance", `${name(id)} arrives`)), ...npcs.map((id, i) => mk(100 + i, "toast-speech", `${name(id)} gives a toast`))];
    s.setRecordProviders({ events: () => [...orig.events(), ...extra], hidden: orig.hidden });
    const lines = digest();
    expect(npcs.length).toBeGreaterThan(10);
    expect(lines.filter((x) => x.kind === "arrival").map((x) => x.text)).toEqual(npcs.map((id) => `${name(id)} arrives`));
    const toast = lines.find((x) => x.kind === "toast")!.text;
    for (const id of npcs) expect(toast).toContain(name(id));
  });
});
