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
