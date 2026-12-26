"""ORW-480: the casting-director pass. Tags every card for every attribute KIND in the shared table (`cast_realism.json`, mirrored from
src/domain/castRealism.json), counts values across a cast, and names the values that are over their cap. Deterministic, pure, public
card text only; no model call. A new kind is a new entry in the table, not new code here."""
from __future__ import annotations

import json
import math
import os
import re
from functools import lru_cache
from typing import Optional

_TABLE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cast_realism.json")


@lru_cache(maxsize=1)
def table() -> dict:
    with open(_TABLE_PATH, encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=None)
def _word_re(word: str):
    # a space in a table word also matches a hyphen ("home health" reads "home-health")
    if word.endswith("*"):
        return re.compile(r"\b" + re.escape(word[:-1]).replace("\\ ", "[ -]"), re.I)
    return re.compile(r"\b" + re.escape(word).replace("\\ ", "[ -]") + r"(?:s|es)?\b", re.I)


def _matches(value_def: dict, text: str) -> Optional[int]:
    """The earliest position of any of the value's words in `text`, or None."""
    best = None
    for w in value_def.get("words", []):
        m = _word_re(w).search(text)
        if m and (best is None or m.start() < best):
            best = m.start()
    return best


def field_text(card: dict, field: str, first_item: bool = False) -> str:
    phys = card.get("physicalCharacteristics") if isinstance(card.get("physicalCharacteristics"), dict) else {}
    if field == "vocation":
        return str(card.get("vocation") or "")
    if field == "onCamera":
        return str(phys.get("onCamera") or card.get("onCamera") or "")
    if field == "wardrobe":
        w = phys.get("wardrobe") if isinstance(phys.get("wardrobe"), list) else card.get("wardrobe")
        items = [str(x) for x in w] if isinstance(w, list) else []
        return (items[0] if items else "") if first_item else " | ".join(items)
    return str(card.get(field) or phys.get(field) or "")


def tag_kind(kind_id: str, card: dict) -> list:
    """The values of one kind this card carries ([] when none): one for a single kind, every match for a multi kind."""
    kind = table()["kinds"][kind_id]
    text = field_text(card, kind["field"], kind.get("scope") == "first-item")
    text = _FABRIC_DYED_RE.sub(lambda m: m.group(1) + "dyed", text)  # ORW-1389: a hand-dyed scarf is a scarf, not a hair colour
    if not text.strip():
        return []
    if kind.get("rule") == "rules":
        for rule in kind["rules"]:
            if any(_word_re(w.strip()).search(text) for w in rule["any"]) and not any(_word_re(w.strip()).search(text) for w in rule.get("not", [])):
                return [rule["sector"]]
        return ["other"]
    if kind.get("rule") == "head-noun":
        words = re.findall(r"[a-z]+", text.lower())
        return [words[-1]] if words else []
    hits = [(v, _matches(vd, text)) for v, vd in kind.get("values", {}).items()]
    hits = [(v, pos) for v, pos in hits if pos is not None]
    if kind.get("multi"):
        return [v for v, _ in hits]
    if hits:
        if kind.get("rule") == "earliest":
            return [min(hits, key=lambda x: x[1])[0]]
        return [hits[0][0]]
    return [kind["fallback"]] if kind.get("fallback") else []


def tag_card(card: dict) -> dict:
    """{kind: [values]} for every kind with at least one value."""
    out = {}
    for k in table()["kinds"]:
        v = tag_kind(k, card)
        if v:
            out[k] = v
    return out


def plain_label(kind_id: str, value: str) -> str:
    """The plain-words form of an internal category label ("red-pink" is "red or pink"): what a writer is shown. The internal names never go
    into a prompt or a card."""
    v = (table()["kinds"].get(kind_id, {}).get("values", {}) or {}).get(value) or {}
    return v.get("plain") or str(value).replace("-", " ")


