"""Shared scanners for the two front-end class lints (ORW-1402, ORW-1403).

Pure functions over source text, so the tests can feed them synthetic input.
"""
import glob
import os
import re

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(FRONTEND, "static")

# Properties only the window kit may set on its own classes and ids (colour and material stay allowed).
KIT_OWNED_PROPS = re.compile(
    r"^(position|top|left|right|bottom|inset(-[a-z]+)*|width|height|(min|max)-(width|height)"
    r"|overflow(-[xy])?|z-index)$"
)
KIT_CLASS = re.compile(r"\.ow-(window|body|sheet)(?![\w-])")
SEED_KIT_IDS = {"styled-confirm-overlay", "styled-prompt-overlay", "settings-modal"}


def kit_window_ids(js_sources):
    """Ids passed to a kit window create call, plus the seeded ones."""
    ids = set(SEED_KIT_IDS)
    for text in js_sources:
        for m in re.finditer(r"OrwellWindowKit\.create\(\{(.{0,400}?)\}\)", text, re.S):
            ids.update(re.findall(r"\bid:\s*['\"]([\w-]+)['\"]", m.group(1)))
    return ids


def _strip_comments(css):
    return re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), css, flags=re.S)


def iter_rules(css):
    """Yield (line, selector_text, [(prop, value)]) for each plain or nested style rule."""
    css = _strip_comments(css)
    for m in re.finditer(r"([^{};]+)\{([^{}]*)\}", css):
        sel = m.group(1).strip()
        if sel.startswith("@"):
            continue
        line = css.count("\n", 0, m.start(1) + (len(m.group(1)) - len(m.group(1).lstrip()))) + 1
        decls = []
        for d in m.group(2).split(";"):
            if ":" in d:
                p, v = d.split(":", 1)
                decls.append((p.strip().lower(), v.strip()))
        yield line, sel, decls


def kit_geometry_violations(css, kit_ids):
    """(line, selector, prop) for each geometry/overflow/z-index declaration on a kit class or id."""
    id_rx = re.compile(r"#(" + "|".join(re.escape(i) for i in sorted(kit_ids)) + r")(?![\w-])") if kit_ids else None
    out = []
    for line, sel, decls in iter_rules(css):
        for one in (s.strip() for s in sel.split(",")):
            if not (KIT_CLASS.search(one) or (id_rx and id_rx.search(one))):
                continue
            for prop, _ in decls:
                if KIT_OWNED_PROPS.match(prop):
                    out.append((line, " ".join(one.split()), prop))
    return out


def kit_geometry_important(css, kit_ids):
    """ORW-1402: (line, selector, prop) for each kit-owned declaration written with !important."""
    id_rx = re.compile(r"#(" + "|".join(re.escape(i) for i in sorted(kit_ids)) + r")(?![\w-])") if kit_ids else None
    out = []
    for line, sel, decls in iter_rules(css):
        for one in (s.strip() for s in sel.split(",")):
            if not (KIT_CLASS.search(one) or (id_rx and id_rx.search(one))):
                continue
            out += [(line, " ".join(one.split()), prop) for prop, val in decls if KIT_OWNED_PROPS.match(prop) and "!important" in str(val)]
    return out


def forms_without_novalidate(text):
    """Line numbers of <form> tags or createElement('form') calls with no novalidate."""
    bad = []
    for m in re.finditer(r"<form\b([^>]*)>", text, re.I):
        if not re.search(r"\bnovalidate\b", m.group(1), re.I):
            bad.append(text.count("\n", 0, m.start()) + 1)
    for m in re.finditer(r"createElement\(\s*['\"]form['\"]\s*\)", text):
        tail = text[m.end(): m.end() + 400]
        if not re.search(r"noValidate\s*=\s*true|setAttribute\(\s*['\"]novalidate", tail):
            bad.append(text.count("\n", 0, m.start()) + 1)
    return bad


def read_all(pattern):
    out = {}
    for f in sorted(glob.glob(pattern, recursive=True)):
        with open(f, encoding="utf-8") as fh:
            out[os.path.relpath(f, FRONTEND)] = fh.read()
    return out


# --- ORW-1412: content revealed by :hover must also be reachable by keyboard and by finger ---

_FOCUS = re.compile(r":focus(-within|-visible)?(?![\w-])")
_TOUCH_MEDIA = re.compile(r"hover:\s*none|pointer:\s*coarse")


def rules_with_media(css):
    """Yield (line, selector, {prop: value}, media) for each style rule; media is the enclosing @-preludes."""
    css = _strip_comments(css)
    stack, start = [], 0
    for m in re.finditer(r"[{};]", css):
        chunk = css[start:m.start()]
        if m.group(0) == "{":
            lead = len(chunk) - len(chunk.lstrip())
            stack.append((chunk.strip(), css.count("\n", 0, start + lead) + 1, m.end()))
        elif m.group(0) == "}" and stack:
            sel, line, body_start = stack.pop()
            if not sel.startswith("@"):
                decls = {}
                for d in css[body_start:m.start()].split(";"):
                    if ":" in d:
                        p, v = d.split(":", 1)
                        decls[p.strip().lower()] = v.replace("!important", "").strip().lower()
                yield line, sel, decls, " ".join(s for s, _, _ in stack if s.startswith("@"))
        start = m.end()


def _target(selector):
    """The element a selector styles: its last compound, without the interaction pseudo-classes."""
    flat = re.sub(r":(hover|focus-within|focus-visible|focus|active)(?![\w-])", "", selector)
    return re.split(r"\s*[>+~]\s*|\s+(?![^(]*\))", flat.strip())[-1]


def _hides(decls):
    out = set()
    if re.fullmatch(r"0(\.0+)?", decls.get("opacity", "")):
        out.add("opacity")
    if decls.get("visibility") == "hidden":
        out.add("visibility")
    if decls.get("display") == "none":
        out.add("display")
    if decls.get("color") == "transparent":
        out.add("color")
    for p in ("width", "max-height"):
        if decls.get(p) in ("0", "0px"):
            out.add(p)
    return out


def _shows(decls):
    return {p for p in ("opacity", "visibility", "display", "color", "width", "max-height")
            if p in decls and p not in _hides(decls)}


def hover_reveal_gaps(css):
    """(line, selector, missing) for each :hover rule revealing something hidden at rest with no
    focus twin ("keyboard") or no `(hover: none)` / coarse-pointer twin ("touch")."""
    rules = [(line, [" ".join(s.split()) for s in sel.split(",")], decls, media)
             for line, sel, decls, media in rules_with_media(css)]
    hidden, keyboard, touch = {}, {}, {}
    for _, sels, decls, media in rules:
        for one in sels:
            if _TOUCH_MEDIA.search(media):
                touch.setdefault(_target(one), set()).update(_shows(decls))
            if _FOCUS.search(one):
                keyboard.setdefault(_target(one), set()).update(_shows(decls))
            elif not media and ":hover" not in one:
                hidden.setdefault(_target(one), set()).update(_hides(decls))
    out = []
    for line, sels, decls, _ in rules:
        for one in sels:
            if ":hover" not in one:
                continue
            t = _target(one)
            kinds = _shows(decls) & hidden.get(t, set())
            if not kinds:
                continue
            for name, twins in (("keyboard", keyboard), ("touch", touch)):
                if not kinds & twins.get(t, set()):
                    out.append((line, one, name))
    return out
