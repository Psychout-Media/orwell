"""ORW-1377: the engine-count guard acts only on the narrator's own explicit statement of HOW MANY people are present. Invented sentences, roles only."""
import pytest

from src import guard_cuts
from test_orw376_engine_counts import _USER, _clean, _emit, _fake, _run, _wa, chat_helpers  # noqa: F401


def _wall(text):
    return _run(chat_helpers.screen_headcount_wall(_USER, text))


# (sentence, engine others). Shapes of the ten stored cuts, invented, plus ordinary sentences with nobody / everyone / the two of you.
HARMLESS = [
    ("The two of you reach the bunk room, a narrow space with a lamp.", 1),
    ("The two of you are still standing.", 1),
    ('@[HOH] - "Nobody in this kitchen was going to say it, and you know it."', 13),
    ('@[HOH] - "Nobody in that dining room will look guilty."', 6),
    ('@[HOH] - "Nobody in this yard is a villain for saying so."', 9),
    ('@[HOH] - "Nobody in this yard will be mad at you."', 5),
    ("The living room starts to empty in ones and twos.", 6),
    ('@[HOH] - "Listen to the three of us, we have been through worse."', 3),
    ('@[HOH] - "It is just the five of us out here, so say it."', 8),
    ("He drifts in, talking to nobody in particular.", 5),
    ("Seven of you are still standing at the wall, keys dropping to a handful.", 15),
    ("No one in the dining room stirs.", 4),
    ('The HOH says, "the kitchen is empty," and laughs.', 4),
    ("'Nobody in here is empty-handed,' she says.", 4),
    ("Everyone in the house has an opinion about the twist.", 4),
    ("Nobody else wants to be first, so the pair of you wait.", 3),
    ("A couple of them drift toward the couch.", 4),
    ("Half the house is out in the yard by now.", 4),
    ("Nobody there had expected the trophy to be that heavy.", 3),
    ("Nobody was going to argue with her about it.", 3),
    ("Everyone laughs, and the two of you share a look.", 3),
    ("The three of us should split up, she whispers.", 5),
    ("There was nobody in the room who would meet her eye.", 4),
    ("The pantry feels empty after the feast, though the room hums with people.", 4),
    ("She turns to nobody in this house in particular.", 4),
]


@pytest.mark.parametrize("sentence,others", HARMLESS)
def test_harmless_sentence_is_kept(monkeypatch, sentence, others):
    _fake(monkeypatch, _wa(others=others, house=16))
    assert _emit(sentence) is True
    assert _wall(sentence + " Fine.") == sentence + " Fine."


# True contradictions the predicate still reports: (text, engine others, house)
TRUE = [
    ("The kitchen is empty.", 3, 12),
    ("Nobody is in the kitchen.", 3, 12),
    ("The kitchen was empty, the lamp still on.", 3, 12),
    ("An empty kitchen greets you.", 3, 12),
    ("There are three of us in here.", 3, 12),
    ("All five of us are in the kitchen.", 3, 12),
    ("Only two of us in here.", 3, 12),
    ("Eleven of us are left.", 3, 14),
    ("Sixteen houseguests remain.", 3, 12),
    ("Six of you sitting in one loose ring.", 3, 12),
    ("Seven votes are cast.", 3, 12),
    ("Nine houseguests are asleep upstairs.", 3, 12),
]


@pytest.mark.parametrize("sentence,others,house", TRUE)
def test_true_contradiction_is_still_reported(monkeypatch, sentence, others, house):
    wa = _wa(others=others, house=house, voters=4)
    wa["counts"]["asleep"] = 1
    _fake(monkeypatch, wa)
    assert _emit(sentence) is False
    assert _wall("She waits. " + sentence + " Fine.") == "She waits. Fine."
    assert _wall("She waits.\n\n" + sentence) == "She waits.\n\n"  # as the last sentence


