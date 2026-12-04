# tests/realpath/ — tests that go through the real path

A card that says its feature must be proven "through the real path" keeps that test here (ORW-758, part A5).

A real-path test reaches the state it checks **by playing the game**, the way a person and the front end do:
it builds a game with `tests/support/sandbox.ts` or `GameSessionRegistry`, then drives it only through the
session / MCP API (`createCharacter`, `advanceGame`, `submitDecision`, `recordInteraction`, `noteMessage`,
`turnIn`, the player tools such as `surfaceInformationTo({...})` and `diaryRoom`, or `McpServer.callTool`).
It may read anything (`s.snapshot().live.week` inside an `expect`), pick seeds, and switch feature flags.
It never writes hidden or engine state by hand. If the test needs a state it cannot reach by playing, it is
not a real-path test and belongs in `tests/unit/`.

Why: a card marked Done on a test that sets the state directly proves the code works on a state the game
may never produce. Fifteen cards were once closed that way.

## What the guard forbids

`tests/unit/realPathGuard.test.ts` reads every `.ts` file here (and the heavy played-season files
`tests/uat/realPath*.test.ts`, which stay in the heavy lane for their run time) and fails, naming
`file:line`, on any of these (comments and string contents are ignored):

| Rule | Example it catches |
|---|---|
| `live-assign` | `s.live.week = 3`, `live(s).beliefs ??= {}`, `(s as any).live.pending = undefined` |
| `live-incdec` | `core.live.week++` |
| `live-mutator` | `s.live.evictionOrder.push(...)`, `live(s).bonds.set(...)` |
| `live-delete` | `delete s.live.pending` |
| `object-assign-state` | `Object.assign(s.live, {...})`, `Object.assign(rel.edge(a, b), {...})` |
| `edge-write` | `rel.edge(a, b).trust = 0.9` |
| `relationship-writer` | `rel.applyImpactDirected(...)`, `relationships.load(...)` |
| `knowledge-writer` | `knowledge.seedBelief(...)`, `knowledge.surfaceInformationTo(...)`, `addSuspicion`, `transmitGossip`, `recordDiaryRoom` |
| `vault-writer` | `vault.writeHidden(...)`, `replaceHidden(...)` |
| `event-writer` | `events.record(...)`, `restoreRecord(...)` |
| `soul-writer` | `recordToSoul(...)`, a store `load(...)` of a hand-made snapshot |
| `admin-override` | `applyOverride(...)` |
| `sandbox-planter` | the sandbox helpers that plant content (`addConfessional`, `surfaceHiddenFactToPlayer`, ...) |
| `planting-helper` | importing a support module that sets state (`liveSentinelPlanting`, `favorsSeam`, `triadsSeam`, `longNightDriver`, `vaultSentinelAnnouncementsHarness`, `dayTwoMorning`, `napWorld`) |

