import { expect, test, type Page } from '@playwright/test';

const USER = process.env.PLAY_USER ?? 'admin';
const PASSWORD = process.env.PLAY_PASSWORD ?? 'play-test-pw';

async function signIn(page: Page): Promise<void> {
  const r = await page.request.post('/api/auth/login', { data: { username: USER, password: PASSWORD } });
  expect(r.ok()).toBeTruthy();
}

const userBubbles = (page: Page) => page.getByTestId('msg-user');
const aiBubbles = (page: Page) => page.getByTestId('msg-ai');

test('logged out: /play sends you to sign in, never a blank page', async ({ browser, baseURL }) => {
  const ctx = await browser.newContext({ baseURL });
  const page = await ctx.newPage();
  await page.goto('/play');
  await expect(page).toHaveURL(/\/login/);
  await ctx.close();
});

test('/play loads the bound game from history without errors', async ({ page }) => {
  await signIn(page);
  const consoleErrors: string[] = [];
  page.on('pageerror', (e) => consoleErrors.push(String(e)));
  await page.goto('/play');
  await expect(page.getByTestId('status-bar')).toBeVisible();
  await expect(page.getByTestId('transcript')).toBeVisible();
  // The room strip reads /api/orwell/whereabouts (ORW-768): /state no longer carries it.
  await expect(page.getByTestId('room-strip')).toBeVisible();
  await page.reload();
  await expect(page.getByTestId('transcript')).toBeVisible();
  expect(consoleErrors).toEqual([]);
});

test('load, send, stream, reload: no lost or doubled messages', async ({ page }) => {
  await signIn(page);
  const consoleErrors: string[] = [];
  page.on('pageerror', (e) => consoleErrors.push(String(e)));

  await page.goto('/play');
  await expect(page.getByTestId('status-bar')).toBeVisible();
  await expect(page.getByTestId('transcript')).toBeVisible();
  await expect(page.getByTestId('room-strip')).toBeVisible();
  const before = { u: await userBubbles(page).count(), a: await aiBubbles(page).count() };

  const marker = `smoke-${Date.now()}`;
  await page.getByLabel('Say or do something').fill(`I wave hello ${marker}`);
  await page.getByTestId('send').click();

  // The held reply (ADR 0023): a visible wait with a timer ("checking the scene"), then the whole reply, then a stored bubble.
  await expect(page.getByTestId('msg-live')).toBeVisible();
  await expect(page.getByTestId('waiting')).toBeVisible();
  await expect(page.getByTestId('msg-live')).toHaveCount(0, { timeout: 30_000 });
  await expect(userBubbles(page)).toHaveCount(before.u + 1);
  await expect(aiBubbles(page)).toHaveCount(before.a + 1);
  const last = aiBubbles(page).last();
  await expect(last).toContainText(`I wave hello ${marker}`);
  // Reasoning never lands in the public bubble.
  await expect(last.locator('.md-block')).not.toContainText('Production notes');

  // Reload rebuilds from history: same counts, same text, no duplicates.
  await page.reload();
  await expect(aiBubbles(page)).toHaveCount(before.a + 1);
  await expect(userBubbles(page)).toHaveCount(before.u + 1);
  await expect(aiBubbles(page).last()).toContainText(`I wave hello ${marker}`);
  const texts = await aiBubbles(page).allInnerTexts();
  expect(new Set(texts).size).toBe(texts.length);
  expect(consoleErrors).toEqual([]);
});

test('reload while a reply is streaming: the turn is reconciled by clientMsgId, not lost or doubled', async ({ page }) => {
  await signIn(page);
  await page.goto('/play');
  await expect(page.getByTestId('transcript')).toBeVisible();
  const before = { u: await userBubbles(page).count(), a: await aiBubbles(page).count() };

  const marker = `midflight-${Date.now()}`;
  await page.getByLabel('Say or do something').fill(`Mid-flight turn ${marker}`);
  await page.getByTestId('send').click();
  await expect(page.getByTestId('msg-live')).toBeVisible();
  await page.reload();

  await expect(aiBubbles(page)).toHaveCount(before.a + 1, { timeout: 45_000 });
  await expect(userBubbles(page)).toHaveCount(before.u + 1);
  await expect(page.getByTestId('msg-live')).toHaveCount(0);
  await expect(aiBubbles(page).last()).toContainText(`Mid-flight turn ${marker}`);
  // And the server agrees: exactly one user row with this text.
  const hist = await (await page.request.get(`/api/history/${await sessionId(page)}`)).json();
  const mine = (hist.history as Array<{ role: string; content: string }>).filter((m) => m.role === 'user' && String(m.content).includes(marker));
  expect(mine).toHaveLength(1);
});

