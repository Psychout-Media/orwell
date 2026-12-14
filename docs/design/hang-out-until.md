# "Hang out until X" - the safe fast-forward (`hangOut`)

PO ask (Ryne, 2026-11-04): the player can tell the narrator "hang out here and socialize until the competition starts, someone interrupts, I'm pulled, I observe anything noteworthy, etc." Under the ~5-in-game-minutes-per-message pace this is the safe way to pass time.

**Flag:** `ORWELL_HANGOUT=1` (default OFF; ships dark). Off, or the per-conversation clock off, or no game, or a decision pending => `{ ok:false, reason }` and ZERO state change (pinned by byte-identical snapshot tests).

**Engine (`src/engine/hangOut.ts` pure runner + `GameSessionAdapter.hangOut`):** up to 8 beats of 15-30 in-game minutes (side stream `hangout:<seed>:<call#>`, never the season spine). After every beat, fixed priority: (1) scheduled event due, (2) pulled (diary room / production, at most once per in-game day), (3) NPC approach (ranked by the existing `rankApproaches`, awake living NPCs only), (4) something observed in the player's eyeshot (overheard whisper / argument / someone moved - public presence only, names never ids), (5) bedtime (midnight, or sooner once the house has thinned to the player plus at most one awake NPC - the 20-24 block is prime social time; the player still owns their own bedtime). The beat is CLAMPED to the next event's hour, so it never fires or skips an event; the event itself then fires on the next normal pre-resolve (the FE runs the hang-out BEFORE the pre-resolve, so a due event fires the same turn).

**Recorded:** every call appends to `live.hangOutLog` (day, hour, beats, minutes, stopReason, public detail) and bumps `hangOutCount` (persisted; snapshot/restore keeps the stream aligned). The orchestrator runs one extra off-screen society tick per `SOCIETY_TICK_HOURS` spent (cap 3), and skips its own next per-conversation step once so the call is not double-billed.

**FE:** `maybe_hang_out` (`routes/chat_helpers.py`) recognises a wait-verb + until/for-a-while phrase, calls the engine lever (FE-driven: `INFRA_LEVERS`, not in the narrator prompt), and arms a one-turn steer carrying the engine's stop reason for the narrator to voice. Fail-open.

**Watched scenes (ORW-889):** a whisper or a row the player watched moves the two watched, both ways (strategy / conflict fold), sized by each holder's temperament and the pair's likeness; the souls and the bond record take it too. One person crossing the house folds nothing.

**Pace (ORW-889):** no fixed length, about 30 game minutes on average. In an open hang-out the awake company's temperament and likeness to the player stretch or cut each beat (`hangOutPace`, no rng draw); a stated wait keeps its own length. The `HANGOUT_*_P` chances were left alone: they end about 5% of calls.

**Interruptions mid-conversation (built; the former known gap):** NPC interruption mid-conversation is built: the desire-clock interruption (A8), walk-ins on a private talk (ORW-1523), and (ORW-1535 slice 1) one urgent, bold want breaking into a private word, at most once per talk and shown by the narrator. And (ORW-1603, slice 2) a houseguest bonded to the talk partner who reads the player as a danger to that bond may ask to take the partner away, once per talk and shown; the partner decides from their own reads of the two (the player may object, through askForPrivacy), and a refusal is noted in the asker's hidden read.
