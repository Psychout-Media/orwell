import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { seedScanReversed } from "../support/firstSeedWhere";
import { withStartedWith } from "../../src/engine/choreFeud";

/**
 * ORW-1611 (Coordinator ruling): a chore feud's subject is fixed when it forms; a later real clash between the pair in front of the player (a witnessed, non-hidden conflict or betrayal that is
 * not a chore spat) re-aims it, once per clash, and the old subject is kept to be voiced ("it started with ..."). Played seasons through the real orchestrator; roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
/** appends an event to what the session's record reads back (the record's own list is a copy) */
function addEvent(sess: Any, e: Any): void {
  if (!sess.record.__extra) {
    const orig = sess.record.events.bind(sess.record);
    sess.record.__extra = [];
    sess.record.events = () => [...orig(), ...sess.record.__extra];
  }
  sess.record.__extra.push(e);
}
// ORW-1645: the scan honours ORWELL_SEED_SCAN_REVERSE, so the reversed nightly checks this file too.
const SEEDS = ((order: number[]) => (seedScanReversed() ? [...order].reverse() : order))([2, 8, 11, 3, 5, 1, 4, 6, 7, 9, 10, 12]); // ORW-1681: the seed that reaches it (2) is tried first; the four before it were played and thrown away (190 s). Same twelve seeds, only the order moved
const BOUND = SEEDS.length;

describe("a later clash re-aims a chore feud, once per clash (ORW-1611)", () => {
  it("says it started with the old subject only as a fact, and never twice", () => {
    expect(withStartedWith("the conflict they already had", "the dishes")).toBe("the conflict they already had, which started with the dishes");
    expect(withStartedWith("the dishes", undefined)).toBe("the dishes");
  });

  it("on played seasons a feud that formed on routines is re-aimed by a later clash; a second clash re-aims again, the same one does not, a chore spat never does", async () => {
    let tried = 0;
    let found: { sess: Any; key: string } | undefined;
    for (const seed of SEEDS) {
      tried++;
      let sess: Any;
      await playMixGame(seed, 2500, { advanceEvery: 6, stopAtWeek: 8, onStep: (s) => { sess = s; } });
      const hit = Object.entries((sess.live.choreFeuds ?? {}) as Record<string, Any>).find(([, r]) => r.startedWith !== undefined && r.fromHistory);
      if (hit) { found = { sess, key: hit[0] }; break; }
    }
    expect(found, `never reached: a feud that formed first and was clashed over later, in ${tried} of ${BOUND} seasons (bound ${BOUND})`).toBeDefined();
    const { sess, key } = found!;
    sess.choreFeudSubject(key, "kitchen", "evening", 1); // ORW-702: settle the feud onto the newest clash on record first (a season can hold a later real clash than the one it formed on); the checks below are about what happens from there
    const rec = sess.live.choreFeuds[key] as Any;
    const [a, b] = key.split("|");
    const events = sess.record.events() as Any[];
    const clash = events.find((e) => e.id === rec.clashId);
    expect(clash, "the clash it is aimed at is on record").toBeDefined();
    expect(clash.hidden).toBeFalsy();
    expect(clash.witnessSet).toEqual(expect.arrayContaining([a, b]));
    expect(["conflict", "betrayal"]).toContain(clash.interactionKind ?? clash.type);
    expect(rec.subject).toContain("they already had");
    expect(rec.startedWith, "the old subject is kept").toBeTruthy();
    expect(rec.startedWith).not.toBe(rec.subject);
    expect(rec.n, "the clash count is never lost").toBeGreaterThan(0);

    // the same clash does not re-aim twice
    const started = rec.startedWith, aimed = rec.clashId;
    const say = () => sess.choreFeudSubject(key, "kitchen", "evening", 1) as string;
    const first = say();
    expect(say()).toBe(first);
    expect(rec.clashId).toBe(aimed);
    expect(rec.startedWith).toBe(started);
    expect(first).toContain(`which started with ${started}`);

    const ev = (id: string, extra: Any) => ({ id, ts: events.length + 1000, type: "conflict", initiator: a, witnessSet: [a, b], hidden: false, content: id, baseContent: id, ...extra });
    // control: another chore spat (a feud's own event) does not re-aim it
    addEvent(sess, ev("chore-spat-ctl", { feud: "recur", houseLife: { action: "chore-fight", place: "kitchen" } }));
    addEvent(sess, ev("chore-spat-ctl2", { houseLife: { action: "chore-fight", place: "kitchen" } }));
    say();
    expect(rec.clashId, "a chore spat never re-aims").toBe(aimed);
    // a hidden clash never counts either
    addEvent(sess, ev("hidden-ctl", { hidden: true }));
    say();
    expect(rec.clashId).toBe(aimed);
    // a second, later clash re-aims once more; the old subject stays the one it started with
    addEvent(sess, ev("second-clash", { interactionKind: "betrayal", houseLife: { place: "garden" } }));
    const after = say();
    expect(rec.clashId).toBe("second-clash");
    expect(after).toContain("the betrayal they already had in the garden");
    expect(rec.startedWith).toBe(started);
    expect(say()).toBe(after);
    expect(rec.clashId).toBe("second-clash");
  }, 1_800_000);

  it("a feud saved before the rule (no clashId) never re-aims: absent field = old behaviour", async () => {
    let sess: Any;
    await playMixGame(8, 600, { advanceEvery: 6, stopAtWeek: 2, onStep: (s) => { sess = s; } });
    const players = [...(sess.live.houseguests ?? [])];
    void players;
    const key = "a1|b1";
    sess.live.choreFeuds = { [key]: { n: 1, seen: 1, subject: "the dishes in the kitchen" } };
    addEvent(sess, { id: "old-clash", ts: 1, type: "conflict", initiator: "a1", witnessSet: ["a1", "b1"], hidden: false, content: "x", baseContent: "x" });
    expect(sess.choreFeudSubject(key, "kitchen", "evening", 1)).toBe("the dishes in the kitchen");
    expect(sess.live.choreFeuds[key].startedWith).toBeUndefined();
    expect(Object.keys(sess.live.choreFeuds[key]).sort()).toEqual(["n", "seen", "subject"]);
  }, 600_000);
});
