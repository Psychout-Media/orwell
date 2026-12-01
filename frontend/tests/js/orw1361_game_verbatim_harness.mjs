// ORW-1361 harness: renders invented lines through the REAL markdown.js under Node with a minimal fake document.
// argv[2] = dir with a copy of static/js (ui.js import stubbed), argv[3] = "game" | "chat". Prints one JSON line.
const dir = process.argv[2];
const game = process.argv[3] === 'game';
const noop = () => {};
globalThis.window = globalThis;
globalThis.addEventListener = noop;
globalThis.document = {
  readyState: 'complete', addEventListener: noop,
  body: { hasAttribute: (n) => game && n === 'data-game-build', classList: { contains: () => false } },
  getElementById: () => null, querySelector: () => null,
};
globalThis.localStorage = { getItem: () => null, setItem: noop };
globalThis.MutationObserver = class { observe() {} };
const md = await import(dir + '/markdown.js');
const cases = JSON.parse(process.argv[4]);
const text = (h) => h.replace(/<[^>]*>/g, ' ').replace(/&amp;/g, '&').replace(/&#39;|&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim();
const out = { render: {}, persist: {}, watch: null };
for (const [k, t] of Object.entries(cases)) {
  const html = md.processWithThinking(t);
  out.render[k] = { text: text(html), folded: /thinking-section/.test(html), shown: md.extractThinkingBlocks(t).content };
  out.persist[k] = md.scrubMachineryForPersistence(t);
}
const w = md.createRestatementWatch();
const dup = '@[Dana] You said you would vote with me and now you are telling me you changed your mind.\n\n@[Kai] I did not change my mind.\n\n@[Dana] You said you would vote with me and now you are telling me something else entirely, Kai.';
out.watch = w(dup);
console.log(JSON.stringify(out));
