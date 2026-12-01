# ORW-1206: stores that can carry state from one season into the next

**Incident (prod, 2026-12-01).** In the new season, the live player's save got event `evt:mcp:29`: "The player pulled Kai Torres aside for a one-on-one conversation". Kai Torres was a season 1 houseguest. The same line went into 11 new houseguests' `soul.memory`.

The cause was not the narrator's context. That chat already carried a `season_start` row (ORW-1051), and no model request in the new season contained the name. The cause was a scene fold. It was staged on season 1's last turn and settled on season 2's first game turn:

- `_auto_record_scene` and `plan_commit` stage folds in `fold_ledger._PENDING`, keyed by (owner, chat) with no season.
- `belt_state_persist` kept the fold across two front-end restarts.
- No season-reset listener cleared it.
- `_settle_pending_fold` sent it to `recordInteraction`.
- The engine checks the ids (`npc:11` exists in every season) but takes the text as given. It then copies that text into every witness's memory.

## How each store is scoped

**Unsafe before ORW-1206** marks a store that could carry state into a new season. Each one is fixed in this PR.

| Store | Scoping | Before | ORW-1206 | Test (`frontend/tests/`) |
|---|---|---|---|---|
| Staged scene folds (`fold_ledger._PENDING`, persisted in `orwell_belt_state.json`) | (owner, chat), no season | **Unsafe: the root cause** | Cleared on every season reset. A fold anchored above the chat's newest `season_start` row is dropped at settle, so the fix holds even if the reset ran with the services down. | `test_orw1206_season_leftovers.py` (reset, anchored, settle) |
| Deferred-fold retry queue (`chat_helpers._DEFERRED_FOLDS`) | owner | **Unsafe** | Cleared on reset (ORW-1206) | same file |
| Text that names people in an engine write (`recordInteraction`, `surfaceInformationTo`, off-screen texture, day summary) | none; the engine checked ids only | **Unsafe** | A roster guard on `orwell_engine._call` refuses a former houseguest who is not on the current roster. The refusal is logged as a RED soft-fail, and the model gets a corrective tool error. | `test_orw1206_season_leftovers.py` (b) |
| Chat rows fed to a model (`Session.get_context_messages`) | chat; `season_start` row | **Unsafe by default**: only callers that asked got the current season | The current season is the default. A fork opts out. | `..._current_season_by_default`, `test_orw718_new_season_context.py` |
| Pending season boundary (`_PENDING_SEASON_BOUNDARY`) | owner, in memory | **Unsafe across a restart** | Persisted in the belt state | `..._boundary_survives_a_restart` |
| Last-good roster cache (`orwell_routes._LAST_ROSTER`) | owner, 90 s | **Unsafe**: could serve the old cast | Cleared on reset | `..._roster_caches_clear_on_reset` |
| Scene-reconcile streak (names) and the competition-repeat ledger | owner, in memory | **Unsafe** | Cleared on reset | same |
| Portrait refs recorded by image-shown beats | id only (`npc_3` in every season) | **Unsafe**: no version, so a browser could show a cached old face | Every ref carries the cast epoch `?v=` (`portrait_ref` already did). Markdown accepts `?v=`. | `..._portrait_ref_changes_across_seasons` |
| Portrait files and epoch | user dir | Safe | The ops reset scrubs it. A new cast rotates the epoch by name. | `test_orwell_portraits.py` |
| Full-text index (`search_chats`) | chat; `season_start` row | Safe (ORW-1051) | none | `test_orw1051_season_boundary_paths.py` |
| Session-to-game binding (`orwell_game_session.json`) | user | Safe | The ops reset unbinds it (ORW-713). An in-app reset keeps the chat, and the boundary cuts it. | `test_orw713_*` |
| Engine saves: soul memory, gossip, deals, alliances, relationships, casting intake | per season (new save; the old one is archived, ORW-783) | Safe | The only way in was the FE write above. `scripts/ops/repair_orw1206_phantom_event.py` cleans a save that is already hit. | engine suites |
| Day summaries, recaps, week chapters (FE) | `current_season_rows` | Safe (ORW-1051) | Day summary write is now guarded | `test_orw1051_*` |
| Pacing, knowledge-wall, companions and show-brief stores | owner | Safe (ORW-231/202) | none | `test_orw231_season_reset_pacing.py` |
| `llm-io.jsonl`, the live I/O ring, token and sync ledgers | time / chat | Intentional: admin forensics and accounting, never in model context | none | none |
| Recent-seasons ledger | user, 6 seasons | Intentional: the cast avoid lists, and now the roster guard's word list | none | `test_orw508_recent_seasons.py` |
| RAG, memory MCP, `memories` table | user | Off in the game build. The memory and skill extractors now get the current season by default. | none | `test_casting_leak_gate.py` |

**The rule for any new store:** key it by season, or register a clearer on `orwell_engine.on_season_reset`. Anything that settles later must also check the chat's season boundary at the moment it settles.
