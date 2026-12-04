// ORW-1415 item 2 as /play's acceptance test: open every /play surface at every size and mode, and check what the
// browser actually draws (not the source). Allowed before the M2 gate (ORW-1331); it settles nothing on ORW-1415.
//
// Sizes: 375x667, 390x844@3x, 820x1180, 1280x720, 1920x1080, 3840x2160; plus a phone with the keyboard up
// (390x508), 200% zoom (1280x720 at 2x = 640x360 CSS px), 200% text, and Reduce Motion.
// Asserts per surface: inside the visual viewport; no sideways scroll; no text under 11px; every control's centre
// hit-tests to itself and its 44px box overlaps no other control; cards carry a name; no running animation under
// Reduce Motion. Every element marked `data-surface` must be in SURFACES, and every surface in SURFACES must open.
import { expect, test, type Page } from '@playwright/test';

const USER = process.env.PLAY_USER ?? 'admin';
const PASSWORD = process.env.PLAY_PASSWORD ?? 'play-test-pw';

/** Every /play surface. A new surface that is not listed here fails the guard (and names itself). */
const SURFACES = ['status-bar', 'room-strip', 'transcript', 'composer', 'decision-card', 'ceremony-step', 'waiting', 'notice', 'msg-failed', 'logged-out'] as const;

interface Mode {
  name: string;
  width: number;
  height: number;
  scale?: number;
  text200?: boolean;
  reduceMotion?: boolean;
}

const MODES: Mode[] = [
  { name: '375x667', width: 375, height: 667, scale: 2 },
  { name: '390x844@3x', width: 390, height: 844, scale: 3 },
  { name: '820x1180', width: 820, height: 1180, scale: 2 },
  { name: '1280x720', width: 1280, height: 720 },
  { name: '1920x1080', width: 1920, height: 1080 },
  { name: '3840x2160', width: 3840, height: 2160 },
  { name: 'phone keyboard up 390x508', width: 390, height: 508, scale: 3 },
  { name: '200% zoom (1280x720)', width: 640, height: 360, scale: 2 },
  { name: '200% text 390x844', width: 390, height: 844, scale: 3, text200: true },
  { name: 'reduce motion 390x844', width: 390, height: 844, scale: 3, reduceMotion: true },
];

// One sign-in for the whole guard: the login route is rate limited, and 30 logins would trip it.
let cookies: Awaited<ReturnType<ReturnType<Page['context']>['cookies']>> | null = null;
/**
 * Known failures, by class (ORW-1415 S1: the guard lands with what it finds written down, and an entry that stops
 * failing fails too, so the list only shrinks). Each one names the card that decides its fix.
 */
const SHORT_SCREEN = 'page scrolls vertically (the screen is taller than the viewport)';
const KNOWN: Record<string, Record<string, string[]>> = {
  // ORW-1404 (where the decision card lives; Ryne's ruling): on a screen under about 520 CSS px tall, the bars, the card,
  // the notice and the composer together are taller than the viewport, so the page scrolls and the status bar goes off
  // screen. /play does not pick the card's home on short screens before that ruling.
  // The same at 200% text on a phone (every rem doubles) and at 200% zoom with a ceremony step.
  'phone keyboard up 390x508': { game: [SHORT_SCREEN] },
  '200% zoom (1280x720)': { game: [SHORT_SCREEN, 'a "Full classic UI": its 44px box overlaps button "Retry"'], ceremony: [SHORT_SCREEN] },
  '200% text 390x844': { game: [SHORT_SCREEN], ceremony: [SHORT_SCREEN] },
};
const known = (mode: string, t: string) => KNOWN[mode]?.[t] ?? [];

async function signIn(page: Page): Promise<void> {
  if (cookies) {
    await page.context().addCookies(cookies);
    return;
  }
  const r = await page.request.post('/api/auth/login', { data: { username: USER, password: PASSWORD } });
  expect(r.ok()).toBeTruthy();
  cookies = await page.context().cookies();
}

async function withPending(page: Page, pending: Record<string, unknown>) {
  await page.route('**/api/orwell/status', async (route) => {
    const r = await route.fetch();
    const j = await r.json();
    j.pending = pending;
    await route.fulfill({ response: r, json: j });
  });
}

/**
 * Proxy the game socket. `fail-me` is refused (a failed line with Retry); `pause-me` starts a scripted run that pauses
 * the narrator and never ends (the waiting state and the notice stay up). Everything else reaches the real server.
 */
