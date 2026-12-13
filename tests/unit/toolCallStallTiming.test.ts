import { describe, it, expect, afterEach } from "vitest";
import { readFileSync } from "node:fs";
import type { AddressInfo } from "node:net";
import { createHttpMcpServer, toolNameTag } from "../../src/adapters/mcp/HttpMcpServer";
import type { McpServer } from "../../src/adapters/mcp/McpServer";
import { StallTimer, setStallTimerForTests, stallTimer } from "../../src/adapters/stallTiming";

/**
 * ORW-1594: a played turn saw one engine call (pipelineCast) and the two reads behind it all take about 278 s, measured by the
 * front end. These tests pin what the engine itself can say about such a call: how long it waited behind the same user's
 * earlier calls (`queueMs`) and how long it ran (`dispatchMs`), with the tool name. Roles only; fake tools, no game. The
 * overlap is held by an explicit barrier and every duration comes from a hand-moved clock, so runner load cannot change a result.
 */

const original = stallTimer;
afterEach(() => setStallTimerForTests(original));

type Drainable = ReturnType<typeof createHttpMcpServer>;

async function withServer(
  resolve: (channel: "player" | "admin", user: string) => McpServer,
  fn: (base: string, server: Drainable) => Promise<void>,
  options: Parameters<typeof createHttpMcpServer>[1] = {},
): Promise<void> {
  const server = createHttpMcpServer({ resolve }, options);
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", () => r()));
  try {
    await fn(`http://127.0.0.1:${(server.address() as AddressInfo).port}`, server);
  } finally {
    await new Promise<void>((r) => server.close(() => r()));
  }
}

/** A fake engine whose `pipelineCast` signals when it starts and then holds until released; every other tool answers at once. */
function heldEngine(): { engine: McpServer; started: Promise<void>; release: () => void } {
  let markStarted!: () => void;
  let release!: () => void;
  const started = new Promise<void>((r) => { markStarted = r; });
  const gate = new Promise<void>((r) => { release = r; });
  const engine = {
    listTools: () => [],
    callTool: async (name: string) => {
      if (name === "pipelineCast") { markStarted(); await gate; }
      return { ok: true };
    },
  } as unknown as McpServer;
  return { engine, started, release };
}

/** A hand-moved clock: every duration in a line is exactly what the test set. */
function manualTimer(lines: string[]): { timer: StallTimer; set: (ms: number) => void } {
  let t = 0;
  return { timer: new StallTimer((l) => lines.push(l), () => t, () => 100), set: (ms) => { t = ms; } };
}

const call = (base: string, user: string, name: string): Promise<Response> =>
  fetch(`${base}/player/call`, { method: "POST", headers: { "x-orwell-user": user }, body: JSON.stringify({ name }) });

/** Wait on events, not on a duration, until the server holds `n` queued-or-running jobs. */
async function untilJobs(server: Drainable, n: number): Promise<void> {
  while (server.pendingDetail().jobs !== n) await new Promise((r) => setImmediate(r));
}