# the internal labels that are not plain English (a leak into card text means the prompt showed them); the natural ones ("navy-blue") are not checked
_LEAK_LABELS = ("red-pink", "brown-tan", "black-charcoal", "white-cream", "nails-makeup", "scarf-tie", "colour-any", "look-fit", "smile-kind", "closing-read")
_LEAK_PLAIN = {"red-pink": "red", "brown-tan": "tan", "black-charcoal": "charcoal", "white-cream": "cream", "nails-makeup": "nails",
               "scarf-tie": "scarf", "colour-any": "colour", "look-fit": "fit", "smile-kind": "smile", "closing-read": "read"}


def label_leaks(text: str) -> list:
    """The internal category labels found in a card text (whole-token match, hyphen or underscore variants)."""
    out = []
    for lab in _LEAK_LABELS:
        if re.search(r"(?<![A-Za-z])" + re.escape(lab).replace(r"\-", r"[-_]") + r"(?![A-Za-z])", text or "", re.I):
            out.append(lab)
    return out


def scrub_labels(text: str) -> str:
    """Replace each leaked internal label with its plain word ("a red-pink cardigan" -> "a red cardigan")."""
    for lab in label_leaks(text):
        text = re.sub(r"(?<![A-Za-z])" + re.escape(lab).replace(r"\-", r"[-_]") + r"(?![A-Za-z])", _LEAK_PLAIN[lab], text, flags=re.I)
    return text


# ORW-1389 (dev probe 2026-12-04): \"a hand-dyed indigo scarf\" was tagged a hair signature, and \"hair combed straight back\" read as a
# straight-texture claim. A compound fabric dye and a direction are not hair words.
_FABRIC_DYED_RE = re.compile(r"\b(hand|tie|garment|piece|vat|indigo|yarn)-dyed\b", re.I)
_DIRECTION_STRAIGHT_RE = re.compile(r"\bstraight (?=back|up|down|across|out|ahead|forward|over)\b", re.I)


def hair_signature_conflict(signature: str, hair_text: str) -> list:
    """The hair words (cut, style, texture) a hair signature names that the card's own hair and photoHair lines do not carry: [] when they
    agree. A signature about "a tapered low fade with a twist-out top" on a card whose hair is loose waves, or "an auburn pixie" on tight coils,
    contradicts the card (the hair line is engine-dealt from the person's heritage, so the signature is what gets re-asked)."""
    words = table().get("hair-vocab", {}).get("words", [])
    signature = _DIRECTION_STRAIGHT_RE.sub("", _FABRIC_DYED_RE.sub(lambda m: m.group(1) + "dyed", signature or ""))
    out = []
    for w in words:
        if _word_re(w).search(signature or "") and not _word_re(w).search(hair_text or ""):
            out.append(w.rstrip("*"))
    return out


# ORW-1469 (Kevin's playtest 12-04, npc:2): hair "shoulder-length salt-and-pepper", signature "A plain black beanie pulled down over a neat
# dark-brown side part". The signature was tagged headwear, so the hair check never ran, and the wardrobe had no beanie. A signature that gives
# the hair a colour the card's hair lines do not carry, or names a clothing item no wardrobe piece carries, contradicts the card.
_HAIR_COLOURS = (
    ("grey", r"grey|gray|silver|salt[- ]and[- ]pepper|white"),
    ("blond", r"blond|blonde|platinum|honey|golden|sandy|strawberry[- ]blond"),
    ("red", r"red|auburn|ginger|copper|strawberry"),
    ("brown", r"brown|brunette|chestnut|chocolate|mousy|light[- ]brown|dark[- ]brown"),
    ("black", r"black|jet[- ]black|raven|inky"),
)
_HAIR_NOUN = (r"(?:hair|part|parting|ponytail|bun|braid|braids|plait|plaits|curls|waves|locs|dreadlocks|afro|bob|pixie|crop|fade|"
              r"undercut|mohawk|fringe|bangs|topknot|cornrows|twists|mullet|pompadour|quiff|crew ?cut|buzz ?cut)")
_HAIR_COLOUR_RE = re.compile(r"\b(" + "|".join(v for _, v in _HAIR_COLOURS) + r"|dark|light)(?:[- ][a-z]+){0,3}?[- ]" + _HAIR_NOUN + r"\b", re.I)


