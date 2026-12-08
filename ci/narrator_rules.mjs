// ORW-1329 (TC-7.5): a rule added to (or edited in) the storyteller's instructions comes with the test that proves it changes behaviour, or it is not added.
// The rule text is BASE_GAME_MASTER_PROMPT and the other rule sections of src/engine/momentPrompts.ts, plus the narrator notes in the two front-end files (PY_FILES). Sections are found by NAME
// (SECTION_NAME), so a new one is covered without editing this file. Every line already there when this check landed is
// fingerprinted in ci/narrator_rules_baseline.json (TC-7.3 reviews those later); a NEW or EDITED line must be covered by an entry in ci/narrator_rules_manifest.json:
//   { "id": "ORW-nnnn", "rule": "<the exact rule text, at least 20 characters, found inside one added line>", "test": "tests/unit/xxx.test.ts or frontend/tests/test_xxx.py" }
// and `node ci/verify_narrator_rule_tests.mjs` proves each listed test FAILS with the rule removed. Needs `typescript` (after `npm ci`) and python3.
import { createHash } from "node:crypto";
import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { spawnSync } from "node:child_process";
import ts from "typescript";

export const RULES_FILE = "src/engine/momentPrompts.ts";
const START = "export const BASE_GAME_MASTER_PROMPT = [";
const MIN_RULE = 20;
export const PY_FILES = ["frontend/routes/chat_helpers.py", "frontend/src/agent_loop.py"];
/** A top-level name that holds narrator rule text. */
export const SECTION_NAME = "(_PROMPTS?|_RULE|_BLOCK|_FRAGMENT|_PASSAGES|_NOTE|_NUDGES?|_DIRECTIVE|_FRAMING)$|^_PREMIERE_NOTE_|^with\\w*Instruction$|^(EVICTION_BEFORE_RESULT_LINE|MEET_THE_CAST_LINE|meetTheCastLineFor|premiereEntrancesFragment|premiereClosedLines)$";
/** Named like a section, but not sent to the game's narrator. BASE_GAME_MASTER_PROMPT is read line by line by ruleLines. */
export const NOT_NARRATOR = ["BASE_GAME_MASTER_PROMPT", "PLAN_MODE_DIRECTIVE", "AGENT_SYSTEM_PROMPT"];

/** A line of a literal counts as rule text when it is a phrase: long enough to name in the manifest, and more than one word. */
const phrases = (texts) => texts.flatMap((t) => t.split("\n")).filter((l) => l.trim().length >= MIN_RULE && l.trim().includes(" "));

export function tsSections(src) {
  const sf = ts.createSourceFile("m.ts", src, ts.ScriptTarget.Latest, true);
  const name = new RegExp(SECTION_NAME);
  const out = [];
  for (const st of sf.statements) {
    const decls = ts.isVariableStatement(st) ? [...st.declarationList.declarations] : ts.isFunctionDeclaration(st) ? [st] : [];
    for (const d of decls) {
      const n = d.name && ts.isIdentifier(d.name) ? d.name.text : "";
      if (!n || NOT_NARRATOR.includes(n) || !name.test(n)) continue;
      const texts = [];
      const walk = (node) => {
        if (ts.isStringLiteralLike(node) || ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) texts.push(node.text);
        ts.forEachChild(node, walk);
      };
      walk(d);
      out.push({ name: n, start: d.getStart(sf), end: d.getEnd(), lines: phrases(texts) });
    }
  }
  return out;
}

export function pySections(root, files = PY_FILES) {
  const r = spawnSync("python3", [join(root, "ci", "narrator_rule_units.py"), SECTION_NAME, NOT_NARRATOR.join(","), ...files], { cwd: root, encoding: "utf8", maxBuffer: 1 << 25 });
  if (r.status !== 0) throw new Error(`ci/narrator_rule_units.py failed: ${r.stderr}`);
  return JSON.parse(r.stdout).map((s) => ({ ...s, lines: phrases(s.texts) }));
}

/** Every rule section outside the base prompt, in the engine and the front end. */
export function allSections(root) {
  return [...tsSections(readFileSync(join(root, RULES_FILE), "utf8")).map((s) => ({ ...s, file: RULES_FILE })), ...pySections(root)];
}

/** The source with the rule text deleted from one of the given sections (as written, or with its quotes and non-ASCII characters escaped). */
export function withoutSectionRule(src, sections, rule) {
  const quoted = JSON.stringify(rule).slice(1, -1);
  const ascii = quoted.replace(/[\u0080-\uffff]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`);
  for (const s of sections) {
    for (const form of [rule, quoted, ascii]) {
      const at = src.indexOf(form, s.start);
      if (at >= 0 && at + form.length <= s.end) return src.slice(0, at) + src.slice(at + form.length);
    }
  }
  throw new Error("rule text not found in a single literal of a rule section (copy it exactly as the source writes it)");
}

/** What to do about a line with no test. */
export const howToAdd = (line, where) => `add to "entries" in ci/narrator_rules_manifest.json: {"id": "ORW-<card>", "rule": ${JSON.stringify(line.trim().slice(0, 60))}, "test": "<a test of ${where} that fails without this text>"}. Only for a change that REMOVES rule text (no new rule): node ci/check_narrator_rules.mjs --write-baseline`;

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
export function checkRules(lines, baseline, manifest, fileExists = () => true, where = RULES_FILE) {
  const errors = [];
  const base = new Set(baseline);
  const entries = Array.isArray(manifest) ? manifest : [];
  for (const line of lines) {
    if (!line.trim() || base.has(fingerprint(line))) continue;
    if (!entries.some((e) => typeof e.rule === "string" && e.rule.length >= MIN_RULE && line.includes(e.rule))) {
      errors.push(`narrator rule line in ${where} has no test (TC-7.5): ${JSON.stringify(line.slice(0, 100))}. ${howToAdd(line, where)}`);
    }
  }
  for (const e of entries) {
    if (!e.id || !e.test) errors.push(`manifest entry needs an id and a test: ${JSON.stringify(e).slice(0, 80)}`);
    else if (typeof e.rule !== "string" || e.rule.length < MIN_RULE) errors.push(`manifest entry ${e.id}: the rule text must be at least ${MIN_RULE} characters`);
    else if (!lines.some((l) => l.includes(e.rule))) errors.push(`manifest entry ${e.id}: its rule text is not in ${where} (stale entry: remove it)`);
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
  const sections = allSections(root);
  const all = [...ruleLines(src), ...sections.flatMap((x) => x.lines)];
  const fileExists = (p) => existsSync(join(root, p));
  // The entries are checked once, against every guarded line; each line is then checked on its own, so the message names its file and section.
  const errors = checkRules(all, all.filter((l) => l.trim()).map(fingerprint), manifest, fileExists, "any narrator rule section");
  const lineOnly = (lines, where) => checkRules(lines, baseline, manifest, fileExists, where).filter((e) => e.startsWith("narrator rule line"));
  errors.push(...lineOnly(ruleLines(src), `${RULES_FILE} BASE_GAME_MASTER_PROMPT`));
  for (const x of sections) errors.push(...lineOnly(x.lines, `${x.file} ${x.name}`));
  return errors;
}