async function scriptSocket(page: Page) {
  await page.routeWebSocket('**/api/ws/session', (ws) => {
    const server = ws.connectToServer();
    let scripted = false;
    ws.onMessage((raw) => {
      const f = JSON.parse(String(raw)) as { t: string; cid?: string; ch?: string; d?: Record<string, unknown> };
      const msg = String(f.d?.message ?? '');
      if (f.t === 'turn' && msg === 'fail-me') {
        ws.send(JSON.stringify({ t: 'error', ch: 'chat', cid: f.cid, d: { code: 'turn-failed' } }));
        return;
      }
      if (f.t === 'turn' && msg === 'pause-me') {
        scripted = true;
        ws.send(JSON.stringify({ t: 'ack', ch: 'chat', cid: f.cid, d: { accepted: true, runId: 'fit-run' } }));
        return;
      }
      if (scripted && f.t === 'subscribe' && f.ch === 'chat') {
        ws.send(JSON.stringify({ t: 'ack', ch: 'chat', cid: f.cid, d: { fromSeq: 0, headSeq: 1, hasRun: true, runId: 'fit-run', running: true } }));
        ws.send(JSON.stringify({ t: 'event', ch: 'chat', seq: 0, d: { type: 'keepalive' } }));
        ws.send(JSON.stringify({ t: 'event', ch: 'chat', seq: 1, d: { type: 'narrator_paused', reason: 'fit', message: 'The house has gone quiet for a moment. Try again shortly.' } }));
        return;
      }
      server.send(raw);
    });
  });
}

/** What the browser draws, checked for every visible surface on the page. Returns one line per violation. */
async function audit(page: Page, reduceMotion: boolean): Promise<{ seen: string[]; bad: string[] }> {
  return page.evaluate(
    ({ listed, reduceMotion }) => {
      const bad: string[] = [];
      const seen: string[] = [];
      const vv = window.visualViewport;
      const vw = vv ? vv.width : window.innerWidth;
      const vh = vv ? vv.height : window.innerHeight;
      const label = (el: Element) => {
        const t = (el.getAttribute('aria-label') || (el as HTMLElement).innerText || el.tagName).trim().replace(/\s+/g, ' ').slice(0, 30);
        return `${el.tagName.toLowerCase()} "${t}"`;
      };
      if (document.documentElement.scrollWidth > window.innerWidth + 1) bad.push(`page scrolls sideways (${document.documentElement.scrollWidth} > ${window.innerWidth})`);
      // The game screen is one viewport tall (the transcript scrolls inside it): a page that scrolls has pushed a bar off screen.
      if (document.documentElement.scrollHeight > window.innerHeight + 1) bad.push('page scrolls vertically (the screen is taller than the viewport)');
      const surfaces = [...document.querySelectorAll<HTMLElement>('[data-surface]')];
      const controls = [...document.querySelectorAll<HTMLElement>('button, a[href], textarea, input, select, [role="button"]')].filter((c) => {
        const r = c.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && getComputedStyle(c).visibility !== 'hidden';
      });
      for (const s of surfaces) {
        const name = s.dataset.surface ?? '';
        if (!listed.includes(name)) bad.push(`surface "${name}" is not in the fit guard's list`);
        seen.push(name);
        s.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        const r = s.getBoundingClientRect();
        if (r.left < -1 || r.top < -1 || r.right > vw + 1 || r.bottom > vh + 1)
          bad.push(`${name}: outside the visual viewport (${Math.round(r.left)},${Math.round(r.top)} to ${Math.round(r.right)},${Math.round(r.bottom)} in ${Math.round(vw)}x${Math.round(vh)})`);
        if (s.scrollWidth > s.clientWidth + 1 && getComputedStyle(s).overflowX !== 'visible') bad.push(`${name}: scrolls sideways (${s.scrollWidth} > ${s.clientWidth})`);
        if ((name === 'decision-card' || name === 'ceremony-step') && !s.getAttribute('aria-label')) bad.push(`${name}: has no accessible name`);
        for (const el of [s, ...s.querySelectorAll<HTMLElement>('*')]) {
          const hasText = [...el.childNodes].some((n) => n.nodeType === 3 && (n.textContent ?? '').trim());
          if (!hasText) continue;
          const px = parseFloat(getComputedStyle(el).fontSize);
          if (px < 11) bad.push(`${name}: text under 11px (${px}px) in ${label(el)}`);
        }
      }
      for (const c of controls) {
        c.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        const r = c.getBoundingClientRect();
        const cx = r.left + r.width / 2;
        const cy = r.top + r.height / 2;
        if (cx >= 0 && cy >= 0 && cx <= vw && cy <= vh) {
          const hit = document.elementFromPoint(cx, cy);
          if (!hit || !(hit === c || c.contains(hit))) bad.push(`${label(c)}: its centre hits ${hit ? label(hit) : 'nothing'}`);
        }
        if (c.tagName !== 'TEXTAREA' && c.tagName !== 'INPUT' && (r.width < 44 || r.height < 44)) bad.push(`${label(c)}: smaller than 44px (${Math.round(r.width)}x${Math.round(r.height)})`);
        const w = Math.max(r.width, 44);
        const h = Math.max(r.height, 44);
        const box = { l: cx - w / 2, t: cy - h / 2, r: cx + w / 2, b: cy + h / 2 };
        for (const o of controls) {
          if (o === c || o.contains(c) || c.contains(o)) continue;
          const q = o.getBoundingClientRect();
          if (q.left < box.r - 0.5 && q.right > box.l + 0.5 && q.top < box.b - 0.5 && q.bottom > box.t + 0.5) bad.push(`${label(c)}: its 44px box overlaps ${label(o)}`);
        }
      }
      if (reduceMotion) {
        const running = document.getAnimations().filter((a) => a.playState === 'running');
        if (running.length) bad.push(`${running.length} animation(s) still running under Reduce Motion`);
      }
      return { seen, bad: [...new Set(bad)] };
    },
    { listed: [...SURFACES] as string[], reduceMotion },
  );
}

