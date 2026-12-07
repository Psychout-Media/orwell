"""ORW-1415 S1: the list of every surface the classic front end can open, shared by the fit guard and its list gate.

A new `OrwellWindowKit.create` / `OrwellSheetKit.create` call needs an entry here (SURFACES, keyed by the id it passes) or the list gate fails and names it.
Each entry holds `open` (JS run in the booted page) and `api` (answers for the reads that surface makes; there is no engine). `root` defaults to `#<id>`; `returns_to` lists the ids focus may go back to besides the composer.
No names: roles only.
"""
import os
import re

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS_DIR = os.path.join(FRONTEND, "static", "js")

_LONG = "A long remembered line that has to wrap inside the window that holds it. " * 6
PORTRAIT = ("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='768' height='1024'>"
            "<rect width='768' height='1024' fill='%23567'/></svg>")
_ROSTER = [{"id": "npc:%d" % i, "name": "Houseguest Number %d" % i, "status": "active", "portrait": PORTRAIT} for i in range(1, 12)]
_ROSTER_API = {"/api/orwell/roster": {"roster": _ROSTER}}

SURFACES = {
    "styled-confirm-overlay": {"open": "() => { window.uiModule.styledConfirm('End this season? Every house, deal and memory in it is archived.', { danger: true, confirmText: 'End the season' }); }"},
    "styled-prompt-overlay": {"open": "() => { window.uiModule.styledPrompt('Give this chat a new name.', { defaultValue: 'A chat' }); }"},
    "archive-modal": {"open": "() => { window.sessionModule.openArchive(); }"},
    "vision-editor": {
        "api": {"/api/upload/fit/vision": {"text": _LONG}},
        "open": """async () => { const m = await import('/static/js/chatRenderer.js'); const w = document.createElement('div'); w.className = 'msg msg-user';
          w.innerHTML = '<div class="body">photo</div>'; document.getElementById('chat-history').appendChild(w);
          m.updateMessageAttachments(w, [{ id: 'fit', name: 'photo.png', mime: 'image/png' }]); w.querySelector('.attach-ocr-btn').click(); }""",
    },
    "theme-modal": {"open": "() => { window.themeModule.togglePopup(); }"},
    "settings-modal": {"open": "async () => { const m = await import('/static/js/settings.js'); await m.open(); }"},
    "orwell-onboarding": {"open": "() => { window.__fitOnboarding(); }"},
    "orwell-portrait-viewer": {"open": "() => { window.OrwellPortraitViewer.open('npc:1', null, { name: 'Houseguest Number 1', portrait: %r }); }" % PORTRAIT},
    "orwell-memory": {
        "api": {"/api/orwell/knowledge": {"items": [{"subject": {"id": "npc:%d" % i, "name": "Houseguest Number %d" % i}, "content": _LONG, "source": "told"} for i in range(1, 6)]}},
        "open": "() => { window._orwellMemoryEnsure(); }",
    },
    "orwell-hall-of-fame": {
        "api": {"/api/orwell/hall-of-fame": {"seasons": [{"season": i, "winner": "Houseguest Number %d" % i, "weeks": 12, "placement": "jury"} for i in range(1, 8)]}},
        "open": "() => { document.getElementById('sidebar-hall-btn').click(); }",
        "returns_to": ["sidebar-hall-btn", "hamburger-btn"],  # its opener; on a phone the drawer's own button
    },
    "orwell-dossier": {
        "api": {"/api/orwell/dossier/": {"found": True, "id": "npc:1", "name": "Houseguest Number 1", "status": "active", "isPlayer": False, "portrait": PORTRAIT,
                                         "persona": {"biography": _LONG * 2}, "history": [{"type": "conversation", "content": _LONG} for _ in range(6)], "deals": [], "alliances": []}},
        "open": "() => { window.OrwellDossier.open('npc:1', document.activeElement); }",
    },
    "orwell-finale": {
        "api": dict(_ROSTER_API, **{
            "/api/orwell/state": {"started": True},
            "/api/orwell/finale": {"finale": {"stage": "vote", "finalists": _ROSTER[:2], "reveals": [{"juror": _ROSTER[i], "votedFor": _ROSTER[i % 2]} for i in range(2, 11)]}},
        }),
        "open": "async () => { window._orwellFinaleEnsure(); await window.orwellRefreshFinale(); window._orwellFinaleEnsure(); }",
    },
    # the window polls the game state and takes itself down unless the season is over: say it is, or the poll races the measurement
    "orwell-new-season": {"api": {"/api/orwell/state": {"started": True, "finished": True}}, "open": "() => { window._orwellNewSeasonShow('post-season'); }"},
    "orwell-cast": {"api": _ROSTER_API, "open": "() => { window._orwellCastEnsure(); }"},
    "orwell-retro": {
        "api": {"/api/orwell/state": {"started": True},
                "/api/orwell/recap": {"recap": {"finished": True, "winner": {"name": "Houseguest Number 1"}, "weeksPlayed": 12, "placement": "jury", "highlights": [_LONG] * 6}}},
        "open": "async () => { window._orwellRetroEnsure(); await window._orwellRetroTick(); }",
    },
    "orwell-headshot": {
        "api": {"/api/orwell/state": {"started": False, "casting": {"missing": ["castPhoto"]}},
                "/api/orwell/portrait/intake": {"present": True, "mode": "reference", "finalized": False, "candidates": 0}},
        "open": """() => { const w = document.createElement('div'); w.className = 'msg msg-ai'; w.innerHTML = '<div class="body">Send us a photo.</div>';
          document.getElementById('chat-history').appendChild(w); window.dispatchEvent(new CustomEvent('orwell:gamechanged')); }""",
    },
    "orwell-decision-sheet": {
        "root": "#orwell-decision-sheet",
        "open": """() => { const options = []; for (let i = 1; i <= 9; i++) options.push({ id: 'npc:' + i, name: 'Houseguest Number ' + i });
          window.dispatchEvent(new CustomEvent('orwell:pending', { detail: { pending: { kind: 'nominations', binding: true, pick: 2, options,
            prompt: 'You hold the power this week. Choose the two houseguests you are putting up for eviction.' } } })); }""",
    },
    # Not kit windows (S8 moves search onto the kit): listed so the guard opens them too.
    "search-overlay": {"root": "#search-overlay .search-popup", "open": "() => { document.getElementById('sidebar-search-btn').click(); }"},
    "sidebar-drawer": {"root": "#sidebar", "phone_only": True, "open": "() => { document.getElementById('hamburger-btn').click(); }"},
}