**As shipped (ORW-827).** Every file here runs the game at its deploy defaults: the unit-lane setup file
(`tests/support/premiereTestDefault.ts`) leaves `tests/realpath` like the heavy lanes, so the premiere entrances and the bedtime gate are on.
Turning a switch OFF (`set...Enabled(false)`, `process.env.ORWELL_* = "0"`) needs a reason the guard can see, on that line or the line above:
`// not as shipped: <why>` (the guard's `flag-off-unstated` rule). Unsetting a variable returns it to its default and is allowed.

Allowed: reads, seeds, feature flags (`set...Enabled(`, `process.env.ORWELL_* =`, admin `configure` knobs),
the session / MCP calls above, infrastructure resets (`resetSaveSyncLimiterForTests`, `setStallTimerForTests`),
and fake front-end providers (an LLM or image stub).

The guard is a line-level text check, so an alias (`const L = s.live; L.week = 1`) or editing a snapshot
and restoring it escapes it. Reviewers still read the test. There is no escape hatch in the guard.

`playedSeason.ts` holds the shared stop (ORW-810): `playUntil(seed, stopWhen)` plays a season with the scripted talking player
(`tests/support/whatFired/player.ts`) on the production runtime, at the deploy defaults (the premiere entrances and the bedtime gate on), and stops
at the first message where `stopWhen` (a pure read) holds; the test then acts through the player's MCP channel (`at.call(...)`). A test that
needs more than about a minute of play goes to the heavy lane (`tests/uat/realPath*.test.ts`) instead.

## Seeds and sandbox names (ORW-852)

A played game is fixed by its seed AND its sandbox name: the name keys the player-action stream and the off-screen tick, so the same seed under
another name is another season (ORW-841). Pin both. Every played-season driver takes the name next to the seed (`user:` in `playUntil`, `playSeason`,
`playedGame` and `playMixGame` options; the third argument of `bootNatural`), and a name is fixed: never random, time-based, or a counter that moves
with test order. The guard's `sandbox-unpinned` and `sandbox-unfixed` rules enforce it.

The folder decides two shipped flags (the premiere entrances and the bedtime gate; `tests/support/premiereTestDefault.ts`): on in `tests/realpath`,
`tests/uat`, `tests/property` and `tests/calibration`, off everywhere else. Either one changes the season, so search for a seed from the folder that
will run the test (or from `tests/realpath`), never from a scratch folder, and pin the sandbox name you searched with.

## Pick the seed, don't pin it (ORW-880)

A test that needs the game to reach some state (a jealous night, a week-2 house with a close and a distant friend, a refused deal) does not hard-pin the
seed that happened to get there: every gameplay change moved those, and each move meant a hand search and a re-pin. It scans instead, with
`tests/support/firstSeedWhere.ts`:

- `firstStop(stopWhen, wfScan(hint))` (async, in `playedSeason.ts`): play seeds in a fixed order (the hint first, then 1..12, each in the sandbox
  `wf-<seed>`) and stop the first season that reaches `stopWhen`. `firstStops(n, ...)` returns the first `n` different seeds, for a claim checked on
  several games.
- `firstSeedWhere(reach, { from, to, hint, sandbox })` / `firstSeedWhereSync` for any driver: `reach(seed, sandbox)` plays the seed in that sandbox and
  returns the stopped game, or `undefined` when the precondition is false there. A driver whose season never gets there throws `NotReached`, which
  also moves on; any other error fails the test.

It stays deterministic (the same code picks the same seed every run) and fails loudly, naming the range and why each seed missed, when no seed in range
qualifies. When the hint stops qualifying, a warning names the seed that does: update the hint.

The rule that keeps it honest: **the precondition is what `reach` checks, the claim is what the test asserts.** Move every "the seed's house has X"
check into the precondition. A claim that must hold on the game found stays an assertion: in the precondition, a broken feature would just pick another
seed. (A "the feature fires at all in a played season" claim may be the precondition: the scan then fails, naming every seed, when no seed in range
shows it.) The guard counts a scan as pinned when it names each seed's sandbox (`sandbox: (seed) => ...`, fixed) or passes `wfScan(...)`.

## Never re-hint: build the moment, or let CI index the seed (ORW-1198)

Every gameplay merge moves which seeds reach which moment, and open PRs went red by sitting, each re-hinting the same files and then conflicting. Two rules replace re-hinting:

- **Build the moment when the player can.** If the precondition is something the player does (asks for a private word, proposes a deal, walks somewhere), the test plays ONE
  season and the player keeps acting until the moment is there: a yes that falls short of the precondition (the houseguest then refuses the deal, a roommate is asleep) ends with
  the player walking out and the same season going on (`realPathTalkAlone`'s `playOne({ accept, allAwake })` and `survey`). A season has dozens of such moments, so a gameplay
  change no longer removes the only one. The scan then has no hint (`wfScan([], what)`); it only steps past a season where the player leaves the house early.
- **Otherwise CI indexes the seed.** A moment only the houseguests make (a unanimous count, a re-told claim) keeps its scan. When a scan finds no seed, it logs a miss
  (`ORWELL_SEED_MISS_LOG`); `ci/seed-scan-rescue.mjs` probes that scan on the PR's own code, one seed per check, several processes at once, over 1..60 (`PROBE_TO`), writes a seed index
  and re-runs the leg against it. The same runs on every merge to main (`seed-catalog-nightly.yml`, now also on push), which fails if no seed reaches a moment. A scan that no seed
  in 1..60 reaches fails naming the moment as gone: that is a behaviour change, not a hint to edit. Locally: run with `ORWELL_SEED_MISS_LOG=<file>`, then
  `node ci/seed-scan-rescue.mjs --misses <file> -- <the same command>`.

Hints already in files stay as a fallback; a PR does not edit them.

Not every seed is a scan: a regression test for the seed that used to break (`realPathAdvanceRefused`), a claim checked on a fixed sample of seeds with
no precondition (`waitUntilClock`, `orw691BadSleep`, `realPathApproachBrake`'s three games), and the few heavy seasons not yet moved
(`realPathPlayerEvicted`, `realPathRetroLeftovers`) keep their seeds.

Roles only in tests (HOH, nominee, NPC, player), never names.