def _colour_families(word: str) -> set:
    w = (word or "").lower()
    if w == "dark":
        return {"brown", "black"}
    if w == "light":
        return {"blond", "brown", "grey"}
    return {fam for fam, pat in _HAIR_COLOURS if re.fullmatch(pat, w, re.I)}


def hair_colour_conflict(signature: str, hair_text: str) -> list:
    """The hair colours a signature gives the hair ("a dark-brown side part", "a black ponytail") that the card's hair and photoHair lines do
    not carry: [] when they agree or when the hair lines name no colour."""
    hair_fams = set()
    for fam, pat in _HAIR_COLOURS:
        if re.search(r"\b(?:" + pat + r")\b", hair_text or "", re.I):
            hair_fams.add(fam)
    if not hair_fams:
        return []
    out = []
    for m in _HAIR_COLOUR_RE.finditer(signature or ""):
        fams = _colour_families(m.group(1))
        if fams and not (fams & hair_fams):
            out.append(m.group(1).lower())
    return out


_BANDANA_RE = re.compile(r"\bbandanas?\b", re.I)
_WORN_GROUPS = ("top", "knit", "outer", "bottom", "dress", "shoes", "hat")


def signature_unworn(signature: str, wardrobe: list) -> list:
    """The clothing groups (top, knit, outer, bottom, dress, shoes, hat) a signature names that no wardrobe piece carries: [] when the wardrobe
    carries it (jewellery, glasses, a belt or a scarf may sit outside the 2-3 pieces)."""
    if not isinstance(wardrobe, list) or not wardrobe:
        return []
    worn = set()
    for piece in wardrobe:
        worn.update(garment_groups(str(piece)))
    # ORW-1127 (Coordinator 12-21): a bandana is a scarf as much as headwear, worn on the head, the neck or a wrist; like a scarf it may sit outside the pieces, so the
    # word itself never asks for a hat piece. Any other garment the signature names still must be worn.
    sig = _BANDANA_RE.sub(" ", signature or "")
    return [g for g in garment_groups(sig) if g in _WORN_GROUPS and g not in worn]


def signature_categories() -> list:
    """The signature categories of the table (everything but the open "other" bucket), in table order."""
    return [v for v in table()["kinds"]["signature"]["values"] if v != "other"]


def cap_for(kind_id: str, value: str, n: int) -> int:
    kind = table()["kinds"][kind_id]
    cap = (kind.get("values", {}).get(value) or {}).get("cap") or kind["cap"]
    if kind.get("rule") == "head-noun" and value in kind.get("generic", []):
        cap = kind["generic-cap"]
    return max(int(cap.get("min", 1)), int(math.ceil(float(cap.get("share", 0)) * n)))


def count_values(tags_list: list) -> dict:
    """{kind: {value: how many cards carry it}} over a list of `tag_card` results."""
    out: dict = {}
    for tags in tags_list:
        for k, vals in tags.items():
            for v in set(vals):
                out.setdefault(k, {})[v] = out.setdefault(k, {}).get(v, 0) + 1
    return out


def over_cap(tags_list: list, n: Optional[int] = None) -> dict:
    """{kind: {value: count}} for every value used by more cards than its cap allows in a cast of `n` (default: the list length)."""
    n = n or len(tags_list)
    found: dict = {}
    for k, vals in count_values(tags_list).items():
        for v, c in vals.items():
            if v == "other":
                continue
            if c > cap_for(k, v, n):
                found.setdefault(k, {})[v] = c
    return found


def offenders_for(tags: dict, earlier: list, n: int) -> dict:
    """The values this card would ADD beyond the cap, given the tags of the cards already accepted: {kind: [value]}. A card is
    an offender for a value when `cap` earlier cards already carry it, so the first cards keep their phrasing and only later cards
    are named."""
    counts = count_values(earlier)
    out: dict = {}
    for k, vals in tags.items():
        for v in vals:
            if v == "other":
                continue
            if counts.get(k, {}).get(v, 0) >= cap_for(k, v, n):
                out.setdefault(k, []).append(v)
    return out


