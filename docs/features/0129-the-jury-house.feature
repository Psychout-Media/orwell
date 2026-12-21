# Feature 0129 — The jury house. Expands 0046 (juror seat) + pairs with its ceremonies-as-broadcast model.
# HARD rule: roles only (player, juror, finalist, active houseguest). SLICES 1-6 BUILT and wired into the BDD gate (cucumber.cjs;
# steps in features/step_definitions/jury_house.steps.ts): the roster projection, jurors voiced from their own knowledge, the
# askJuror lever, the informed juror-vote card (slice 4 confirmed as built, no regard shown; ORW-1609), jury gossip (slice 5,
# ORW-1609: a newcomer tells the seated jurors the public results they missed, and their own reads spread juror to juror), and the
# jury roundtable (slice 6, ORW-1609).
# Both jurors-approach scenarios run: the daily approach (ORW-1390, wired ORW-1781) and the news-or-lobby approach (ORW-1782). The roundtable (ORWELL_JURY_ROUNDTABLE, ORW-1609) is built and ON.
# Spec authored 2026-07-13 during the 0046 PO review; wired ORW-385.

Feature: The jury house (living with the evicted)

  Once the player is a juror they are not alone watching a broadcast — the other evicted houseguests are in
  the jury house with them. The player can hear the season from each juror's point of view, ask them
  questions, and carry what they were told into their finale vote. A juror only ever knows what they
  witnessed before their own eviction and what they were told — never the live house's hidden scheming.

  # STATUS: BUILT (slice 1, the roster projection; tests/unit/juryHouse0129.test.ts)
  Scenario: The jury is a room the player can talk to
    Given the player has been evicted into the jury
    When the player is in the jury house
    Then the other jurors are present
    And the player can ask any juror a question

  # STATUS: BUILT (ORW-1390: once a day a juror who is warm or even toward the player comes over, within the day's few talks;
  # tests/unit/juryHousePacing745.test.ts). Wired ORW-1781.
  Scenario: Jurors approach the player
    Given the player has been evicted into the jury
    When a new jury-house day finds a juror warm or even toward the player, with a talk left
    Then that juror approaches the player unprompted

  # STATUS: BUILT (ORW-1782, `ORWELL_JURY_APPROACH_REASONS`, default ON): who comes over has a reason first. A newcomer who joined after
  # the player brings their news; else a juror with a clear pick among those still playing comes to lobby for them. Same once a day,
  # same talks, same warm-or-even gate. tests/unit/juryApproach1782.test.ts plays it to the crown.
  Scenario: A juror with fresh news or a pick to lobby for approaches the player
    Given the player has been evicted into the jury
    When a juror has fresh news or a pick to lobby for
    Then that juror approaches the player unprompted

  # STATUS: BUILT (slice 2, jurors voiced from their own knowledge; tests/unit/juryHouseVoice0129.test.ts)
  Scenario: Each juror tells the season from their own perspective
    Given two jurors who were evicted at different points
    And each juror holds a different belief about the same event
    When each recounts the season
    Then each account is bounded to what that juror actually witnessed or was told
    And their bearing toward the player reflects the manner of their eviction
    And the two jurors hold contradictory beliefs about the same event

  # STATUS: BUILT (slice 3, the askJuror lever; tests/unit/juryHouseVoice0129.test.ts)
  Scenario: The player can ask a juror questions and get grounded answers
    Given the player is in the jury house with a juror who regards them warmly
    When the player asks that juror a question
    Then the answer is something that juror holds, told to the player through that juror
    And it never draws on another juror's private knowledge or any hidden house state

  # STATUS: BUILT (slices 2-3, the juror's own knowledge scope + the 0001 canary; tests/unit/juryHouseVoice0129.test.ts)
  Scenario: A juror never knows the live house's hidden scheming
    Given the house schemes off-screen and records confessionals after a juror's eviction
    When that juror's shareable knowledge is derived
    Then it contains no off-screen scene and no confessional recorded after their eviction
    And no Vault sentinel value appears anywhere in the jury-house projection
    And no sealed ballot attribution appears in the juror's voice or in what they tell the player

  # STATUS: BUILT (slice 5, jury gossip, ORW-1609; played proof tests/uat/realPathJuryGossip1609.test.ts)
  Scenario: The jury-house picture updates as new evictees arrive
    Given the player is a juror and another houseguest is then evicted
    When the new evictee joins the jury house
    Then the jury-house picture updates with the new arrival's fresh read and the shared broadcast
    And the jurors already seated are told the public results they missed by the new arrival
    And what the new arrival brought spreads juror to juror, retold, and never to the player as a listener

  # STATUS: BUILT, confirmed (slice 4, the informed juror-vote card, no regard shown; tests/unit/jurorVoteCard0129.test.ts)
  Scenario: The deliberation informs the player's finale vote
    Given the player has spent the jury phase talking with the other jurors
    When the finale arrives
    Then the player carries what a juror told them into the finale juror vote
    And the finale vote mechanic is unchanged from feature 0037

  # STATUS: BUILT (askJuror folds nothing and has no pathway back to the live house)
  Scenario: The jury house never leaks back into the still-playing house
    Given the player talks with the jurors about the finalists
    When an active houseguest still in the game acts
    Then nothing the player or jurors said in the jury house reaches that active houseguest

  # STATUS: BUILT (the projection and askJuror draw no seeded rng; the roundtable reads only the NPC jurors' own reads, never the player's talk)
  Scenario: The player's jury-house experience touches no seeded outcome by default
    Given the jury-house experience with the roundtable at its default
    When a seeded season is played to its finale with and without the player using the jury house
    Then the eviction order, the finalists, and the jury result are byte-identical

  # STATUS: BUILT (ORW-1609, ORWELL_JURY_ROUNDTABLE, default ON; tests/unit/juryRoundtable1609.test.ts)
  Scenario: The jury roundtable moves the NPC jurors' reads before the vote
    Given a seeded season played to its finale with the roundtable on and again with it off
    Then everything before the finale vote is the same in both
    And with the roundtable on an NPC juror's recorded reason carries what the jurors they talk to think
    And with it off no juror's reason carries the roundtable, and the player-juror is never moved by the room
