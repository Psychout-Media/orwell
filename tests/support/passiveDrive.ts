import { endHeldNight } from "./heldNight";

/** A passive policy for a played test season: the first legal option everywhere, and a held night is slept through. */
export function passive(p: any): Record<string, unknown> {
  switch (p.kind) {
    case "nominations": return { kind: "nominations", choice: [p.options[0].id, p.options[1].id] };
    case "veto-decision": return p.options.some((o: any) => o.id === "player") ? { kind: "veto-decision", use: true, save: "player" } : { kind: "veto-decision", use: false };
    case "comp-intent": return { kind: "comp-intent", intent: "compete" };
    case "comp-round": return { kind: "comp-round", intent: "compete" };
    case "houseguests-choice": return { kind: "houseguests-choice", vote: p.options[0].id };
    case "replacement": return { kind: "replacement", replacement: p.options[0].id };
    case "eviction-vote": return { kind: "eviction-vote", vote: p.options[0].id };
    case "tie-break": return { kind: "tie-break", vote: p.options[0].id };
    case "secret-veto": return { kind: "secret-veto", use: false };
    default: return { kind: p.kind, vote: p.options?.[0]?.id };
  }
}
export async function drive(mcp: any, sess: any) {
  for (let k = 0; k < 40; k++) {
    const adv = (await mcp.callTool("advanceGame", {})) as any;
    if (adv?.held) await endHeldNight((n: string, a: any) => mcp.callTool(n, a), "r", undefined, { stopWhenDue: true });
    let pend = adv?.pending; let g = 0;
    while (pend && g++ < 12) { const sub = (await mcp.callTool("submitDecision", passive(pend)).catch(() => null)) as any; pend = sub?.pending; }
    if (!adv?.pending && !adv?.held) break;
  }
}

