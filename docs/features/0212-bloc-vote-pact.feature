# Feature 0212 - the bloc vote pact (ORW-1340). WIRED into the BDD gate (steps: features/step_definitions/bloc_vote_pact.steps.ts); on by default since 2026-12-09 (ORWELL_BLOC_PACT=0 turns it off). The calibration
# gates are a runner measurement (tests/calibration/blocPactReport.test.ts), so that scenario reads the recorded result. Roles only, never names.
Feature: The bloc vote pact
  Allies agree a vote target in a scene and vote it together, bound by personality and stakes.

  Scenario: Allies agree a target and a pact is recorded
    Given a detected bloc of three NPCs whose eviction vote is live this week
    When one member proposes a nominee as the target and the others accept
    Then a pact row records the members, the target and the week
    And no ally or enemy label is stored on any houseguest

  Scenario: A kept pact binds the vote
    Given a pact whose member's own keyed roll keeps it
    When the member casts their eviction vote
    Then the member votes the pact's target out
    And the why record names the pact rule

  Scenario: A broken pact is a betrayal the house can learn of
    Given a pact whose member's own keyed roll breaks it
    When the pact's votes are revealed
    Then the pact's other members fold a deal-broken memory and a trust drop
    And no ballot names its caster

  Scenario: Binding follows character and stakes
    Given two members of equal bond, one loyal and honest, one a schemer
    Then the loyal one keeps the pact more often over the same seeds

  Scenario: The player never learns the roster
    Given a pact formed in a scene the player was not in
    Then no view, tool result, narrator prompt or admin projection carries the pact row

  Scenario: Hard rules still bind
    Given a pact member who is the HOH, a nominee, or the player
    Then the pact never casts that member's ballot

  Scenario: The pact off is byte-identical
    Given the pact flag off
    Then a seeded season is byte-identical to main

  Scenario: Allies agree the pact in a house-life scene
    Given a bloc of three houseguests with ballots, and the eviction vote live
    When one member of the bloc counts the votes with the others in a scene
    Then a pact row records that member as the proposer, a nominee as the target and only members of the bloc

  Scenario: Only counting the votes together, in a played game, forms a scene pact
    Given the same bloc and the same vote, with nothing yet agreed
    When the same members talk about something other than votes, or the player is in the scene, or a houseguest without a ballot is
    Then no pact is agreed

  Scenario: The pact flag off forms no scene pact
    Given the same bloc and the same vote, with nothing yet agreed
    When the pact flag is off and the same members count the votes
    Then no pact is agreed

  Scenario: A member who means to break a pact aimed at the player may warn them
    Given a pact among three houseguests aimed at the player, whose member means to break it, is in the player's room and is close to them
    When the pact is agreed
    Then the player is told, by the breaker and about the proposer, that the proposer's group means them
    And what they were told is true
    And no view, tool result or narrator prompt the player can read carries a verdict, a keep chance or the pact row

  Scenario: Only a breaker who really talks to the player tells them
    Given a pact aimed at the player in which the breaker is out of the room, or not close to them, or is not the one breaking, or the pact is aimed at someone else
    When each of those pacts is agreed
    Then the player is told nothing

  Scenario: A breaker who is honest may own up only to a kept member
    Given a pact of three houseguests in which one broke it and the other two kept it, the breaker honest
    Then the breaker owns up to the kept member they are closest to and to no one else
    And nobody owns up when nobody kept the pact, when nobody broke it, or to the player

  Scenario: The member owned up to holds the plain broken-promise cost, the rest of the pool the divided share
    Given a pact of three houseguests in which one broke it and the other two kept it, the breaker honest
    When the votes are counted and the break shows
    Then the member owned up to remembers the breaker at the full severity and trusts them less by the full drop
    And the other kept member carries only the divided sealed share of the pool

  Scenario: The same seed gives the same confession
    Given the same pact of three houseguests in two sessions of the same seed
    Then both sessions give the same confession, however often it is asked, and a draw elsewhere does not move it

  Scenario: Nothing the player can read carries a confession
    Given a pact of three houseguests in which one broke it and the other two kept it, the breaker honest
    When the votes are counted and the break shows
    Then no view, tool result or narrator prompt the player can read carries a confession or a verdict

  # The heavy measurements are runner jobs, too slow for the BDD legs: tests/calibration/blocPactPlayedReport.test.ts (40 played seasons, pact on against off; about 2 CPU-minutes a season),
  # blocLiftReport.test.ts (200 autoplay seeds) and calibrationPoTarget.test.ts (300 seeds per play style). This scenario reads the committed result, tests/calibration/blocPactMeasured.json (2026-12-10).
  # The F2-reach and win bands stay PACT-BLIND: the PO arms never announce player messages, so no pact forms there, and the played driver reaches the Final 2 in only 1 of 80 played seasons.
  Scenario: Calibration gates hold
    Given the recorded measurement of 40 played seasons with the pact on and off, and 300 autoplay seeds per play style
    Then the pact forms pacts in played games and the control forms none
    And every pact member row has a kept or broken verdict
    And the bloc lift of the pact on over the control minus its noise is above the bar
    And solid-play reach of the Final 2 stays within 12 to 20 percent
    And passive and reckless play stay inside their own bands
    And trio nomination shielding stays at zero violations
