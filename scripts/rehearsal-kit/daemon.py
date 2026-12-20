"""A-11 play daemon: file mailbox. req.json={"n":int,"text":str|null,"card":{"pick":[idx...],"text":str}|null,"shot":bool}
resp.json={"n","bubbles":[..new AI bubbles raw..],"card":{title,opts}|null,"status":{...},"secs":float}
usage: daemon.py RUN_DIR [LAST_N] [--account-file PATH]  (the flag: a server with login on; PATH is JSON {"username","password"[,"server"]}, read in code, never printed)"""
import argparse, json, os, sys, time, re
from playwright.sync_api import sync_playwright
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sync_lib  # noqa: E402  (ORW-1747: bubbles_since, the chapter-switch-safe way to find a turn's reply)

def _rig_base(run):
    """The front-end base URL for this run's slot: the run's own slot.env RIG_BASE is authoritative (an exported RIG_BASE that disagrees is refused); the environment is used only when there is no slot.env, then the slot-1 default (a run staged before slots existed has no slot.env)."""
    import shlex
    rec = None
    try:   # the run's own slot.env is authoritative: a stray exported RIG_BASE must never point the daemon at the other rig
        for ln in open(f"{run}/slot.env"):
            k, _, v = ln.strip().partition("=")
            if k == "RIG_BASE" and v: rec = shlex.split(v)[0]
    except OSError: pass
    env = os.environ.get("RIG_BASE")
    if rec and env and env != rec: sys.exit(f"FATAL: RIG_BASE={env} disagrees with this run's slot.env ({rec}); refusing to drive the wrong rig")
    return rec or env or "http://127.0.0.1:17000"  # slot-1 default (a run staged before slots existed has no slot.env)
def _load_account(path, base):
    """ORW-908: (username, password) from the account file. No message here carries the path or anything read from the file."""
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f: d = json.load(f)
        user, password, server = d["username"], d["password"], d.get("server") or ""
        if not all(isinstance(v, str) for v in (user, password, server)): raise TypeError
    except Exception as e:
        sys.exit(f'FATAL: cannot use the account file ({type(e).__name__}): it must be a JSON object with "username" and "password" strings')
    if server and server.rstrip("/") != base.rstrip("/"):
        sys.exit("FATAL: the account file's server is not this run's front end (slot.env, else RIG_BASE); refusing to send the login there")
    return user, password

def _login(request, base, user, password):
    """ORW-908: sign the browser context in (its cookie carries to the page and the status reads). Only a status code or an error type is ever reported."""
    try:
        r = request.post(base + "/api/auth/login", data={"username": user, "password": password, "remember": False}, max_redirects=0, timeout=60000)
        status = r.status; body = r.json() if status == 200 else {}
    except Exception as e:
        sys.exit(f"FATAL: login failed ({type(e).__name__})")
    if body.get("requires_totp"): sys.exit("FATAL: login failed: the account asks for a 2FA code, which the daemon cannot give")
    if not body.get("ok"): sys.exit(f"FATAL: login failed (HTTP {status})")

_ap = argparse.ArgumentParser(add_help=False, allow_abbrev=False); _ap.add_argument("--account-file")
_flags, sys.argv[1:] = _ap.parse_known_args(sys.argv[1:])   # what is left (run dir, optional last turn) is read as before
RUN = sys.argv[1]; BASE = _rig_base(RUN)
ACCOUNT = _load_account(_flags.account_file, BASE) if _flags.account_file else None
REQ, RESP = f"{RUN}/req.json", f"{RUN}/resp.json"
turnlog = open(f"{RUN}/turnlog.txt", "a"); transcript = open(f"{RUN}/transcript.txt", "a")
turns_log = open(f"{RUN}/turns.jsonl", "a")   # ORW-109: one JSON line per turn (judge_transcript.py reads it)
def log(s): turnlog.write(s + "\n"); turnlog.flush()
from playwright.sync_api import Error as PlaywrightError
CLICK_MS = 5000   # ORW-932: no click may wait out Playwright's 30 s default and then kill the driver
def click(do):
    """Run one bounded click or key press; False (never an exception) when the element would not take it."""
    try: do(); return True
    except PlaywrightError: return False
BUB = """() => [...document.querySelectorAll('#chat-history .msg-ai')].map(el => { const c = el.cloneNode(true);
  c.querySelectorAll('.thinking-content,.thinking,[class*=thinking],.msg-footer').forEach(n=>n.remove());
  return {txt:(c.innerText||'').trim(), think:!!el.querySelector('.thinking-content,.thinking,[class*=thinking]'), done:!!el.querySelector('.msg-footer')}; })"""
