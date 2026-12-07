Feature: 0070 — off-screen society texture: how an overheard scene sounded
  A model writes short, nameless "how it sounded" lines for a fixed set of tones through an FE-driven write-back. The engine keeps them and
  attaches one to a real overhear of a hidden off-screen scene, and it goes with that fact if the holder passes it on. The writer is asked the
  same thing whatever happened off screen, so nothing about a hidden scene crosses to it, and a line reaches a person only by that pathway.
  The engine keeps the whole closed set. With no model, an overhear simply carries no sound line.

  # HARD: roles only, no names.

  Scenario: the writer is asked about fixed tones, never about a scene
    Given a live game with off-screen scenes recorded this tick
    When the sound-line requests are read over the player channel
    Then the requests are the fixed tones, naming no scene, person, room or day
    When sound lines are written back over the channel
    Then the write-back is accepted and nothing more is asked for

  Scenario: a written line reaches the player only through an overhear
    Given a live game with off-screen scenes recorded this tick
    When sound lines are written back over the channel
    Then no player or admin surface shows a written line before an overhear
    When the player overhears one of those scenes
    Then the narrator is told how it sounded and never the hidden line

  Scenario: the write-back carries sound lines only
    Given a live game with off-screen scenes recorded this tick
    When a write-back attempts to name a scene, set a witness, flip the hidden flag, or carry a relationship number
    Then the write-back is refused at the channel boundary
    And no event is created or changed and no line is kept

  Scenario: open/closed non-collapse — sound lines change no outcome
    Given two identical seeded games
    When one advances off-screen ticks with no sound lines
    And the other advances the same ticks with sound lines written
    Then both games produce the byte-identical seeded relationship fold
    And only how an overhear sounded differs between them

  Scenario: fail-soft
    Given a live game with off-screen scenes recorded this tick
    When the writer fails or no model is configured
    Then an overhear carries no sound line and the game advance is unaffected