describe("ORW-1594 engine call timing", () => {
  it("a read queued behind the same user's slow call logs the wait as queue time, and the slow call logs its own run time", async () => {
    const lines: string[] = [];
    const clock = manualTimer(lines);
    setStallTimerForTests(clock.timer);
    const held = heldEngine();
    await withServer(() => held.engine, async (base, server) => {
      const slow = call(base, "player-a", "pipelineCast");
      await held.started; // the slow call is running
      clock.set(1000);
      const read = call(base, "player-a", "getGameState");
      await untilJobs(server, 2); // the read is queued behind it
      clock.set(5000);
      held.release();
      const [a, b] = await Promise.all([slow, read]);
      expect(a.status).toBe(200);
      expect(b.status).toBe(200);
    });
    expect(lines).toContain("[orwell] SLOW step=tool.call tool=pipelineCast ms=5000 bodyMs=0 queueMs=0 prepMs=0 dispatchMs=5000");
    // The head-of-line block, as the engine sees it: the read itself is instant, its time is the wait.
    expect(lines).toContain("[orwell] SLOW step=tool.call tool=getGameState ms=4000 bodyMs=0 queueMs=4000 prepMs=0 dispatchMs=0");
    const health = stallTimer.snapshot();
    expect(health["tool.call"]).toMatchObject({ count: 2, slow: 2 });
    expect(health["tool.call.queue"]).toMatchObject({ count: 2, slow: 1, maxMs: 4000, totalMs: 4000 });
    expect(health["tool.call.dispatch"]).toMatchObject({ count: 2, slow: 1, maxMs: 5000, totalMs: 5000 });
  });

  it("another user's read is answered while that slow call is still held (per-user queues)", async () => {
    const lines: string[] = [];
    setStallTimerForTests(manualTimer(lines).timer);
    const held = heldEngine();
    await withServer(() => held.engine, async (base) => {
      const slow = call(base, "player-a", "pipelineCast");
      await held.started;
      expect((await call(base, "player-b", "getGameState")).status).toBe(200); // answered before the release below
      held.release();
      expect((await slow).status).toBe(200);
    });
    expect(lines).toEqual([]);
    expect(stallTimer.snapshot()["tool.call"]).toMatchObject({ count: 2, slow: 0 });
  });

  it("a call refused while still queued is logged when the budget fires, with its tool name, and only once", async () => {
    const lines: string[] = [];
    const clock = manualTimer(lines);
    setStallTimerForTests(clock.timer);
    const held = heldEngine();
    const refusedLine = "[orwell] SLOW step=tool.call tool=getGameState ms=2000 bodyMs=0 queueMs=2000 prepMs=0 dispatchMs=0 refused=1";
    await withServer(() => held.engine, async (base, server) => {
      const slow = call(base, "player-a", "pipelineCast");
      await held.started;
      const pending = call(base, "player-a", "getGameState");
      await untilJobs(server, 2); // queued behind the held call
      clock.set(2000);
      expect((await pending).status).toBe(503); // the response budget answered it while it waited
      // The call ahead is still held (the queue never drained), yet the refused call already has its line.
      expect(lines).toContain(refusedLine);
      clock.set(9000);
      held.release();
      await slow;
      await untilJobs(server, 0); // the refused job has reached the head and been skipped
    }, { responseBudgetMs: 50 });
    expect(lines.filter((l) => l.includes("tool=getGameState"))).toEqual([refusedLine]);
  });

  it("time spent in the checks before the tool runs (the known-user save lookup) is its own phase", async () => {
    const lines: string[] = [];
    const clock = manualTimer(lines);
    setStallTimerForTests(clock.timer);
    // A known-user check that takes 3 s on the engine's clock, as a save lookup on a stalled disk would.
    const knownUser = (): boolean => { clock.set(3000); return true; };
    await withServer(() => heldEngine().engine, async (base) => {
      expect((await call(base, "player-a", "gameStatus")).status).toBe(200);
    }, { knownUser });
    expect(lines).toEqual(["[orwell] SLOW step=tool.call tool=gameStatus ms=3000 bodyMs=0 queueMs=0 prepMs=3000 dispatchMs=0"]);
    expect(stallTimer.snapshot()["tool.call.prep"]).toMatchObject({ count: 1, slow: 1, maxMs: 3000 });
  });

  it("a fast call is counted but writes no line", async () => {
    const lines: string[] = [];
    setStallTimerForTests(manualTimer(lines).timer);
    await withServer(() => heldEngine().engine, async (base) => {
      expect((await call(base, "player-a", "gameStatus")).status).toBe(200);
    });
    expect(lines).toEqual([]);
    expect(stallTimer.snapshot()["tool.call"]).toMatchObject({ count: 1, slow: 0 });
  });

  it("prints only plain identifiers as the tool name", () => {
    expect(toolNameTag("pipelineCast")).toBe("pipelineCast");
    expect(toolNameTag("get state")).toBe("other");
    expect(toolNameTag("x=1 ms=0")).toBe("other");
    expect(toolNameTag("a".repeat(65))).toBe("other");
  });

  it("no session tool returns a promise, so the per-user queue holds a read only while the call ahead runs on the thread", () => {
    // If a tool ever awaited I/O inside the queue, every read of that user would wait out the I/O (the head-of-line block this card
    // looked for). Today every GameSession method is synchronous: a long call there blocks the whole process, not just one queue.
    const port = readFileSync(new URL("../../src/ports/GameSession.ts", import.meta.url), "utf8");
    expect(port).not.toMatch(/Promise</);
    expect(port).not.toMatch(/\basync\s+\w+\s*\(/);
  });
});