CARD = """() => { const d=document.querySelector('#orwell-decision-card'); if(!d) return null;
  return {title:(d.querySelector('.odec-title')||{}).innerText||'', opts:[...d.querySelectorAll('.odec-opt')].map(o=>o.innerText.trim()), hasText:!!d.querySelector('textarea')}; }"""
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(viewport={"width":1440,"height":900})
    ctx.add_init_script("""(()=>{window.__ann=[];const d=window.dispatchEvent.bind(window);window.dispatchEvent=function(e){try{if(e&&e.type==='orwell:announcements'){window.__ann.push({t:Date.now(),n:(e.detail&&e.detail.announcements||[]).map(a=>a.id+':'+a.kind+':'+(a.headline||'').slice(0,50))});}}catch(_){ }return d(e)};})()""")
    if ACCOUNT: _login(ctx.request, BASE, *ACCOUNT)
    page = ctx.new_page()
    page.goto(BASE + "/", wait_until="load", timeout=60000); page.wait_for_timeout(6000)
    last = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    if len(sys.argv) <= 2:   # a restart must not replay the last mailbox request: resume after the durable acknowledgment
        try: last = int(json.load(open(RESP))["n"])
        except Exception: pass
    print("DAEMON READY", flush=True)
    while True:
        time.sleep(0.8)
        if not os.path.exists(REQ): continue
        try: req = json.load(open(REQ))
        except Exception: continue
        if req["n"] <= last: continue
        last = req["n"]; t0 = time.time(); pre = [x["txt"] for x in page.evaluate(BUB)]
        if req.get("reload"): page.reload(wait_until="load"); page.wait_for_timeout(5000)
        c = req.get("card")
        notes = []   # ORW-932: what could not be clicked this turn, reported in resp.json, turns.jsonl and turnlog.txt
        def note(s): notes.append(s); log(f"{last}\tNOTE {s}"); print("turn", last, "note:", s, flush=True)
        if c:
            opts = page.query_selector_all("#orwell-decision-card .odec-opt")
            picked = True
            for i in c.get("pick", []):
                if i < len(opts):
                    if click(lambda: opts[i].click(timeout=CLICK_MS)): page.wait_for_timeout(150)
                    else: picked = False; note(f"card option {i} not clickable")
            if c.get("text"):
                ta = page.query_selector("#orwell-decision-card textarea")
                if ta: ta.fill(c["text"])
            if page.query_selector("#orwell-decision-card .odec-confirm"):
                if not picked: note("card not confirmed: a pick failed")   # never confirm a choice other than the one asked for
                elif not click(lambda: page.click("#orwell-decision-card .odec-confirm", timeout=CLICK_MS)): note("card not confirmed: Confirm not clickable")
            log(f"{last}\tCARD {c}\t{time.strftime('%H:%M:%S')}")
        if req.get("text"):
            page.fill("#message", req["text"]); page.wait_for_timeout(300)
            if page.evaluate("document.querySelector('.send-btn')?.getAttribute('data-mode')") != "send": page.keyboard.press("Enter")
            elif not click(lambda: page.click(".send-btn", timeout=CLICK_MS)):
                if click(lambda: page.press("#message", "Enter", timeout=CLICK_MS)): note("send button not clickable: pressed Enter")
                else: note("message not sent: neither the send button nor Enter worked")
            log(f"{last}\t{req['text']}\t{time.strftime('%H:%M:%S')}")
        page.wait_for_timeout(3000)
        stable = 0; prev = None
        while time.time() - t0 < req.get("timeout", 240):
            page.wait_for_timeout(2000)
            bs = page.evaluate(BUB); sig = json.dumps([x["txt"] for x in bs])
            busy = page.evaluate("!!document.querySelector('.send-btn[data-mode=\"streaming\"]')")   # the UI's real active-generation state
            fresh = bool(sync_lib.bubbles_since(pre, bs)) or not req.get("text")   # a text turn is finished only once a NEW bubble exists (a failed submission must not report the previous reply)
            if sig == prev and not busy and fresh and (not bs or bs[-1]["done"] or fresh or stable > 4): stable += 1
            else: stable = 0
            prev = sig
            if stable >= 3: break
        bs = page.evaluate(BUB); new = sync_lib.bubbles_since(pre, bs)
        card = page.evaluate(CARD)
        st = {}
        try: st = ctx.request.get(BASE + "/api/orwell/status").json()
        except Exception as e: st = {"err": str(e)}
        # ORW-109: also the board and the presence strip (what the player's screens read), so a played run can be judged afterwards turn by turn
        # (scripts/live-run/judge_transcript.py). A failed read is left out (unknown), never invented.
        board = where = None
        try: board = ctx.request.get(BASE + "/api/orwell/state").json()
        except Exception: board = None
        try: where = ctx.request.get(BASE + "/api/orwell/whereabouts").json()
        except Exception: where = None
        try: hud_tod = page.evaluate("document.querySelector('#os-tod')?.innerText || null")   # the day part the player SEES on the HUD (T14)
        except Exception: hud_tod = None
        if req.get("shot", True): page.screenshot(path=f"{RUN}/shots/t{last:03d}.png", full_page=False)
        for x in new: transcript.write(f"--- turn {last} ---\n{x['txt']}\n"); 
        transcript.flush()
        chy = page.evaluate("[...document.querySelectorAll('.ow-chyron')].map(e=>e.innerText.replace(/\\n/g,' | '))"); ann = page.evaluate("window.__ann||[]")
        json.dump({"n": last, "chyron_dom": chy, "ann_events": ann, "bubbles": [x["txt"] for x in new], "notes": notes, "thinkSeen": any(x["think"] for x in new), "card": card, "status": st, "secs": round(time.time()-t0,1)}, open(RESP + ".tmp", "w")); os.replace(RESP + ".tmp", RESP)
        # ORW-109: keep EVERY turn (resp.json holds only the latest): the player's message, the card the player answered, the new public bubbles and the three screen reads.
        turns_log.write(json.dumps({"n": last, "msg": req.get("text"), "card_req": c, "notes": notes, "bubbles": [x["txt"] for x in new], "card": card, "state": board, "status": st,
                                    "whereabouts": where, "hud_tod": hud_tod, "secs": round(time.time() - t0, 1), "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n"); turns_log.flush()
        print("turn", last, "done", round(time.time()-t0), flush=True)
