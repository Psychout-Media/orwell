/**
 * ORW-1476: the prompt check, TypeScript half. A prompt that contradicts itself ("never ... work gear" beside "Wearing a navy work shirt") is found from one
 * growing table of rules (`promptCheckRules.json`, mirrored byte for byte in frontend/src/prompt_check_rules.json; the Python half is
 * frontend/src/orwell_prompt_check.py and must agree with this one on tests/fixtures/orw1476_prompt_check_cases.json). A rule is a `ban` clause and what the
 * same prompt `ask`s for; a hit needs both and no `unless`; the fix narrows the ban so the specific request stands. Pure, deterministic, public text only.
 * The engine's photo prompt (`buildPortraitPrompt`) is assembled in this repo, so a test runs every card shape through `checkPrompt`.
 */
import table from "./promptCheckRules.json";

export interface PromptRule {
  code: string; scope: string; why: string; winner: string; ban: string; ask: string; unless?: string;
  fix: { replace?: Array<{ find: string; with: string }>; insert_before?: { find: string; text: string } };
}
export interface PromptHit { code: string; why: string; winner: string }

export const PROMPT_RULES = (table as unknown as { rules: PromptRule[] }).rules;

const rx = (p: string): RegExp => new RegExp(p, "i");
const esc = (s: string): string => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function ruleHits(r: PromptRule, text: string): boolean {
  if (!rx(r.ban).test(text) || !rx(r.ask).test(text)) return false;
  return !(r.unless !== undefined && rx(r.unless).test(text));
}

/** The contradictions in one assembled prompt (no repair). */
export function checkPrompt(text: string): PromptHit[] {
  return PROMPT_RULES.filter((r) => ruleHits(r, text)).map((r) => ({ code: r.code, why: r.why, winner: r.winner }));
}

function applyFix(text: string, fix: PromptRule["fix"]): string {
  let out = text;
  for (const rep of fix.replace ?? []) out = out.replace(new RegExp(esc(rep.find), "i"), () => rep.with);
  const ins = fix.insert_before;
  if (ins) {
    const m = rx(ins.find).exec(out);
    if (m) out = out.slice(0, m.index) + ins.text + out.slice(m.index);
  }
  return out;
}

/** The repaired prompt: each ban that hits is narrowed so the specific request stands (a few passes settle it). */
export function repairPrompt(text: string): string {
  let out = text;
  for (let i = 0; i < 3; i++) {
    let next = out;
    for (const r of PROMPT_RULES) if (ruleHits(r, out)) next = applyFix(next, r.fix);
    if (next === out) break;
    out = next;
  }
  return out;
}
