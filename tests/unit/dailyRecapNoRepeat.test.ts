import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";

/**
 * The daily recap never tells the player yesterday's news again: a rumor line that the previous day's recap already carried is left out of today's, and the next eligible rumor (if any)
 * takes its place. The condition is built directly (no season seed): the same piece of house talk reaches the player's knowledge on two consecutive days. Roles only, invented lines.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

let n = 0;
function started() {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const sb = new GameSessionRegistry().sandboxFor(`recap-norepeat-${n++}`);
  const s = sb.session as any;
  s.createCharacter({ playerName: "P", seed: 6 });
  const others = (s.house.npcs as { id: string; name: string }[]).map((x) => x);
  let k = 0;
  const tell = (line: string, about: { id: string }) => {
    const content = `word in the house: ${line}`;
    const factId = `rn-${n}-${k++}`;
    sb.engine.knowledge.seedBelief(others[0]!.id, { content, factId, subject: about.id }, "witnessed");
    sb.engine.knowledge.surfaceInformationTo(PLAYER, { content, subject: about.id }, `told-by:${others[0]!.id}`);
    return content;
  };
  const close = (day: number) => s.buildRecapForDay(day) as { day: number; surfaced: string[] };
  return { s, others, tell, close };
}

describe("the daily recap does not repeat the previous day's rumor lines", () => {
  it("the same house talk on two consecutive days appears on the first day only", () => {
    const { s, others, tell, close } = started();
    const line = `${others[1]!.name} and ${others[2]!.name} seem unusually tight`;
    tell(line, others[1]!);
    const day1 = close(1);
    expect(day1.surfaced.join(" ")).toContain(line);
    tell(line, others[1]!); // ordinary play: the same talk is the top item again
    const day2 = close(2);
    expect(day2.surfaced.filter((l) => day1.surfaced.includes(l))).toEqual([]);
    expect(day2.surfaced.join(" ")).not.toContain(line);
    expect(s.dailyRecap().surfaced).toEqual(day2.surfaced); // no empty filler, the stored view is the same
  });

  it("with a second eligible item, that item takes the place of the repeat", () => {
    const { others, tell, close } = started();
    const a = `${others[1]!.name} and ${others[2]!.name} seem unusually tight`;
    const b = `${others[3]!.name} was in the Diary Room a long while`;
    tell(a, others[1]!);
    const day1 = close(1);
    tell(a, others[1]!);
    tell(b, others[3]!);
    const day2 = close(2);
    expect(day2.surfaced.join(" ")).toContain(b);
    expect(day2.surfaced.join(" ")).not.toContain(a);
    expect(day1.surfaced.join(" ")).toContain(a);
  });

  it("a rumor first told on day 2 still rides, and a repeat after a day with no rumors is allowed", () => {
    const { others, tell, close } = started();
    const a = `${others[1]!.name} and ${others[2]!.name} seem unusually tight`;
    const day1 = close(1);
    expect(day1.surfaced).toEqual([]);
    tell(a, others[1]!);
    const day2 = close(2);
    expect(day2.surfaced.join(" ")).toContain(a);
    const day3 = close(3); // nothing new: no heading, no filler
    expect(day3.surfaced).toEqual([]);
    tell(a, others[1]!); // day 2's recap is not the previous day any more
    expect(close(4).surfaced.join(" ")).toContain(a);
  });

  it("a save and reload between the two days does not bring the repeat back", () => {
    const { s, others, tell, close } = started();
    const line = `${others[1]!.name} and ${others[2]!.name} seem unusually tight`;
    tell(line, others[1]!);
    const day1 = close(1);
    const reloaded = new GameSessionAdapter();
    reloaded.restore(JSON.parse(JSON.stringify(s.snapshot())) as never);
    expect((reloaded as any).live.lastDailyRecap.surfaced).toEqual(day1.surfaced); // the memory is the stored recap
    (reloaded as any).playerKnowledgeReader = (s as any).playerKnowledgeReader;
    (reloaded as any).record = (s as any).record;
    tell(line, others[1]!);
    const day2 = (reloaded as any).buildRecapForDay(2) as { surfaced: string[] };
    expect(day2.surfaced.join(" ")).not.toContain(line);
  });
});