def test_split_across_chunks_each_chunk_judged_alone(monkeypatch):
    _fake(monkeypatch, _wa(others=3))
    assert _wall("She waits. The kitchen is empty.") == "She waits."
    assert _wall(" She sighs.") == " She sighs."
    assert _wall('@[HOH] - "Nobody in this kitchen is here.') == '@[HOH] - "Nobody in this kitchen is here.'


def test_a_quote_open_across_sentences_is_speech(monkeypatch):
    _fake(monkeypatch, _wa(others=3))
    t = 'She leans in. "Look. The kitchen is empty. Say it." She smiles.'
    assert _wall(t) == t


def test_a_pair_matching_the_engine_passes(monkeypatch):
    _fake(monkeypatch, _wa(others=1))
    assert _emit("The two of you are left alone.") is True


def test_narrowed_matches_are_counted_not_acted_on(monkeypatch):
    _fake(monkeypatch, _wa(others=13, house=16))
    before = guard_cuts.would_snapshot().get("engine-count-narrowed", 0)
    t = "The kitchen is full, and then " + "the three of us" + " is said in a joke. Seven of you are still standing."
    assert _wall(t) == t
    after = guard_cuts.would_snapshot().get("engine-count-narrowed", 0)
    assert after > before
    assert "three of us" not in str(guard_cuts.would_snapshot())


# --- review-AC fixes: narration beside a speaker's line or a quote is still checked; chunks carry the open-quote state ---
def _wall_q(text, in_quote=False):
    return _run(chat_helpers.screen_headcount_wall(_USER, text, in_quote))


def test_tagged_paragraph_narration_after_the_line_is_checked(monkeypatch):
    _fake(monkeypatch, _wa(others=3))
    for t in ('@[Role A] "Fine." He looks around; the kitchen is empty.', 'Role A waves.\n@[Role A] "Fine." The kitchen is empty.'):
        out = _wall(t)  # the turn seam, not this wall, repairs the quote mark the sentence split leaves behind
        assert "kitchen is empty" not in out and "Fine." in out


def test_tagged_paragraph_narration_before_the_line_is_checked(monkeypatch):
    _fake(monkeypatch, _wa(others=3))
    out = _wall('@[Role A] - "Fine." She nods. The kitchen is empty. "Truly."')
    assert "kitchen is empty" not in out and "She nods." in out


def test_a_tagged_line_without_quote_marks_is_speech(monkeypatch):
    _fake(monkeypatch, _wa(others=3))
    t = "@[Role A] - the kitchen is empty, I swear."
    assert _wall(t) == t


def test_chunk_that_starts_inside_a_speech_uses_the_carried_state(monkeypatch):
    _fake(monkeypatch, _wa(others=3))
    c1, c2 = 'Role A hugs Role B. "I am done.', ' Goodbye," she says. The kitchen is empty.'
    assert _wall_q(c1) == c1
    assert _wall_q(c2, in_quote=True) == ' Goodbye," she says.'


def test_chunk_that_ends_inside_a_speech_keeps_its_narration_check(monkeypatch):
    _fake(monkeypatch, _wa(others=3))
    assert _wall('The kitchen is empty. "I am done.') == ' "I am done.'
    assert _wall('She leaves. The kitchen is empty. "Not a word') == 'She leaves. "Not a word'


def test_no_state_unbalanced_tail_is_speech_from_the_last_mark(monkeypatch):
    _fake(monkeypatch, _wa(others=3))
    t = 'Role A nods. "Look, the kitchen is empty, I tell you.'
    assert _wall(t) == t


@pytest.mark.parametrize("sentence,others,house", TRUE)
def test_true_contradiction_beside_tagged_speech(monkeypatch, sentence, others, house):
    wa = _wa(others=others, house=house, voters=4)
    wa["counts"]["asleep"] = 1
    _fake(monkeypatch, wa)
    out = _wall('@[Role A] "Hold on." ' + sentence + ' Role A shrugs.')
    assert sentence not in out and "Role A shrugs." in out
    out = _wall_q(' hold on," Role A says. ' + sentence + ' Fine.', in_quote=True)
    assert sentence not in out and "Fine." in out