#: Listed surfaces that are not made by a kit create call.
NOT_KIT = {"search-overlay", "sidebar-drawer"}
#: Kit create calls the player's app never loads, with the reason.
EXEMPT_FILES = {"orwellElements.js": "the element-kit reference page (element_kit_demo.html), not the game"}

_CREATE = r"\b(?:%s)\s*\.\s*create\s*\(\s*\{"


def kit_create_ids(sources):
    """{id or '?file:line': file} for every window / sheet create call in `sources` ({filename: text})."""
    out = {}
    for name, raw in sources.items():
        text = re.sub(r"(?m)^[ \t]*//.*$", "", raw)  # a create call quoted in a comment is not a window
        aliases = ["OrwellWindowKit", "OrwellSheetKit"] + re.findall(r"\b(\w+)\s*=\s*[^;\n]*?window\.Orwell(?:Window|Sheet)Kit\s*(?::\s*null)?\s*;", text)
        for m in re.finditer(_CREATE % "|".join(sorted(set(aliases))), text):
            head = re.sub(r"//[^\n]*", "", text[m.end(): m.end() + 900])
            found = re.search(r"(?:^|[,{\s])id\s*:\s*(['\"]([\w-]+)['\"]|([A-Za-z_]\w*))", head)
            ident = None
            if found and found.group(2):
                ident = found.group(2)
            elif found:
                const = re.search(r"\bconst\s+%s\s*=\s*['\"]([\w-]+)['\"]" % found.group(3), text)
                ident = const.group(1) if const else None
            out[ident or "?%s:%d" % (name, text.count("\n", 0, m.start()) + 1)] = name
    return out


def app_sources():
    out = {}
    for root, _, files in os.walk(JS_DIR):
        for f in files:
            if f.endswith(".js") and f not in EXEMPT_FILES and f not in ("orwellWindow.js", "orwellSheet.js"):
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    out[f] = fh.read()
    return out