async function sessionId(page: Page): Promise<string> {
  const r = await page.request.get('/api/orwell/game-session');
  return ((await r.json()) as { sessionId: string }).sessionId;
}

/** Simulate the engine's pending card at the network edge: /status carries it (ORW-768); the decision goes up the socket. */
async function withPending(page: Page, pending: (house: Array<{ id: string; name: string }>) => Record<string, unknown>) {
  const st = (await (await page.request.get('/api/orwell/state')).json()) as { house?: Array<{ id: string; name: string }> };
  const p = pending((st.house ?? []).slice(0, 4));
  await page.route('**/api/orwell/status', async (route) => {
    try {
      const r = await route.fetch();
      const j = await r.json();
      j.pending = p;
      await route.fulfill({ response: r, json: j });
    } catch (e) {
      // ORW-1516: the page can move on (a reload, a navigation, the test ending) while a status request is in flight; Playwright then disposes that response and
      // `r.json()` rejects with "Response has been disposed". That request is no longer wanted: let it go. Any other failure still fails the test.
      if (!/disposed|closed|aborted|Target page/i.test(String(e))) throw e;
    }
  });
}

/** Proxy the game socket; capture `decision` and hidden-cue `turn` frames and answer them here (they never reach the engine). */
async function captureSocket(page: Page) {
  const seen = { decisions: [] as Array<Record<string, unknown>>, cues: [] as string[] };
  await page.routeWebSocket('**/api/ws/session', (ws) => {
    const server = ws.connectToServer();
    ws.onMessage((raw) => {
      const f = JSON.parse(String(raw)) as { t: string; cid?: string; ch?: string; d?: Record<string, unknown> };
      if (f.t === 'decision') {
        seen.decisions.push(f.d ?? {});
        ws.send(JSON.stringify({ t: 'ack', ch: 'chat', cid: f.cid, d: { accepted: true } }));
        return;
      }
      if (f.t === 'turn' && String(f.d?.message ?? '').startsWith('(Production cue')) {
        seen.cues.push(String(f.d?.message));
        ws.send(JSON.stringify({ t: 'ack', ch: 'chat', cid: f.cid, d: { duplicate: true, finished: true } }));
        return;
      }
      server.send(raw);
    });
  });
  return seen;
}

test('decision card: a pending nominations card goes up the socket as the classic payload with an idempotency key', async ({ page }) => {
  await signIn(page);
  await withPending(page, (house) => ({ kind: 'nominations', prompt: 'Nominate two houseguests.', options: house.map((h) => ({ id: h.id, name: h.name })) }));
  const seen = await captureSocket(page);
  await page.goto('/play');
  const card = page.getByTestId('decision-card');
  await expect(card).toBeVisible();
  const confirm = page.getByTestId('decision-confirm');
  await expect(confirm).toBeDisabled();
  const options = card.locator('button[aria-pressed]');
  await options.nth(0).click();
  await expect(confirm).toBeDisabled(); // two are required
  await options.nth(1).click();
  await expect(confirm).toBeEnabled();
  await confirm.click();
  await expect(card).toContainText('Locked in');
  expect(seen.decisions).toHaveLength(1);
  const d = seen.decisions[0] as { kind: string; choice: string[]; idempotencyKey: string; expectedBeatSeq: unknown };
  expect(d.kind).toBe('nominations');
  expect(d.choice).toHaveLength(2);
  expect(d.idempotencyKey).toMatch(/^dec:nominations\|/);
  expect(typeof d.expectedBeatSeq).toBe('number');
});

test('decision card: a deal offer shows its terms first, and Confirm sends a hidden cue, never words for the player', async ({ page }) => {
  await signIn(page);
  await withPending(page, () => ({
    kind: 'deal-offer',
    offer: { from: { id: 'npc:1', name: 'Juan Wong' }, kind: 'alliance', terms: 'Keep me safe this week and I keep you safe next week.' },
    options: [{ id: 'accept', name: 'Accept' }, { id: 'decline', name: 'Decline' }],
  }));
  const seen = await captureSocket(page);
  await page.goto('/play');
  await expect(page.getByTestId('decision-context')).toContainText('Keep me safe this week');
  await page.getByTestId('decision-card').locator('button[aria-pressed]').first().click();
  await page.getByTestId('decision-confirm').click();
  await expect(page.getByTestId('decision-card')).toContainText('Locked in');
  await expect.poll(() => seen.cues.length).toBe(1);
  expect(seen.cues[0]).toMatch(/locked in their decision on the card/);
  await expect(page.getByLabel('Say or do something')).toHaveValue('');
});
