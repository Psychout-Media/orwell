// ORW-1329 (TC-7.5): a rule added to (or edited in) the storyteller's instructions comes with the test that proves it changes behaviour, or it is not added.
// Pure functions, no dependencies (they run before `npm ci`). The rule text is BASE_GAME_MASTER_PROMPT in src/engine/momentPrompts.ts. Every line already in it when this check landed is
// fingerprinted in ci/narrator_rules_baseline.json (TC-7.3 reviews those later); a NEW or EDITED line must be covered by an entry in ci/narrator_rules_manifest.json:
//   { "id": "ORW-nnnn", "rule": "<the exact rule text, at least 20 characters, found inside one added line>", "test": "tests/unit/xxx.test.ts" }
// and `node ci/verify_narrator_rule_tests.mjs` proves each listed test FAILS with the rule removed.
import { createHash } from "node:crypto";
import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";

export const RULES_FILE = "src/engine/momentPrompts.ts";
const START = "export const BASE_GAME_MASTER_PROMPT = [";
const MIN_RULE = 20;

/** The string-literal lines of the BASE_GAME_MASTER_PROMPT array, decoded (the text the narrator is sent). */
export function ruleLines(src) {
  const a = src.indexOf(START);
  if (a < 0) throw new Error(`${START} not found`);
  const b = src.indexOf("].join(", a);
  if (b < 0) throw new Error("the end of the rule array was not found");
  const out = [];
  for (const raw of src.slice(a + START.length, b).split("\n")) {
    const t = raw.trim();
    if (!t.startsWith('"')) continue; // a comment or a spread, not a rule line
    const m = /^("(?:[^"\\]|\\.)*")\s*,?\s*(?:\/\/.*)?$/.exec(t);
    if (!m) throw new Error(`cannot read a rule line: ${t.slice(0, 80)}`);
    out.push(JSON.parse(m[1]));
  }
  return out;
}

export const fingerprint = (line) => createHash("sha1").update(line.trim()).digest("hex").slice(0, 12);

/** Errors for: a line that is neither baseline nor covered; a manifest entry whose rule is not in the text, is too short, or has no test file. */
export function checkRules(lines, baseline, manifest, fileExists = () => true) {
  const errors = [];
  const base = new Set(baseline);
  const entries = Array.isArray(manifest) ? manifest : [];
  for (const line of lines) {
    if (!line.trim() || base.has(fingerprint(line))) continue;
    if (!entries.some((e) => typeof e.rule === "string" && e.rule.length >= MIN_RULE && line.includes(e.rule))) {
      errors.push(`narrator rule line has no test in ci/narrator_rules_manifest.json (TC-7.5): ${JSON.stringify(line.slice(0, 100))}`);
    }
  }
  for (const e of entries) {
    if (!e.id || !e.test) errors.push(`manifest entry needs an id and a test: ${JSON.stringify(e).slice(0, 80)}`);
    else if (typeof e.rule !== "string" || e.rule.length < MIN_RULE) errors.push(`manifest entry ${e.id}: the rule text must be at least ${MIN_RULE} characters`);
    else if (!lines.some((l) => l.includes(e.rule))) errors.push(`manifest entry ${e.id}: its rule text is not in ${RULES_FILE} (stale entry: remove it)`);
    else if (!fileExists(e.test)) errors.push(`manifest entry ${e.id}: test file ${e.test} does not exist`);
  }
  return errors;
}

/** The source with the rule text taken out of the line that holds it (the whole line goes when nothing else is on it). */
export function withoutRule(src, rule) {
  const a = src.indexOf(START), b = src.indexOf("].join(", a);
  const body = src.slice(a, b).split("\n");
  let hit = false;
  const kept = body.filter((raw) => {
    const t = raw.trim();
    if (!t.startsWith('"')) return true;
    let text;
    try { text = JSON.parse(/^("(?:[^"\\]|\\.)*")/.exec(t)[1]); } catch { return true; }
    if (!text.includes(rule)) return true;
    hit = true;
    return false;
  });
  if (!hit) throw new Error("rule text not found in a single line");
  return src.slice(0, a) + kept.join("\n") + src.slice(b);
}

export function loadRepo(root) {
  const src = readFileSync(join(root, RULES_FILE), "utf8");
  const baseline = JSON.parse(readFileSync(join(root, "ci", "narrator_rules_baseline.json"), "utf8")).lines;
  const manifest = JSON.parse(readFileSync(join(root, "ci", "narrator_rules_manifest.json"), "utf8")).entries;
  return { src, baseline, manifest };
}

export function checkRepo(root) {
  const { src, baseline, manifest } = loadRepo(root);
  return checkRules(ruleLines(src), baseline, manifest, (p) => existsSync(join(root, p)));
}