# ORW-480 (the deal): the on-camera moment and the look facets a per-card writer collapses on (eyes on the lens, a half smile, a
# mug, a navy top, a jewellery signature) are DEALT across the cast before any card is written, without replacement and inside the
# caps of the table above, so each writer is handed a different moment instead of choosing its favourite. The words are chosen so
# the tagger reads the authored line back as the dealt value (the post-authoring check compares the two).
STANCE_KINDS = ("gaze", "expression", "smile-kind", "pose", "prop", "colour", "signature")
_STANCE_WORDS = {
    "gaze": {"lens": "eyes on the camera", "away": "looking away from the camera (off-camera, at something in the room or out of frame)"},
    "expression": {"serious": "a serious, unsmiling face, mouth at rest"},
    "smile-kind": {"wide": "a broad, open smile", "warm-easy": "an easy, gentle smile", "closed-mouth": "a closed-mouth smile",
                   "half": "a half-smile, one corner of the mouth up", "knowing": "a knowing smile"},
    "pose": {"arms-crossed": "arms crossed", "chin-on-hand": "chin resting on a hand", "leaning": "leaning against something",
             "seated": "seated", "standing": "standing upright"},
    "prop": {"none": "hands empty, nothing held", "book": "holding a book from their own life",
             "device": "holding a phone or headphones", "bag": "a bag on the shoulder or in hand", "drink": "holding a bottle of water or soda",
             "instrument": "holding a small musical instrument they play", "ball": "holding a ball or racket from a sport they play"},
}
# the smile kinds and props dealt are the table's own values (a new value in the table is dealt too) less the ones never handed out:
# the "knowing" smile (the writers' favourite), the mug, and the props that give the job away (tool, keys, papers, food)
_NOT_DEALT = {"smile-kind": {"knowing"}, "prop": {"mug", "tool", "keys", "papers", "food"}}


def _dealt_values(kind_id: str) -> list:
    return [v for v in table()["kinds"][kind_id]["values"] if v not in _NOT_DEALT.get(kind_id, set()) and v in _STANCE_WORDS.get(kind_id, {})]


def _round_robin(rng, kind_id: str, values, count: int, n: int) -> list:
    """`count` values dealt evenly over `values` in a seeded order, never past a value's cap for a cast of `n`, then shuffled."""
    order = list(values)
    rng.shuffle(order)
    used: dict = {}
    out: list = []
    while len(out) < count:
        open_ = [v for v in order if used.get(v, 0) < cap_for(kind_id, v, n)]
        if not open_:
            open_ = order  # every value full (a tiny value list): spread evenly past the cap rather than stall
        v = min(open_, key=lambda x: (used.get(x, 0), order.index(x)))
        used[v] = used.get(v, 0) + 1
        out.append(v)
    rng.shuffle(out)
    return out