async function open(page: Page, m: Mode, url = '/play') {
  await page.setViewportSize({ width: m.width, height: m.height });
  if (m.reduceMotion) await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto(url);
  if (m.text200) await page.addStyleTag({ content: 'html { font-size: 200% !important; }' });
}

const allSeen = new Set<string>();

for (const m of MODES) {
  test.describe(`fit guard at ${m.name}`, () => {
    test.use({ viewport: { width: m.width, height: m.height }, deviceScaleFactor: m.scale ?? 1 });

    test('the game screen with a card, a failed line, the held wait and a notice', async ({ page }) => {
      await signIn(page);
      const st = (await (await page.request.get('/api/orwell/state')).json()) as { house?: Array<{ id: string; name: string }> };
      await withPending(page, { kind: 'nominations', prompt: 'Nominate two houseguests.', options: (st.house ?? []).slice(0, 4).map((h) => ({ id: h.id, name: h.name })) });
      await scriptSocket(page);
      await open(page, m);
      await expect(page.getByTestId('decision-card')).toBeVisible();
      await expect(page.getByTestId('room-strip')).toBeVisible();
      const box = page.getByLabel('Say or do something');
      await box.fill('fail-me');
      await page.getByTestId('send').click();
      await expect(page.getByTestId('msg-failed')).toBeVisible();
      await box.fill('pause-me');
      await page.getByTestId('send').click();
      await expect(page.getByTestId('waiting')).toBeVisible();
      await expect(page.getByTestId('notice')).toBeVisible();
      const r = await audit(page, !!m.reduceMotion);
      r.seen.forEach((s) => allSeen.add(s));
      expect(r.bad, r.bad.join('\n')).toEqual(known(m.name, 'game'));
    });

    test('a ceremony watch step', async ({ page }) => {
      await signIn(page);
      await withPending(page, { kind: 'ceremony-step', text: 'The veto holder walks to the front of the room.', ceremony: { kind: 'veto', step: 1, of: 3 } });
      await open(page, m);
      await expect(page.getByTestId('ceremony-step')).toBeVisible();
      const r = await audit(page, !!m.reduceMotion);
      r.seen.forEach((s) => allSeen.add(s));
      expect(r.bad, r.bad.join('\n')).toEqual(known(m.name, 'ceremony'));
    });

    test('signed out mid-game', async ({ page }) => {
      await signIn(page);
      await page.route('**/api/orwell/game-session', (route) => route.fulfill({ status: 401, body: '{}' }));
      await open(page, m);
      await expect(page.getByTestId('logged-out')).toBeVisible();
      const r = await audit(page, !!m.reduceMotion);
      r.seen.forEach((s) => allSeen.add(s));
      expect(r.bad, r.bad.join('\n')).toEqual(known(m.name, 'signedOut'));
    });
  });
}

test('every listed surface was opened at least once', () => {
  expect(SURFACES.filter((s) => !allSeen.has(s))).toEqual([]);
});
