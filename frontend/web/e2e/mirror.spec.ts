// The two-window mirror (ADR 0012, 0015, F5) across the two front ends: a classic window and a /play window on one
// game. A line sent in either one shows in the other, followed by its reply, once. The same game, the same user, the
// real engine and the fake model; the classic page is driven through its own composer, as in run_mirror_gate.sh.
import { expect, test, type Browser, type Page } from '@playwright/test';

const USER = process.env.PLAY_USER ?? 'admin';
const PASSWORD = process.env.PLAY_PASSWORD ?? 'play-test-pw';

async function windowAt(browser: Browser, baseURL: string | undefined, path: string): Promise<Page> {
  const ctx = await browser.newContext({ baseURL });
  const page = await ctx.newPage();
  const r = await page.request.post('/api/auth/login', { data: { username: USER, password: PASSWORD } });
  expect(r.ok()).toBeTruthy();
  await page.goto(path);
  return page;
}

async function openClassic(browser: Browser, baseURL: string | undefined): Promise<Page> {
  const page = await windowAt(browser, baseURL, '/');
  await page.waitForSelector('#message', { timeout: 30_000 });
  // Clear onboarding and inert overlays so the composer is reachable (mirrorlib.mjs openMirrorWindow does the same).
  await page.waitForTimeout(2500);
  await page.evaluate(() => {
    document.getElementById('orwell-onboarding')?.remove();
    document.querySelectorAll('[inert]').forEach((n) => ((n as HTMLElement).inert = false));
  });
  return page;
}

const classicText = (page: Page) => page.locator('#chat-history').innerText();

test('a line sent on /play shows in the classic window, with its reply', async ({ browser, baseURL }) => {
  const classic = await openClassic(browser, baseURL);
  const play = await windowAt(browser, baseURL, '/play');
  await expect(play.getByTestId('transcript')).toBeVisible();
  const marker = `from-play-${Date.now()}`;
  await play.getByLabel('Say or do something').fill(`I knock on the door ${marker}`);
  await play.getByTestId('send').click();
  await expect(play.getByTestId('msg-live')).toHaveCount(0, { timeout: 45_000 });
  await expect.poll(async () => ((await classicText(classic)).match(new RegExp(marker, 'g')) ?? []).length, { timeout: 45_000 }).toBeGreaterThanOrEqual(2);
  // /play shows it exactly once as a line and once in the reply (the fake model echoes the line).
  await expect(play.getByTestId('msg-user').filter({ hasText: marker })).toHaveCount(1);
  await expect(play.getByTestId('msg-ai').filter({ hasText: marker })).toHaveCount(1);
});

test('a line sent in the classic window shows on /play, with its reply, once', async ({ browser, baseURL }) => {
  const play = await windowAt(browser, baseURL, '/play');
  await expect(play.getByTestId('transcript')).toBeVisible();
  const classic = await openClassic(browser, baseURL);
  const marker = `from-classic-${Date.now()}`;
  await classic.fill('#message', `I open the fridge ${marker}`);
  await classic.keyboard.press('Enter');
  await expect(play.getByTestId('msg-user').filter({ hasText: marker })).toHaveCount(1, { timeout: 45_000 });
  await expect(play.getByTestId('msg-ai').filter({ hasText: marker })).toHaveCount(1, { timeout: 45_000 });
  await expect(play.getByTestId('msg-live')).toHaveCount(0);
  // Nothing is marked failed on /play: the classic window owns that line.
  await expect(play.getByTestId('msg-failed')).toHaveCount(0);
  // And a reload agrees with what the mirror showed.
  await play.reload();
  await expect(play.getByTestId('msg-user').filter({ hasText: marker })).toHaveCount(1);
  await expect(play.getByTestId('msg-ai').filter({ hasText: marker })).toHaveCount(1);
});
