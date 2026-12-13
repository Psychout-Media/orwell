import { describe, it, expect, afterEach } from "vitest";
import { readFileSync } from "node:fs";
import type { AddressInfo } from "node:net";
import { createHttpMcpServer, toolNameTag } from "../../src/adapters/mcp/HttpMcpServer";
import type { McpServer } from "../../src/adapters/mcp/McpServer";
import { StallTimer, setStallTimerForTests, stallTimer } from "../../src/adapters/stallTiming";

/**
 * ORW-1594: a played turn saw one engine call (pipelineCast) and the two reads behind it all take about 278 s, measured by the
 * front end. These tests pin what the engine itself can say about such a call: how long it waited behind the same user's
 * earlier calls (`queueMs`) and how long it ran (`dispatchMs`), with the tool name. Roles only; fake tools, no game.
 */

const original = stallTimer;
afterEach(() => setStallTimerForTests(original));

async function withServer(resolve: (channel: "player" | "admin", user: string) => McpServer, fn: (base: string) => Promise<void>): Promise<void> {
  const server = createHttpMcpServer({ resolve });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", () => r()));
  try {
    await fn(`http://127.0.0.1:${(server.address() as AddressInfo).port}`);
  } finally {
    await new Promise<void>((r) => server.close(() => r()));
  }
}

/** A fake engine: `pipelineCast` holds for `slowMs` (standing in for a call that does not finish), every other tool answers at once. */
function fakeEngine(slowMs: number): McpServer {
  return {
    listTools: () => [],
    callTool: async (name: string) => {
      if (name === "pipelineCast") await new Promise((r) => setTimeout(r, slowMs));
      return { ok: true };
    },
  } as unknown as McpServer;
}

const call = (base: string, user: string, name: string): Promise<Response> =>
  fetch(`${base}/player/call`, { method: "POST", headers: { "x-orwell-user": user }, body: JSON.stringify({ name }) });

function field(line: string, key: string): number {
  const m = line.match(new RegExp(`\\b${key}=(\\d+)`));
  return m ? Number(m[1]) : NaN;
}

describe("ORW-1594 engine call timing", () => {
  it("a read queued behind the same user's slow call logs the wait as queue time, and the slow call logs its own run time", async () => {
    const lines: string[] = [];
    setStallTimerForTests(new StallTimer((l) => lines.push(l), () => performance.now(), () => 100));
    await withServer(() => fakeEngine(300), async (base) => {
      const slow = call(base, "player-a", "pipelineCast");
      await new Promise((r) => setTimeout(r, 20)); // the slow call is in the queue first
      const [a, b] = await Promise.all([slow, call(base, "player-a", "getGameState")]);
      expect(a.status).toBe(200);
      expect(b.status).toBe(200);
    });
    const slowLine = lines.find((l) => l.includes("tool=pipelineCast"));
    const readLine = lines.find((l) => l.includes("tool=getGameState"));
    expect(slowLine).toMatch(/^\[orwell\] SLOW step=tool\.call tool=pipelineCast ms=\d+ queueMs=\d+ dispatchMs=\d+$/);
    expect(field(slowLine!, "dispatchMs")).toBeGreaterThanOrEqual(250);
    expect(field(slowLine!, "queueMs")).toBeLessThan(100);
    // The head-of-line block, as the engine sees it: the read itself is instant, its time is the wait.
    expect(readLine).toBeDefined();
    expect(field(readLine!, "queueMs")).toBeGreaterThanOrEqual(200);
    expect(field(readLine!, "dispatchMs")).toBeLessThan(100);
    expect(stallTimer.snapshot()["tool.call"]).toMatchObject({ count: 2, slow: 2 });
  });

  it("another user's read is not held by that slow call (per-user queues)", async () => {
    const lines: string[] = [];
    setStallTimerForTests(new StallTimer((l) => lines.push(l), () => performance.now(), () => 100));
    await withServer(() => fakeEngine(300), async (base) => {
      const slow = call(base, "player-a", "pipelineCast");
      await new Promise((r) => setTimeout(r, 20));
      const t0 = performance.now();
      const other = await call(base, "player-b", "getGameState");
      expect(other.status).toBe(200);
      expect(performance.now() - t0).toBeLessThan(200);
      await slow;
    });
    expect(lines.some((l) => l.includes("tool=getGameState"))).toBe(false);
    expect(stallTimer.snapshot()["tool.call"]).toMatchObject({ count: 2, slow: 1 });
  });

  it("a fast call is counted but writes no line", async () => {
    const lines: string[] = [];
    setStallTimerForTests(new StallTimer((l) => lines.push(l), () => performance.now(), () => 100));
    await withServer(() => fakeEngine(0), async (base) => {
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