def deal_stances(n: int, key) -> list:
    """One dealt moment per card for a cast of `n`: {kind: value} for every STANCE_KIND (prop "none" = empty hands; no smile-kind on
    an unsmiling card). Seeded by `key`, deterministic, and every value inside its cap for a cast of `n`: the counts are dealt first
    (eyes on the lens and a smile on about half the cast, each pose, smile kind, prop, main colour and signature kind spread evenly)
    and then shuffled over the slots."""
    import random

    n = max(0, int(n))
    if n == 0:
        return []
    rng = random.Random(f"orw480-stance:{key}:{n}")
    lens = min(cap_for("gaze", "lens", n), n // 2 + 1)
    gaze = ["lens"] * lens + ["away"] * (n - lens)
    smiles = min(cap_for("expression", "smile", n), n // 2)
    expression = ["smile"] * smiles + ["serious"] * (n - smiles)
    rng.shuffle(gaze)
    rng.shuffle(expression)
    smile_kinds = _round_robin(rng, "smile-kind", _dealt_values("smile-kind"), smiles, n)
    poses = _round_robin(rng, "pose", table()["kinds"]["pose"]["values"], n, n)
    n_props = (n + 2) // 3
    props = _round_robin(rng, "prop", _dealt_values("prop"), n_props, n) + ["none"] * (n - n_props)
    rng.shuffle(props)
    colours = _round_robin(rng, "colour", table()["kinds"]["colour"]["values"], n, n)
    sigs = _round_robin(rng, "signature", [c for c in signature_categories() if c != "hair"], n, n)  # hair is kept off the deal (it must match the dealt hair)
    out, si = [], 0
    for i in range(n):
        d = {"gaze": gaze[i], "expression": expression[i], "pose": poses[i], "prop": props[i], "colour": colours[i], "signature": sigs[i]}
        if expression[i] == "smile":
            d["smile-kind"] = smile_kinds[si]
            si += 1
        out.append(d)
    return out


# ORW-1127: the dealt signature kinds the look check requires a wardrobe piece to carry (signature_unworn); jewellery, glasses, a bag, a scarf or tie, nails, hair and facial hair sit outside the pieces
WORN_SIGNATURE_KINDS = ("headwear", "outerwear", "footwear", "top", "bottom")
# ... and the kinds that are never a wardrobe piece (a bag, a scarf or tie may be either)
LOOK_SIGNATURE_KINDS = ("jewellery", "glasses", "facial-hair", "nails-makeup", "hair")


def render_stance(stance: dict) -> str:
    """The dealt moment in plain words for a writer's prompt (no internal label reaches the prompt)."""
    if not isinstance(stance, dict) or not stance:
        return ""
    parts = []
    if stance.get("gaze"):
        parts.append("gaze: " + _STANCE_WORDS["gaze"].get(stance["gaze"], stance["gaze"]))
    if stance.get("expression") == "smile":
        parts.append("face: " + _STANCE_WORDS["smile-kind"].get(stance.get("smile-kind") or "", "a smile"))
    elif stance.get("expression"):
        parts.append("face: " + _STANCE_WORDS["expression"].get(stance["expression"], stance["expression"]))
    if stance.get("pose"):
        parts.append("body: " + _STANCE_WORDS["pose"].get(stance["pose"], stance["pose"]))
    if stance.get("prop"):
        parts.append("hands: " + _STANCE_WORDS["prop"].get(stance["prop"], stance["prop"]))
    if stance.get("colour"):
        parts.append("the first wardrobe piece is mainly " + plain_label("colour", stance["colour"]).replace("-", " or "))
    if stance.get("signature"):
        sig = "the lookSignature is about: " + plain_label("signature", stance["signature"]).replace("-", " or ")
        if stance["signature"] in WORN_SIGNATURE_KINDS:   # ORW-1127: a dealt garment the 2-3 wardrobe pieces left out was the top first-pass failure (signature-not-worn)
            sig += " (that garment is one of the wardrobe pieces, named the same way)"
        elif stance["signature"] in LOOK_SIGNATURE_KINDS:   # ORW-1127: a dealt jewellery signature written as a fourth wardrobe piece failed wardrobe-shape
            sig += " (it is in the look, not one of the 2-3 wardrobe pieces)"
        parts.append(sig)
    return "; ".join(parts)


def stance_misses(stance: dict, card: dict) -> list:
    """The dealt kinds the authored card does not carry (post-authoring check): a kind is missed when the card is tagged with a
    DIFFERENT value of it (an untagged line is not a miss: the writer said nothing the tagger reads). Empty hands are missed by any prop."""
    if not isinstance(stance, dict):
        return []
    tags = tag_card(card)
    out = []
    for k in STANCE_KINDS:
        want = stance.get(k)
        got = tags.get(k) or []
        if want is None:
            continue
        if k == "prop":
            if (want == "none" and got) or (want != "none" and got and want not in got):
                out.append(k)
        elif got and want not in got:
            out.append(k)
    return out


def unreal_clothes(text: str) -> list:
    """The unreal-clothes words found in a wardrobe piece or the style line (a work badge, a costume, a uniform as a style...)."""
    return [w for w in table()["unreal-clothes"]["words"] if re.search(r"\b" + re.escape(w), text or "", re.I)]


def is_garment(item: str) -> bool:
    """True when the piece names at least one garment or accessory noun a shop sells."""
    return any(re.search(r"\b" + re.escape(n) + r"s?\b", item or "", re.I) for n in table()["garment-nouns"])


_JOB_KINDS = ("sector", "role")


def job_offenders(job: str, taken_jobs: list, n: int) -> dict:
    """{kind: [value]} when adding `job` to a cast that already holds `taken_jobs` would put its job sector over the cap or repeat
    a job head noun (two office managers, two coaches). Used at the genesis deal: an offending job is dropped so the engine floors
    that slot's job."""
    tag = tag_card({"vocation": job})
    earlier = [tag_card({"vocation": j}) for j in taken_jobs]
    found = offenders_for({k: v for k, v in tag.items() if k in _JOB_KINDS}, earlier, n)
    return found


def job_taken_hint(taken_jobs: list, n: int) -> str:
    """One prompt sentence naming the job sectors already at their cap and the job words already used, or "" when none."""
    tags = [tag_card({"vocation": j}) for j in taken_jobs]
    counts = count_values(tags)
    full = sorted(v for v, c in counts.get("sector", {}).items() if v != "other" and c >= cap_for("sector", v, n))
    roles = sorted(counts.get("role", {}))
    parts = []
    if full:
        parts.append("job sectors already FULL in this cast (pick a job in a different sector): " + ", ".join(full))
    if roles:
        parts.append("job words already used (do not end your job title with any of them): " + ", ".join(roles))
    return "; ".join(parts)


def _modifier_hit(item: str, end: int, t: dict) -> bool:
    """ORW-1389: True when the garment word ending at `end` is a material or style word for the next word (\"knit beanie\", \"fleece
    collar\", \"sweater vest\"): the next word is another garment noun or a garment part."""
    m = re.match(r"[ -]([a-z]+)", (item or "")[end:].lower())
    if not m:
        return False
    nxt = m.group(1)
    nouns = set(t.get("garment-nouns", [])) | {n for g in t.get("garment-groups", {}).values() for n in g} | set(t.get("garment-parts", []))
    return nxt in nouns or nxt.rstrip("s") in nouns


def garment_groups(item: str, skip_modifiers: bool = False) -> list:
    """The garment groups a single wardrobe piece names (top, outer, bottom, shoes, jewelry ...). Two groups in one piece means the
    piece is two things ("a vest over a polo", "sneakers with a gold chain")."""
    found = []
    t = table()
    for g, nouns in t["garment-groups"].items():
        for n in nouns:
            hits = list(re.finditer(r"\b" + re.escape(n).replace("\\ ", "[ -]") + r"s?\b", item or "", re.I))
            if skip_modifiers:
                hits = [h for h in hits if not _modifier_hit(item, h.end(), t)]
            if hits:
                found.append(g)
                break
    return found


def is_multi_garment(item: str) -> bool:
    """True when one wardrobe piece names garments from two different groups and joins them ("a vest over a polo", "sneakers with a gold
    chain"). A belt or scarf beside one garment ("jeans with a plain belt") is allowed."""
    groups = [g for g in garment_groups(item, skip_modifiers=True) if g != "belt-scarf"]
    if len(groups) < 2:
        return False
    return bool(re.search(r"\b(?:" + "|".join(re.escape(j) for j in table()["garment-joiners"]) + r")\b|,", item or "", re.I))


# ── ORW-480: the look fits the life (the engine deal in src/domain/styleFit.ts uses the same numbers) ──────────

def _fit():
    return table()["look-fit"]


def is_big_city(hometown) -> bool:
    city = str(hometown or "").split(",")[0].strip().lower()
    return any(c.lower() == city for c in _fit()["big-cities"])


def life_sector(vocation) -> str:
    return (tag_kind("sector", {"vocation": vocation or ""}) or ["other"])[0]


def life_affluence(vocation) -> float:
    return _fit()["sector-affluence"].get(life_sector(vocation), 1)


def style_fit_weight(family_id: str, vocation=None, hometown=None, age=None) -> float:
    """The fit of a style family to a life: 1 neutral, below about 0.3 a poor fit, above 1 a good one (same maths as styleFitWeight in TS)."""
    f = _fit()
    w = 1.0
    fam = f["family-affluence"].get(family_id)
    if fam is not None:
        gap = abs(fam - life_affluence(vocation))
        w *= 1 if gap <= 0.5 else (0.4 if gap <= 1 else 0.12)
    band = f["family-age"].get(family_id)
    if band and age is not None and (age < band[0] or age > band[1]):
        w *= 0.25
    town = f["family-town"].get(family_id)
    if town == "small" and is_big_city(hometown):
        w *= 0.4
    if town == "big" and hometown and not is_big_city(hometown):
        w *= 0.4
    world = f["family-sector"].get(family_id)  # ORW-563: a family tied to one world is rare outside it (same rule as styleFitWeight in TS)
    if world and life_sector(vocation) not in world:
        w *= 0.25
    if family_id in f["sector-families"].get(life_sector(vocation), []):
        w *= 2
    return w


def _upscale_words(text: str) -> list:
    return [w for w in _fit()["upscale-words"] if re.search(r"\b" + re.escape(w), text or "", re.I)]


_STATE_ABBR = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
               "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky",
               "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri",
               "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
               "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
               "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming"}


def hometown_state(hometown) -> str:
    parts = [p_.strip() for p_ in str(hometown or "").split(",")]
    last = parts[-1] if len(parts) > 1 else ""
    return _STATE_ABBR.get(last.upper(), last)


def climate_misfit(card: dict) -> list:
    """Words that do not fit the hometown's weather or coast: winter layers in a hot state, beach clothes in a cold or inland one."""
    cl = _fit()["climate"]
    state = hometown_state(card.get("hometown"))
    city = str(card.get("hometown") or "").split(",")[0].strip().removeprefix("outside ")  # ORW-1012: weather and coast are the metro's
    phys = card.get("physicalCharacteristics") if isinstance(card.get("physicalCharacteristics"), dict) else {}
    text = field_text(card, "wardrobe") + " | " + str(phys.get("style") or "")
    bad = []
    if state in cl["hot-states"]:
        bad += [w for w in cl["hot-forbid"] if re.search(r"\b" + re.escape(w), text, re.I)]
    if state in cl["cold-states"]:
        bad += [w for w in cl["cold-forbid"] if re.search(r"\b" + re.escape(w), text, re.I)]
    inland = state in cl["inland-states"] or (state == "Texas" and city not in cl["texas-coastal-cities"])
    if inland:
        bad += [w for w in cl["coastal-words"] if re.search(r"\b" + re.escape(w), text, re.I) and w not in bad]
    return bad


def look_fits_life(card: dict) -> list:
    """Why a card's look does not fit its life: [] when it does.
    "family": the dealt style family is a poor fit for the job sector, hometown and age (reported).
    "family-worn": ... and the style line names that family or the wardrobe follows it closely (a rewrite from the person fixes it).
    "upscale": two or more expensive-look words on a modest life. "climate": winter layers in a hot state, beach clothes inland or in a cold state.
    "missing": no wardrobe at all."""
    from src.orwell_style_families import family_for_label, families_mentioned
    out = []
    phys = card.get("physicalCharacteristics") if isinstance(card.get("physicalCharacteristics"), dict) else {}
    text = field_text(card, "wardrobe") + " | " + str(phys.get("style") or "")
    fam = family_for_label(str(card.get("presentation") or ""))
    if fam is not None and style_fit_weight(fam["id"], card.get("vocation"), card.get("hometown"), card.get("age")) < _fit()["min-weight"]:
        out.append("family")
        from src.orwell_style_families import family_keyword_hits
        # the style line (what the portrait reads as the presentation) names the poor-fit family, or the wardrobe follows it closely (two
        # different keywords of that family); one shared keyword ("a button-down") is only plain clothes
        if fam["id"] in families_mentioned(str(phys.get("style") or "")) or family_keyword_hits(fam["id"], field_text(card, "wardrobe")) >= 2:
            out.append("family-worn")
    if life_affluence(card.get("vocation")) <= 0.5 and len(set(_upscale_words(text))) >= 2:
        out.append("upscale")
    if climate_misfit(card):
        out.append("climate")
    if not field_text(card, "wardrobe").strip():
        out.append("missing")
    return out


# ── ORW-563: a look that is a strong outlier for the WHOLE person ────────────────────────────────────────────────
# Not a lean and not a costume: only a look so far from what this life would own that it reads as a generator error (a cottagecore
# cardigan on a rural car-lot salesperson) is flagged. The weight is the ORW-480 fit times two more factors, the family's job world
# and a clash with the person's own background words; under "outlier-weight" it is an outlier.

CODE_LOOK_LIFE = "believability:look-life"
_STORY_FIELDS = ("background", "vocation", "biography", "identityConcept")


def life_fit_weight(family_id: str, card: dict) -> float:
    """style_fit_weight times the family's job world (x0.3 when the job's sector is outside it) and a background clash (x0.3)."""
    f = _fit()
    w = style_fit_weight(family_id, card.get("vocation"), card.get("hometown"), card.get("age"))
    worlds = f.get("family-sectors", {}).get(family_id)
    sector = life_sector(card.get("vocation"))
    if worlds and sector != "other" and sector not in worlds:
        w *= 0.3
    text = " ".join(str(card.get(k) or "") for k in _STORY_FIELDS)
    if any(re.search(r"(?<![a-z])" + re.escape(x), text, re.I) for x in f.get("family-background-clash", {}).get(family_id, [])):
        w *= 0.3
    return w


def look_shows_family(card: dict, family_id: str) -> bool:
    """True when what is written for the card (style line and wardrobe) still wears the dealt family: it names the family, or carries one of its
    tell-tale words. A card with nothing written yet (the engine floor) wears its dealt family by construction. A card whose wardrobe the
    look-fit rewrite already wrote from the person (a worn grey hoodie on a 'preppy' label) does not."""
    from src.orwell_style_families import families_mentioned, family_keyword_hits
    phys = card.get("physicalCharacteristics") if isinstance(card.get("physicalCharacteristics"), dict) else {}
    style = str(phys.get("style") or "")
    wardrobe = field_text(card, "wardrobe")
    if not style.strip() and not wardrobe.strip():
        return True
    return family_id in families_mentioned(style) or family_keyword_hits(family_id, style + " | " + wardrobe) >= 1


def believability_look_life(card: dict) -> list:
    """[CODE_LOOK_LIFE] when the dealt style family is a strong outlier for the whole person AND the written look still wears it, else [].
    The label alone is context: a believable written wardrobe is never flagged."""
    from src.orwell_style_families import family_for_label
    fam = family_for_label(str(card.get("presentation") or ""))
    if fam is None or not look_shows_family(card, fam["id"]):
        return []
    return [CODE_LOOK_LIFE] if life_fit_weight(fam["id"], card) < _fit()["outlier-weight"] else []


def look_candidates(card: dict, taken: set, k: int = 3) -> list:
    """The k best-fitting style family labels for the whole person that no other card holds and that are not outliers (the ORW-563 candidates)."""
    from src.orwell_style_families import STYLE_FAMILIES
    floor = _fit()["min-weight"]
    scored = sorted(((life_fit_weight(f["id"], card), f["label"]) for f in STYLE_FAMILIES if f["label"] not in taken), key=lambda x: (-x[0], x[1]))
    return [lab for w, lab in scored[:k] if w >= floor]


def repick_look(card: dict, taken: set) -> Optional[str]:
    """The family label to re-pick for an outlier: one of the three best candidates, chosen by a stable hash of the card's name (so the same
    card always re-picks the same look, and a cast does not all land on the one best family). None when no plausible family is free."""
    import hashlib
    top = look_candidates(card, taken)
    if not top:
        return None
    return top[int(hashlib.sha256(str(card.get("name") or card.get("id") or "").encode()).hexdigest(), 16) % len(top)]
