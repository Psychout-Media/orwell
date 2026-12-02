"""ORW-480: a dealt cast reads like a real casting group. The on-camera moment and look facets a per-card writer collapses on (eyes on
the lens, a smile, a half smile, a mug, a navy top, a jewellery signature) are DEALT across the cast before any card is written, inside
the casting-director caps (cast_realism.json), and the gate checks each authored card against its deal. No model call: a stub writer."""
import collections
import re

import pytest
from conftest import _run

from src import orwell_cast_authoring as A
from src import orwell_cast_gate as G
from src import orwell_cast_realism as R

SEEDS = range(1, 21)  # 20 seeded casts


def _counts(stances):
    out = collections.defaultdict(collections.Counter)
    for d in stances:
        for k, v in d.items():
            out[k][v] += 1
    return out


@pytest.mark.parametrize("n", [6, 12, 15, 16])
def test_the_deal_holds_every_cap_on_20_seeded_casts(n):
    for seed in SEEDS:
        st = R.deal_stances(n, seed)
        assert len(st) == n
        for kind, ctr in _counts(st).items():
            for v, c in ctr.items():
                if v != "none":
                    assert c <= R.cap_for(kind, v, n), (seed, n, kind, v, c)
        assert all("mug" != d["prop"] for d in st) and all(d.get("smile-kind") != "knowing" for d in st)
        assert sum(1 for d in st if d["expression"] == "serious") >= n // 2  # about half the cast not smiling
        assert sum(1 for d in st if d["gaze"] == "away") >= (n - 1) // 2  # about half not looking at the lens


def test_the_deal_is_seeded():
    assert R.deal_stances(15, 7) == R.deal_stances(15, 7)
    assert R.deal_stances(15, 7) != R.deal_stances(15, 8)


@pytest.mark.parametrize("kind,values", [("gaze", ["lens", "away"]), ("expression", ["serious"]), ("smile-kind", ["wide", "warm-easy", "closed-mouth", "half"]),
                                         ("pose", ["arms-crossed", "chin-on-hand", "leaning", "seated", "standing"])])
def test_the_dealt_words_read_back_as_the_dealt_value(kind, values):
    """The plain words a writer is shown are tagged back as the dealt value, so the post-authoring check can compare them."""
    for v in values:
        text = R._STANCE_WORDS[kind][v]
        assert R.tag_kind(kind, {"physicalCharacteristics": {"onCamera": text}}) == [v], (kind, v, text)


def test_the_prompt_names_no_internal_label():
    for seed in SEEDS:
        for d in R.deal_stances(15, seed):
            assert not R.label_leaks(R.render_stance(d)), R.render_stance(d)


def test_the_gate_counts_a_card_that_misses_its_deal():
    g = G.SeasonGate("t")
    g.stances = {"npc:1": {"gaze": "away", "expression": "serious", "pose": "seated", "prop": "none"}}
    npc = {"id": "npc:1", "name": "Namea Surnamea", "genderPresentation": "man", "age": 30}
    prof = {"physicalCharacteristics": {"onCamera": "Eyes on the camera, a wide grin, a mug in hand, leaning on the counter."}}
    assert sorted(g.stance_misses("npc:1", {**npc, **prof})) == ["expression", "gaze", "pose", "prop"]
    g.accept("npc:1", prof, npc, [npc])
    assert {k for k in g.codes if k.startswith("realism-stance-miss:")} == {f"realism-stance-miss:{k}" for k in ("expression", "gaze", "pose", "prop")}
    ok = {"physicalCharacteristics": {"onCamera": "Seated, looking away from the camera, unsmiling, hands empty."}}
    assert g.stance_misses("npc:1", {**npc, **ok}) == []


# A writer that does what its prompt deals and otherwise falls back on its favourites (the measured prod collapse: eyes on the lens,
# a half smile, a mug in hand, leaning; a navy first piece; a jewellery signature).
_FAVOURITE = {"onCamera": "Eyes on the camera, a half-smile, a mug in hand, leaning on the counter.",
              "wardrobe": ["navy crewneck sweater", "dark jeans", "white sneakers"], "lookSignature": "a thin gold chain necklace"}
_SIG_WORDS = {"jewellery": "a thin gold chain necklace", "glasses": "round tortoiseshell glasses", "facial-hair": "a trimmed beard",
              "headwear": "a faded ball cap", "outerwear": "a worn canvas jacket", "footwear": "scuffed leather boots", "top": "a striped shirt",
              "bottom": "wide-leg corduroy trousers", "bag": "a canvas tote bag", "nails-makeup": "red nails", "scarf-tie": "a knit scarf"}
_COLOUR_WORDS = {"black-charcoal": "black", "white-cream": "cream", "grey": "grey", "navy-blue": "navy", "brown-tan": "tan", "green": "olive",
                 "red-pink": "burgundy", "bright": "yellow"}


def _write_from_prompt(prompt: str) -> dict:
    m = re.search(r"DEALT CAMERA MOMENT AND LOOK[^:]*\): ([^\n]*)", prompt)
    if not m:
        return dict(_FAVOURITE)
    dealt = m.group(1)
    cam = [p.split(": ", 1)[1] for p in dealt.split("; ") if p.split(": ", 1)[0] in ("gaze", "face", "body", "hands")]
    colour = next((w for k, w in _COLOUR_WORDS.items() if f"mainly {R.plain_label('colour', k).replace('-', ' or ')}" in dealt), "grey")
    sig = next((w for k, w in _SIG_WORDS.items() if f"is about: {R.plain_label('signature', k).replace('-', ' or ')}" in dealt), "")
    return {"onCamera": ", ".join(cam) + ".", "wardrobe": [f"{colour} crewneck sweater", "straight jeans", "canvas shoes"], "lookSignature": sig}


def _deal_and_write(seed):
    cast = [{"id": f"npc:{i}", "name": f"Name{chr(97 + i)} Surname{chr(97 + i)}", "genderPresentation": "woman", "age": 30} for i in range(1, 16)]
    prompts: dict = {}

    async def llm_fn(messages):
        user = next(str(m["content"]) for m in messages if "Houseguest to flesh out:" in str(m.get("content")))
        who = re.search(r"Houseguest to flesh out: (.+?)\.\n", user).group(1)
        prompts.setdefault(who, user)
        return "no json"  # the stub writes no card back; the test writes it from the captured prompt

    async def write_fn(profile):  # pragma: no cover - nothing parses
        return {"accepted": True}

    _run(A.author_cast(cast, llm_fn, write_fn, seed=seed, concurrency=4))
    assert len(prompts) == 15
    return [{"physicalCharacteristics": _write_from_prompt(prompts[c["name"]])} for c in cast]


_DEALT_KINDS = ("gaze", "expression", "smile-kind", "pose", "prop", "colour", "signature")


@pytest.mark.parametrize("seed", [3, 11, 29])
def test_a_cast_written_to_its_prompts_holds_every_cap(seed):
    """Fails on a build whose prompts deal nothing: the writer then falls back on its favourites and the cast repeats them."""
    cards = _deal_and_write(seed)
    over = {k: v for k, v in R.over_cap([R.tag_card(c) for c in cards], 15).items() if k in _DEALT_KINDS}
    assert over == {}, over
